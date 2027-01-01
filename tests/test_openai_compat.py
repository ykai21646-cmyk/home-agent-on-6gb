"""用 httpx.MockTransport 模拟 OpenAI / vLLM 的流式返回，不联网。"""

import asyncio
import json

import httpx
import pytest

from app.llm.base import ChatMessage, LLMError
from app.llm.openai_compat import OpenAICompatGateway
from tests.conftest import collect

pytestmark = pytest.mark.anyio

MSGS = [ChatMessage("system", "s"), ChatMessage("user", "你好")]


def sse_body(*objs, done=True) -> bytes:
    out = [": keep-alive\n\n"]
    for o in objs:
        out.append(f"data: {json.dumps(o, ensure_ascii=False)}\n\n")
    if done:
        out.append("data: [DONE]\n\n")
    return "".join(out).encode()


def chunk(content=None, finish=None, role=None):
    delta = {}
    if role:
        delta["role"] = role
    if content is not None:
        delta["content"] = content
    return {
        "id": "x",
        "object": "chat.completion.chunk",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }


USAGE = {"id": "x", "choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 3}}


async def no_sleep(_):
    return None


def gw(handler, **kw):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OpenAICompatGateway("http://llm/v1/", "sk-test", "gpt-test", client=client, sleep=no_sleep, **kw)


async def test_streams_deltas_finish_and_usage():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"] = str(req.url)
        seen["auth"] = req.headers.get("authorization")
        seen["body"] = json.loads(req.content)
        return httpx.Response(
            200,
            content=sse_body(chunk(role="assistant"), chunk("你"), chunk("好"), chunk(finish="stop"), USAGE),
        )

    out = await collect(gw(handler).stream_chat(MSGS))
    assert "".join(c.delta for c in out) == "你好"
    assert any(c.finish_reason == "stop" for c in out)
    assert out[-1].usage == {"prompt_tokens": 12, "completion_tokens": 3}
    assert seen["url"] == "http://llm/v1/chat/completions"
    assert seen["auth"] == "Bearer sk-test"
    assert seen["body"]["stream"] is True and seen["body"]["model"] == "gpt-test"
    assert seen["body"]["messages"][1] == {"role": "user", "content": "你好"}


async def test_no_auth_header_when_key_empty():
    seen = {}

    def handler(req):
        seen["auth"] = req.headers.get("authorization")
        return httpx.Response(200, content=sse_body(chunk("a"), chunk(finish="stop")))

    g = OpenAICompatGateway(
        "http://vllm:8000/v1", "", "qwen", client=httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    await collect(g.stream_chat(MSGS))
    assert seen["auth"] is None  # vLLM 本地部署通常不需要 key


async def test_retries_429_before_first_token():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(429, json={"error": {"message": "slow down"}})
        return httpx.Response(200, content=sse_body(chunk("ok"), chunk(finish="stop")))

    out = await collect(gw(handler, max_retries=2).stream_chat(MSGS))
    assert calls["n"] == 3 and "".join(c.delta for c in out) == "ok"


async def test_gives_up_after_max_retries():
    def handler(req):
        return httpx.Response(503, text="busy")

    with pytest.raises(LLMError) as ei:
        await collect(gw(handler, max_retries=1).stream_chat(MSGS))
    assert ei.value.code == "upstream"


async def test_auth_error_not_retried():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(401, json={"error": {"message": "bad key"}})

    with pytest.raises(LLMError) as ei:
        await collect(gw(handler).stream_chat(MSGS))
    assert ei.value.code == "auth" and calls["n"] == 1


async def test_error_inside_stream_after_tokens_is_not_retried():
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        return httpx.Response(200, content=sse_body(chunk("半"), {"error": {"message": "boom"}}, done=False))

    g = gw(handler)
    got = []
    with pytest.raises(LLMError):
        async for c in g.stream_chat(MSGS):
            got.append(c.delta)
    assert got == ["半"] and calls["n"] == 1


async def test_first_token_timeout():
    async def slow():
        await asyncio.sleep(1)
        yield b"data: [DONE]\n\n"

    def handler(req):
        return httpx.Response(200, content=slow())

    with pytest.raises(LLMError) as ei:
        await collect(gw(handler, first_token_timeout_s=0.05, max_retries=0).stream_chat(MSGS))
    assert ei.value.code == "timeout"


async def test_network_error_mapped():
    def handler(req):
        raise httpx.ConnectError("refused")

    with pytest.raises(LLMError) as ei:
        await collect(gw(handler, max_retries=0).stream_chat(MSGS))
    assert ei.value.code == "upstream"


async def test_extra_body_is_merged_but_cannot_override_core_fields():
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, text="data: [DONE]\n\n")

    g = OpenAICompatGateway(
        "http://vllm:8000/v1",
        "",
        "qwen",
        extra_body={"min_tokens": 1, "stream": False, "model": "other"},
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )
    await collect(g.stream_chat(MSGS))
    assert seen["body"]["min_tokens"] == 1
    assert seen["body"]["stream"] is True and seen["body"]["model"] == "qwen"


def test_factory_rejects_bad_extra_body():
    from app.config import Settings
    from app.llm.factory import build_gateway

    with pytest.raises(RuntimeError, match="LLM_EXTRA_BODY"):
        build_gateway(Settings(llm_provider="vllm", llm_extra_body="[1]"))
    with pytest.raises(RuntimeError, match="LLM_EXTRA_BODY"):
        build_gateway(Settings(llm_provider="vllm", llm_extra_body="{bad"))


def test_every_reply_has_a_length_limit():
    from app.config import Settings
    from app.llm.factory import build_gateway

    assert build_gateway(Settings(llm_provider="vllm"))._payload(MSGS)["max_tokens"] == 512
    custom = Settings(llm_provider="vllm", llm_extra_body='{"min_tokens": 1, "max_tokens": 64}')
    assert build_gateway(custom)._payload(MSGS)["max_tokens"] == 64
