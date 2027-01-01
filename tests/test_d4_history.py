"""T4：历史里保留压缩后的工具轨迹 + get_operation_status 工具。"""

import json

import pytest

from app.agent import run_turn
from app.history import MAX_TOOL_CHARS, compact_tool_result
from app.llm.base import LLMChunk
from app.llm.scripted import ScriptedGateway, call
from app.schemas import ChatRequest, ClientInfo
from app.session import InMemorySessionStore
from tests.conftest import collect
from tests.d3_support import run_tool
from tests.d4_support import USER, world

pytestmark = pytest.mark.anyio


def req(text, session_id=None, app_id="lechange"):
    return ChatRequest(text=text, session_id=session_id, client=ClientInfo(app_id=app_id))


async def turn(w, store, script, text, session_id=None):
    llm = ScriptedGateway(script)
    frames = await collect(run_turn(req(text, session_id), USER, llm, store, tools=w.reg, deps=w.deps))
    assert frames[-1].finish_reason == "stop", frames
    return frames, llm


async def test_next_turn_sees_compact_trace():
    w, store = world(), InMemorySessionStore()
    frames, _ = await turn(w, store, [[call("list_devices", "c1")], "你有两台摄像头。"], "我有哪些摄像头")
    _, llm = await turn(w, store, ["好的。"], "那门口那台呢", session_id=frames[0].session_id)
    msgs = llm.calls[0].messages
    roles = [m.role for m in msgs]
    assert roles == ["system", "user", "assistant", "tool", "assistant", "user"]
    assert msgs[2].tool_calls[0].id == msgs[3].tool_call_id == "c1"
    devices = json.loads(msgs[3].content)["devices"]
    assert {d["device_id"] for d in devices} >= {"cam_living", "cam_door"}
    assert all("unsupported_properties" not in d and "model" not in d for d in devices), (
        "历史里只留指针，不留细节"
    )


class TalkThenCall:
    """第一步先说一句话再调工具（GPT 经常这样），第二步给最终回复。"""

    model = "talk-then-call"

    def __init__(self):
        self.step = 0

    async def stream_chat(self, messages, tools=None):
        self.step += 1
        if self.step == 1:
            yield LLMChunk(delta="我先查一下。")
            yield LLMChunk(finish_reason="tool_calls", tool_calls=[call("list_devices", "c1")])
        else:
            yield LLMChunk(delta="查到了。")
            yield LLMChunk(finish_reason="stop")


async def test_everything_the_user_saw_is_in_history():
    w, store = world(), InMemorySessionStore()
    frames = await collect(run_turn(req("查设备"), USER, TalkThenCall(), store, tools=w.reg, deps=w.deps))
    seen = "".join(f.text for f in frames if f.event == "delta")
    session = store.get_or_create(frames[0].session_id, USER, "lechange")
    h = store.history(session)
    assert "".join(m.content for m in h if m.role == "assistant") == seen == "我先查一下。查到了。"
    assert h[1].content == "我先查一下。" and h[1].tool_calls, (
        "说过的话和它触发的工具调用在同一条 assistant 消息里"
    )


async def test_status_trace_keeps_absolute_time_only():
    w = world()
    r = await run_tool(w.reg, w.ctx(), "get_device_status", device_id="lock_study", properties=["battery"])
    c = compact_tool_result("get_device_status", r.data)
    v = c["values"]["battery"]
    assert "reported_at" in v and "reported_at_text" not in v, "“3 分钟前”下一轮就是错的，不能进历史"


async def test_set_trace_keeps_ids_and_errors_keep_code():
    w = world()
    r = await run_tool(
        w.reg, w.ctx(), "set_device_property", device_id="lock_study", property="prompt_volume", value=3
    )
    c = compact_tool_result("set_device_property", r.data)
    assert c == {
        "status": "awaiting_confirmation",
        "card_id": r.data["card_id"],
        "operation_id": r.data["operation_id"],
    }
    e = await run_tool(
        w.reg,
        w.ctx(),
        "set_device_property",
        device_id="lock_study",
        property="electronic_deadlock",
        value=True,
    )
    assert compact_tool_result("set_device_property", e.data)["error"] == "not_supported"


def test_oversized_result_is_replaced():
    big = {"items": ["x" * 50] * 100}
    c = compact_tool_result("some_future_tool", big)
    assert c.get("omitted") is True and len(json.dumps(c, ensure_ascii=False)) <= MAX_TOOL_CHARS


async def test_invalid_range_reports_allowed_range():
    w = world()
    r = await run_tool(
        w.reg, w.ctx(), "set_device_property", device_id="lock_front", property="prompt_volume", value=9
    )
    assert r.data["error"] == "invalid_value" and r.data["allowed_range"] == [0, 3]
    assert r.card is None


async def test_get_operation_status_through_lifecycle():
    w = world()
    ctx = w.ctx()
    s = await run_tool(
        w.reg, ctx, "set_device_property", device_id="lock_study", property="prompt_volume", value=3
    )
    op_id = s.data["operation_id"]

    async def status(x=op_id, c=ctx):
        return (await run_tool(w.reg, c, "get_operation_status", operation_id=x)).data

    assert (await status())["status"] == "awaiting_confirmation"
    assert (await status(s.data["card_id"]))["operation_id"] == op_id, "传 card_id 也认"
    await w.ops.handle_action(s.data["card_id"], USER, "confirm", "key-00000001", w.cloud)
    assert (await status())["status"] == "pending_wake"
    w.cloud.wake("lock_study")
    done = await status()
    assert done["status"] == "verified" and "书房门锁" in done["summary"]
    assert (await status(c=w.ctx(user_id="u_parent")))["error"] == "operation_not_found"


async def test_get_operation_status_reports_expired_card():
    w = world()
    s = await run_tool(
        w.reg, w.ctx(), "set_device_property", device_id="lock_study", property="prompt_volume", value=3
    )
    w.clock.t += 301
    r = await run_tool(w.reg, w.ctx(), "get_operation_status", operation_id=s.data["operation_id"])
    assert r.data["status"] == "card_expired"


async def test_follow_up_question_uses_operation_id_from_history():
    w, store = world(), InMemorySessionStore()
    frames, _ = await turn(
        w,
        store,
        [
            [call("set_device_property", "c1", device_id="lock_study", property="prompt_volume", value=3)],
            "请在卡片上确认。",
        ],
        "书房门锁提示音调到 3",
    )
    card = next(f for f in frames if f.event == "card").card
    await w.ops.handle_action(card.card_id, USER, "confirm", "key-00000001", w.cloud)
    w.cloud.wake("lock_study")

    def ask_status(messages, tools):
        # 模型从历史里的 tool 结果拿到 operation_id
        prior = [json.loads(m.content) for m in messages if m.role == "tool"]
        return [call("get_operation_status", "c2", operation_id=prior[-1]["operation_id"])]

    frames2, llm = await turn(
        w, store, [ask_status, "已经生效了。"], "刚才那个生效了吗", frames[0].session_id
    )
    result = json.loads(llm.calls[1].messages[-1].content)
    assert result["status"] == "verified"
