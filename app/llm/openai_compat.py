"""OpenAI 兼容网关：同时适用于 OpenAI 和 vLLM。

直接用 httpx 调 /chat/completions（stream=true），不依赖 openai SDK，原因：
1. vLLM、OpenAI 走同一份代码，行为完全可控；
2. 流式解析、重试、超时都是我们要掌握的基本功。
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable

import httpx

from .base import ChatMessage, LLMChunk, LLMError, ToolCall, ToolSpec

RETRYABLE_STATUS = {408, 409, 429, 500, 502, 503, 504}
log = logging.getLogger(__name__)


def _status_to_error(status: int, body: str) -> LLMError:
    # 只允许诊断字段进入异常和日志，不使用可能包含用户原文的 message。
    detail = f"HTTP {status}"
    try:
        payload = json.loads(body)
    except (ValueError, TypeError):
        payload = None
    error = payload.get("error") if isinstance(payload, dict) else None
    if isinstance(error, dict):
        for field in ("code", "type"):
            value = error.get(field)
            if isinstance(value, str) and value:
                detail += f" error.{field}={json.dumps(value[:100])}"
    log.warning("Model request rejected: %s", detail)
    if status in (401, 403):
        return LLMError("auth", detail)
    if status == 429:
        return LLMError("rate_limited", detail, retryable=True)
    if status in RETRYABLE_STATUS:
        return LLMError("upstream", detail, retryable=True)
    return LLMError("bad_request", detail)


class OpenAICompatGateway:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout_s: float = 30.0,
        first_token_timeout_s: float = 10.0,
        max_retries: int = 2,
        extra_body: dict | None = None,
        client: httpx.AsyncClient | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.first_token_timeout_s = first_token_timeout_s
        self.max_retries = max_retries
        # 只有部分服务认识的采样参数（如 vLLM 的 min_tokens），按配置原样并入请求体。
        # OpenAI 会拒绝不认识的字段，所以默认空，只在 LLM_PROVIDER=vllm 时配置。
        self.extra_body = dict(extra_body or {})
        self._sleep = sleep
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(timeout_s, connect=5.0))

    def _payload(self, messages: list[ChatMessage], tools: list[ToolSpec] | None = None) -> dict:
        payload = {
            "model": self.model,
            "messages": [m.to_dict() for m in messages],
            "stream": True,
            "stream_options": {"include_usage": True},
        }

        if tools:
            payload.update(tools=[t.to_dict() for t in tools], tool_choice="auto")
        # 核心字段由代码决定，配置不能覆盖，防止误配把 stream 或工具关掉
        payload.update({k: v for k, v in self.extra_body.items() if k not in payload})
        return payload

    async def stream_chat(
        self, messages: list[ChatMessage], tools: list[ToolSpec] | None = None
    ) -> AsyncIterator[LLMChunk]:
        """输出后禁止重试，避免向客户端重复发送已收到的回答。"""
        emitted = False
        for attempt in range(self.max_retries + 1):
            try:
                async for chunk in self._stream_once(messages, tools):
                    emitted = True
                    yield chunk
                return
            except LLMError as error:
                if emitted or not error.retryable or attempt >= self.max_retries:
                    raise
                await self._sleep(0.5 * 2**attempt)

    async def _stream_once(
        self, messages: list[ChatMessage], tools: list[ToolSpec] | None = None
    ) -> AsyncIterator[LLMChunk]:
        """计时只覆盖上游等待，不能跨 yield 取消调用方的工作。"""
        headers = {"Accept": "text/event-stream"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        deadline = asyncio.get_running_loop().time() + self.first_token_timeout_s
        calls: dict[int, ToolCall] = {}
        finished = False
        manager = self._client.stream(
            "POST",
            f"{self.base_url}/chat/completions",
            json=self._payload(messages, tools),
            headers=headers,
        )
        entered = False
        try:
            async with asyncio.timeout_at(deadline):
                response = await manager.__aenter__()
                entered = True
                if response.status_code != 200:
                    body = (await response.aread()).decode("utf-8", errors="replace")
                    raise _status_to_error(response.status_code, body)
            lines = response.aiter_lines()
            while True:
                try:
                    async with asyncio.timeout_at(deadline):
                        line = await anext(lines)
                except StopAsyncIteration:
                    break
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data:
                    continue
                if data == "[DONE]":
                    finished = True
                    await self._drain(lines)
                    break
                chunk = self._parse(data)
                obj = json.loads(data)
                choices = obj.get("choices", [])
                fragments = choices[0].get("delta", {}).get("tool_calls", []) if choices else []
                for fragment in fragments:
                    index = fragment["index"]
                    if not isinstance(index, int) or index < 0:
                        raise ValueError("invalid tool index")
                    call = calls.setdefault(index, ToolCall("", "", ""))
                    fn = fragment.get("function", {})
                    # 兼容服务可能重复元数据；只有参数字符串是增量分片。
                    if fragment.get("id"):
                        call.id = fragment["id"]
                    if fn.get("name"):
                        call.name = fn["name"]
                    call.arguments += fn.get("arguments") or ""
                if fragments or (chunk and (chunk.delta or chunk.finish_reason)):
                    deadline = None
                if chunk is None:
                    continue
                if chunk.finish_reason is not None:
                    finished = True
                    if calls:
                        if any(not c.id or not c.name for c in calls.values()):
                            raise ValueError("incomplete tool call")
                        chunk.tool_calls = [calls[i] for i in sorted(calls)]
                        chunk.finish_reason = "tool_calls"
                        calls.clear()
                yield chunk
            if not finished or calls:
                raise LLMError("upstream", "Stream ended without a completion marker")
        except (TimeoutError, httpx.TimeoutException) as error:
            raise LLMError("timeout", "Model request timed out", retryable=True) from error
        except httpx.TransportError as error:
            raise LLMError("upstream", "Model connection failed", retryable=True) from error
        except LLMError:
            raise
        except Exception as error:
            raise LLMError("upstream", "Invalid model response") from error
        finally:
            if entered:
                await manager.__aexit__(None, None, None)

    @staticmethod
    async def _drain(lines: AsyncIterator[str]) -> None:
        """把 [DONE] 之后的收尾读完，连接才能放回连接池复用。

        直接 break 会丢弃连接，下一次请求要重新建连。压测实测：每次多等约 250 ms
        （Windows 上 localhost 先试 IPv6、0.25 秒后才换 IPv4）；换成远程服务则是一次 TLS 握手。
        """
        try:
            async with asyncio.timeout(0.2):  # 回答已经完整，不为不规范的服务多等
                async for _ in lines:
                    pass
        except (TimeoutError, httpx.HTTPError):
            pass

    @staticmethod
    def _parse(data: str) -> LLMChunk | None:
        """对上游格式做校验，让畸形数据也通过统一错误接口返回。"""
        try:
            obj = json.loads(data)
            if not isinstance(obj, dict) or "error" in obj:
                raise ValueError("invalid response")
            usage = obj.get("usage")
            if usage is not None and not isinstance(usage, dict):
                raise ValueError("invalid usage")
            choices = obj.get("choices", [])
            if not isinstance(choices, list):
                raise ValueError("invalid choices")
            if not choices:
                return LLMChunk(usage=usage) if usage is not None else None
            choice = choices[0]
            content = choice.get("delta", {}).get("content") or ""
            finish = choice.get("finish_reason")
            if not isinstance(content, str) or (finish is not None and not isinstance(finish, str)):
                raise ValueError("invalid delta")
            if not content and finish is None and usage is None:
                return None
            return LLMChunk(delta=content, finish_reason=finish, usage=usage)
        except (ValueError, TypeError, AttributeError, IndexError) as error:
            raise LLMError("upstream", "Invalid model stream data") from error

    async def aclose(self) -> None:
        await self._client.aclose()
