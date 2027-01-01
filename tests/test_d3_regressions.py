"""首字超时边界、并发确认与上报核验的回归测试。"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

import httpx
import pytest

from app.agent import MAX_TOOL_STEPS, run_turn
from app.devices.mock_cloud import SetResult
from app.llm.base import ChatMessage, LLMChunk, LLMError
from app.llm.openai_compat import OpenAICompatGateway
from app.llm.scripted import ScriptedGateway, call
from app.schemas import ChatRequest
from app.session import InMemorySessionStore
from tests.d3_support import USER, setup

pytestmark = pytest.mark.anyio


class DelayedStream(httpx.AsyncByteStream):
    def __init__(self, steps: list[tuple[float, dict]]) -> None:
        self.steps = steps

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for delay, obj in self.steps:
            await asyncio.sleep(delay)
            yield f"data: {json.dumps(obj)}\n\n".encode()
        yield b"data: [DONE]\n\n"


def packet(delta: dict, finish: str | None = None) -> dict:
    return {"choices": [{"delta": delta, "finish_reason": finish}]}


def gateway(steps: list[tuple[float, dict]], timeout: float = 0.03) -> OpenAICompatGateway:
    return OpenAICompatGateway(
        "http://mock/v1",
        "",
        "mock",
        first_token_timeout_s=timeout,
        max_retries=0,
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(lambda req: httpx.Response(200, stream=DelayedStream(steps)))
        ),
    )


async def test_tool_parameter_stream_outlives_first_token_deadline() -> None:
    g = gateway(
        [
            (
                0,
                packet(
                    {
                        "tool_calls": [
                            {"index": 0, "id": "a", "function": {"name": "list_devices", "arguments": "{"}}
                        ]
                    }
                ),
            ),
            (0.08, packet({"tool_calls": [{"index": 0, "function": {"arguments": "}"}}]})),
            (0, packet({}, "tool_calls")),
        ]
    )
    try:
        chunks = [c async for c in g.stream_chat([ChatMessage("user", "mock")])]
        assert chunks[-1].tool_calls[0].arguments == "{}"
    finally:
        await g.aclose()


async def test_usage_yield_does_not_cancel_consumer() -> None:
    g = gateway([(0, {"choices": [], "usage": {"prompt_tokens": 1}}), (0.08, packet({"content": "hello"}))])
    stream = g.stream_chat([ChatMessage("user", "mock")])
    try:
        assert (await anext(stream)).usage
        # 超过首字时限的调用方 await 不能被网关的计时器取消。
        await asyncio.sleep(0.06)
        with pytest.raises(LLMError) as error:
            await anext(stream)
        assert error.value.code == "timeout"
    finally:
        await stream.aclose()
        await g.aclose()


async def test_role_only_stream_still_times_out() -> None:
    g = gateway([(0, packet({"role": "assistant"})), (0.08, packet({"content": "hello"}))])
    try:
        with pytest.raises(LLMError) as error:
            _ = [c async for c in g.stream_chat([ChatMessage("user", "mock")])]
        assert error.value.code == "timeout"
    finally:
        await g.aclose()


async def test_concurrent_keys_dispatch_once(monkeypatch: pytest.MonkeyPatch) -> None:
    _, _, cloud, ops, _ = setup()
    op = ops.create(USER, "zh", "cam_living", {"privacy_mode": True})
    started, release = asyncio.Event(), asyncio.Event()
    original = cloud.set_properties
    count = 0

    async def delayed(user: str, device: str, props: dict) -> SetResult:
        nonlocal count
        count += 1
        started.set()
        await release.wait()
        return await original(user, device, props)

    monkeypatch.setattr(cloud, "set_properties", delayed)
    first = asyncio.create_task(ops.handle_action(op.card_id, USER, "confirm", "key-first", cloud))
    await started.wait()
    second = asyncio.create_task(ops.handle_action(op.card_id, USER, "confirm", "key-second", cloud))
    await asyncio.sleep(0)
    release.set()
    results = await asyncio.gather(first, second)
    assert count == 1 and all(r.status == "verified" for r in results)


async def test_verification_requires_all_latest_reports_after_dispatch() -> None:
    _, _, cloud, ops, _ = setup()
    await cloud.set_properties(USER, "cam_living", {"privacy_mode": True})
    op = ops.create(USER, "zh", "cam_living", {"privacy_mode": True, "motion_detect.enable": False})
    ops.repo.transition(
        op.operation_id,
        ["draft"],
        "pending_wake",
        0,
        report_seq=cloud.latest_seq(),
        dispatched_at=ops._clock(),
    )
    assert ops.refresh(op, cloud).status == "pending_wake"
    await cloud.set_properties(USER, "cam_living", {"motion_detect.enable": False})
    assert ops.refresh(op, cloud).status == "pending_wake"
    await cloud.set_properties(USER, "cam_living", {"privacy_mode": True})
    await cloud.set_properties(USER, "cam_living", {"privacy_mode": False})
    assert ops.refresh(op, cloud).status == "pending_wake"
    await cloud.set_properties(USER, "cam_living", {"privacy_mode": True})
    assert ops.refresh(op, cloud).status == "verified"


async def test_tool_failure_round_does_not_save_history() -> None:
    reg, ctx, _, _, _ = setup()
    store = InMemorySessionStore()
    model = ScriptedGateway([[call("list_devices")]])
    frames = [
        f async for f in run_turn(ChatRequest(text="mock"), USER, model, store, tools=reg, deps=ctx.deps)
    ]
    assert [f.event for f in frames][-2:] == ["error", "done"]
    assert frames[-1].finish_reason == "error"
    session = store.get_or_create(frames[0].session_id, USER, "lechange")
    assert not store.history(session)


async def test_unsolicited_tools_after_limit_are_not_executed() -> None:
    reg, ctx, _, _, _ = setup()
    model = ScriptedGateway([[call("list_devices")] for _ in range(MAX_TOOL_STEPS + 1)])
    frames = [
        f
        async for f in run_turn(
            ChatRequest(text="mock"), USER, model, InMemorySessionStore(), tools=reg, deps=ctx.deps
        )
    ]
    assert len(model.calls) == MAX_TOOL_STEPS + 1
    assert model.calls[-1].tools is None
    assert sum(f.event == "status" and f.stage == "calling_tool" for f in frames) == MAX_TOOL_STEPS
    assert frames[-1].finish_reason == "error"


async def test_usage_snapshots_are_counted_once_per_model_call() -> None:
    class UsageGateway:
        model = "mock"

        async def stream_chat(self, messages, tools=None) -> AsyncIterator[LLMChunk]:
            yield LLMChunk(delta="mock", usage={"prompt_tokens": 2, "completion_tokens": 1})
            yield LLMChunk(finish_reason="stop", usage={"prompt_tokens": 2, "completion_tokens": 3})

    frames = [
        f async for f in run_turn(ChatRequest(text="mock"), USER, UsageGateway(), InMemorySessionStore())
    ]
    assert frames[-1].usage.prompt_tokens == 2
    assert frames[-1].usage.completion_tokens == 3


@pytest.mark.parametrize("repeat_metadata", [False, True])
async def test_tool_metadata_is_not_concatenated(repeat_metadata: bool) -> None:
    first = {"index": 0, "id": "call_1", "function": {"name": "list_devices", "arguments": "{"}}
    second = {"index": 0, "function": {"arguments": "}"}}
    if repeat_metadata:
        second["id"] = "call_1"
        second["function"]["name"] = "list_devices"
    g = gateway(
        [
            (0, packet({"tool_calls": [first]})),
            (0, packet({"tool_calls": [second]})),
            # 空或null参数片段不能破坏已经拼出的参数。
            (0, packet({"tool_calls": [{"index": 0, "function": {"arguments": None}}]})),
            (0, packet({}, "tool_calls")),
        ]
    )
    try:
        chunks = [c async for c in g.stream_chat([ChatMessage("user", "mock")])]
        complete = [c for c in chunks if c.tool_calls]
        assert len(complete) == 1
        [call] = complete[0].tool_calls
        assert (call.id, call.name, call.arguments) == ("call_1", "list_devices", "{}")
    finally:
        await g.aclose()
