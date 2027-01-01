"""LLM 网关接口。业务代码只依赖这里，不直接 import 任何厂商 SDK。

开发期接 OpenAI，生产接 vLLM 部署的 Qwen；两者都走 OpenAI 兼容的 /chat/completions，
所以只需要一个实现 OpenAICompatGateway，换 base_url 和 model 即可。

另外：工具调用（function calling）。
- ToolSpec：告诉模型有哪些工具可用（名字、说明、JSON Schema 参数）。
- ToolCall：模型决定调用的工具；arguments 是模型生成的原始 JSON 字符串，可能不合法，必须校验。
- ChatMessage 新增 role="tool"，以及 assistant 消息上的 tool_calls。

另外：ToolCall.from_dict / ChatMessage.from_dict，会话历史落库后读回来用。
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal, Protocol


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str  # 模型生成的原始 JSON 字符串

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "type": "function",
            "function": {"name": self.name, "arguments": self.arguments},
        }

    @classmethod
    def from_dict(cls, d: dict) -> ToolCall:
        return cls(d["id"], d["function"]["name"], d["function"]["arguments"])


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict  # JSON Schema（object）

    def to_dict(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class ChatMessage:
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    tool_calls: list[ToolCall] | None = None  # 仅 assistant
    tool_call_id: str | None = None  # 仅 tool

    def to_dict(self) -> dict:
        d: dict = {"role": self.role, "content": self.content}
        if self.tool_calls:
            d["tool_calls"] = [tc.to_dict() for tc in self.tool_calls]
        if self.tool_call_id is not None:
            d["tool_call_id"] = self.tool_call_id
        return d

    @classmethod
    def from_dict(cls, d: dict) -> ChatMessage:
        """to_dict 的逆操作。会话落库时用：存进数据库的就是发给模型的格式。"""
        calls = [ToolCall.from_dict(c) for c in d.get("tool_calls") or []] or None
        return cls(d["role"], d.get("content") or "", tool_calls=calls, tool_call_id=d.get("tool_call_id"))

    @classmethod
    def tool_result(cls, call_id: str, payload: dict) -> ChatMessage:
        return cls("tool", json.dumps(payload, ensure_ascii=False), tool_call_id=call_id)


@dataclass
class LLMChunk:
    delta: str = ""
    finish_reason: str | None = None  # stop / length / tool_calls ...
    usage: dict | None = field(default=None)  # {"prompt_tokens":..,"completion_tokens":..}
    tool_calls: list[ToolCall] | None = None  # 流式拼装完成后一次性给出，和 finish_reason="tool_calls" 同块


class LLMError(Exception):
    """统一的模型调用错误。code 取值见 schemas.ErrorFrame。"""

    def __init__(self, code: str, detail: str = "", retryable: bool = False):
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail
        self.retryable = retryable


class LLMGateway(Protocol):
    model: str

    def stream_chat(
        self, messages: list[ChatMessage], tools: list[ToolSpec] | None = None
    ) -> AsyncIterator[LLMChunk]:
        """流式对话。逐块产出 LLMChunk；最后一块带 finish_reason，可能带 usage。

        tools 不为空时允许模型调用工具；模型决定调工具时，会产出一块
        LLMChunk(tool_calls=[...], finish_reason="tool_calls")。
        出错时抛 LLMError（不要抛 httpx 等底层异常）。
        """
        ...
