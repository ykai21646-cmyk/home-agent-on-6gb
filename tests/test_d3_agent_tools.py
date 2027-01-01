"""T4：带工具的对话编排。用 ScriptedGateway 按剧本扮演模型。"""

import json

import pytest

from app import agent as agent_mod
from app.agent import run_turn
from app.llm.scripted import ScriptedGateway, call
from app.schemas import ChatRequest, ClientInfo
from app.session import InMemorySessionStore
from tests.conftest import collect
from tests.d3_support import USER, setup

pytestmark = pytest.mark.anyio


def req(text, app_id="lechange", session_id=None):
    return ChatRequest(text=text, session_id=session_id, client=ClientInfo(app_id=app_id))


async def run(script, text="打开客厅摄像头的隐私模式", store=None, app_id="lechange"):
    reg, ctx, cloud, ops, _ = setup(app_id=app_id)
    llm = ScriptedGateway(script)
    store = store or InMemorySessionStore()
    frames = await collect(run_turn(req(text, app_id), USER, llm, store, tools=reg, deps=ctx.deps))
    return frames, llm, cloud, ops, store


async def test_list_then_set_then_text():
    frames, llm, cloud, ops, _ = await run(
        [
            [call("list_devices", "c1")],
            [call("set_device_property", "c2", device_id="cam_living", property="privacy_mode", value=True)],
            "好的，请在卡片上确认。",
        ]
    )
    kinds = [f.event for f in frames]
    assert kinds[0] == "status" and kinds[-1] == "done"
    assert kinds.count("card") == 1
    card = next(f for f in frames if f.event == "card").card
    assert card.type == "confirm_action" and card.device_id == "cam_living"
    assert "".join(f.text for f in frames if f.event == "delta") == "好的，请在卡片上确认。"
    assert any(f.event == "status" and f.stage == "calling_tool" for f in frames)
    assert len({f.message_id for f in frames}) == 1
    assert frames[-1].finish_reason == "stop"
    assert cloud._devices["cam_living"].properties["privacy_mode"] is False, "编排层不能直接执行写操作"


async def test_model_sees_tool_results_with_matching_ids():
    _, llm, *_ = await run([[call("list_devices", "c1")], "你有 5 台设备。"])
    second = llm.calls[1].messages
    assistant, tool_msg = second[-2], second[-1]
    assert assistant.role == "assistant" and assistant.tool_calls[0].id == "c1"
    assert tool_msg.role == "tool" and tool_msg.tool_call_id == "c1"
    assert len(json.loads(tool_msg.content)["devices"]) == 5
    assert llm.calls[0].tools is not None and {t.name for t in llm.calls[0].tools} >= {
        "list_devices",
        "get_device_status",
        "set_device_property",
        "open_native_page",
    }


async def test_parallel_calls_all_answered_in_order():
    _, llm, *_ = await run(
        [
            [
                call("get_device_status", "a", device_id="cam_living"),
                call("get_device_status", "b", device_id="cam_door"),
            ],
            "两台都在线。",
        ]
    )
    msgs = llm.calls[1].messages
    assert [m.tool_call_id for m in msgs if m.role == "tool"] == ["a", "b"]


async def test_tool_error_goes_back_to_model_not_to_user_as_error():
    frames, llm, *_ = await run(
        [
            [
                call(
                    "set_device_property",
                    "c1",
                    device_id="lock_study",
                    property="electronic_deadlock",
                    value=True,
                )
            ],
            "书房门锁不支持电子反锁。",
        ],
        text="把书房门锁的电子反锁打开",
    )
    assert "error" not in [f.event for f in frames]
    payload = json.loads(llm.calls[1].messages[-1].content)
    assert payload["error"] == "not_supported"


async def test_bad_arguments_from_model_are_survivable():
    frames, llm, *_ = await run(
        [
            [call("set_device_property", "c1", device_id="cam_living")],  # 缺 property/value
            "抱歉，我需要知道你想改哪项设置。",
        ]
    )
    assert frames[-1].finish_reason == "stop"
    assert json.loads(llm.calls[1].messages[-1].content)["error"] == "invalid_arguments"


async def test_step_limit_forces_text_answer():
    MAX_TOOL_STEPS = agent_mod.MAX_TOOL_STEPS  # noqa: N806  T4 里在 app/agent.py 定义
    script = [[call("list_devices", f"c{i}")] for i in range(MAX_TOOL_STEPS)] + ["我先回答到这里。"]
    frames, llm, *_ = await run(script, text="一直查设备")
    assert len(llm.calls) == MAX_TOOL_STEPS + 1
    assert all(c.tools for c in llm.calls[:MAX_TOOL_STEPS])
    assert llm.calls[-1].tools is None, "最后一轮不再提供工具，逼模型直接回答"
    assert frames[-1].finish_reason == "stop"


async def test_history_keeps_user_compact_trace_and_final_text():
    # 历史里保留压缩后的工具轨迹（原来只存用户原话 + 最终文本）
    store = InMemorySessionStore()
    frames, *_ = await run(
        [[call("list_devices", "c1")], "你有 5 台设备。"], text="我有几台设备", store=store
    )
    session = store.get_or_create(frames[0].session_id, USER, "lechange")
    h = store.history(session)
    assert [m.role for m in h] == ["user", "assistant", "tool", "assistant"]
    assert (h[0].content, h[-1].content) == ("我有几台设备", "你有 5 台设备。")
    assert h[1].tool_calls[0].id == h[2].tool_call_id == "c1"


async def test_native_page_card_for_forbidden_request():
    frames, *_ = await run(
        [
            [call("list_devices", "c1")],
            [call("open_native_page", "c2", page="remote_unlock", device_id="lock_front")],
            "远程开门需要你在 App 里操作，点上面的入口即可。",
        ],
        text="帮我把门打开",
    )
    card = next(f for f in frames if f.event == "card").card
    assert card.type == "deeplink" and card.url.startswith("imou://remote_unlock")


async def test_pure_chat_still_works_without_tools():
    llm = ScriptedGateway(["你好"])
    frames = await collect(run_turn(req("你好"), USER, llm, InMemorySessionStore()))
    assert [f.event for f in frames][-1] == "done"
    assert llm.calls[0].tools is None
