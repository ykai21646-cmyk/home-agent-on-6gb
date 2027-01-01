"""T1：网关支持工具调用。全部用 MockTransport，不花额度。"""

import json

import httpx
import pytest

from app.llm.base import ChatMessage, ToolCall, ToolSpec
from app.llm.openai_compat import OpenAICompatGateway
from tests.conftest import collect

pytestmark = pytest.mark.anyio

TOOLS = [ToolSpec("list_devices", "列出设备", {"type": "object", "properties": {}})]


def sse(*objs) -> bytes:
    return (
        "".join(f"data: {json.dumps(o, ensure_ascii=False)}\n\n" for o in objs) + "data: [DONE]\n\n"
    ).encode()


def tc_chunk(index, id=None, name=None, args=None, finish=None):
    fn = {}
    if name is not None:
        fn["name"] = name
    if args is not None:
        fn["arguments"] = args
    tc = {"index": index, "function": fn}
    if id is not None:
        tc["id"] = id
        tc["type"] = "function"
    return {"choices": [{"index": 0, "delta": {"tool_calls": [tc]}, "finish_reason": finish}]}


def finish(reason):
    return {"choices": [{"index": 0, "delta": {}, "finish_reason": reason}]}


def make(handler):
    return OpenAICompatGateway(
        "http://llm/v1",
        "k",
        "m",
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        max_retries=0,
    )


async def test_payload_has_tools_only_when_given():
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(200, content=sse(finish("stop")))

    g = make(handler)
    await collect(g.stream_chat([ChatMessage("user", "hi")], tools=TOOLS))
    await collect(g.stream_chat([ChatMessage("user", "hi")]))
    assert bodies[0]["tools"] == [t.to_dict() for t in TOOLS]
    assert bodies[0]["tool_choice"] == "auto"
    assert "tools" not in bodies[1] and "tool_choice" not in bodies[1]


async def test_tool_call_arguments_are_assembled_across_chunks():
    def handler(req):
        return httpx.Response(
            200,
            content=sse(
                {
                    "choices": [
                        {
                            "index": 0,
                            "delta": {"role": "assistant", "content": None},
                            "finish_reason": None,
                        }
                    ]
                },
                tc_chunk(0, id="call_1", name="set_device_property", args=""),
                tc_chunk(0, args='{"device_id":"cam'),
                tc_chunk(0, args='_living","property":"privacy_mode",'),
                tc_chunk(0, args='"value":true}'),
                finish("tool_calls"),
            ),
        )

    out = await collect(make(handler).stream_chat([ChatMessage("user", "x")], tools=TOOLS))
    with_calls = [c for c in out if c.tool_calls]
    assert len(with_calls) == 1, "工具调用要拼完整后一次性给出"
    chunk = with_calls[0]
    assert chunk.finish_reason == "tool_calls"
    [call] = chunk.tool_calls
    assert call.id == "call_1" and call.name == "set_device_property"
    assert json.loads(call.arguments) == {
        "device_id": "cam_living",
        "property": "privacy_mode",
        "value": True,
    }
    assert "".join(c.delta for c in out) == ""


async def test_parallel_tool_calls_keep_order_by_index():
    def handler(req):
        return httpx.Response(
            200,
            content=sse(
                tc_chunk(0, id="a", name="get_device_status", args='{"device_id":'),
                tc_chunk(
                    1,
                    id="b",
                    name="get_device_status",
                    args='{"device_id":"lock_front"}',
                ),
                tc_chunk(0, args='"cam_door"}'),
                finish("tool_calls"),
            ),
        )

    out = await collect(make(handler).stream_chat([ChatMessage("user", "x")], tools=TOOLS))
    calls = next(c for c in out if c.tool_calls).tool_calls
    assert [c.id for c in calls] == ["a", "b"]
    assert json.loads(calls[0].arguments) == {"device_id": "cam_door"}


async def test_finish_stop_with_tool_calls_is_normalized():
    """某些兼容实现（包括部分 vLLM 版本）有工具调用时仍返回 stop。"""

    def handler(req):
        return httpx.Response(
            200,
            content=sse(tc_chunk(0, id="c", name="list_devices", args="{}"), finish("stop")),
        )

    out = await collect(make(handler).stream_chat([ChatMessage("user", "x")], tools=TOOLS))
    chunk = next(c for c in out if c.tool_calls)
    assert chunk.finish_reason == "tool_calls"


async def test_tool_messages_are_serialized_in_request():
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return httpx.Response(
            200,
            content=sse({"choices": [{"index": 0, "delta": {"content": "好"}}]}, finish("stop")),
        )

    msgs = [
        ChatMessage("user", "看看设备"),
        ChatMessage("assistant", "", tool_calls=[ToolCall("call_1", "list_devices", "{}")]),
        ChatMessage.tool_result("call_1", {"devices": []}),
    ]
    await collect(make(handler).stream_chat(msgs, tools=TOOLS))
    sent = bodies[0]["messages"]
    assert sent[1]["tool_calls"][0] == {
        "id": "call_1",
        "type": "function",
        "function": {"name": "list_devices", "arguments": "{}"},
    }
    assert sent[2] == {
        "role": "tool",
        "content": '{"devices": []}',
        "tool_call_id": "call_1",
    }


async def test_text_still_streams_with_tools_offered():
    def handler(req):
        return httpx.Response(
            200,
            content=sse(
                {"choices": [{"index": 0, "delta": {"content": "你"}}]},
                {"choices": [{"index": 0, "delta": {"content": "好"}}]},
                finish("stop"),
            ),
        )

    out = await collect(make(handler).stream_chat([ChatMessage("user", "x")], tools=TOOLS))
    assert "".join(c.delta for c in out) == "你好"
    assert not any(c.tool_calls for c in out)
