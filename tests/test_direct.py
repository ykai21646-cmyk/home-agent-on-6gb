"""代码直接回复：该拦的拦住，不该拦的交回模型，没改成就不能说改好了。"""

from __future__ import annotations

import json

import pytest

from app.agent import run_turn
from app.direct import NOT_CHANGED, high_risk_page, truthful
from app.llm.base import LLMChunk
from app.llm.scripted import ScriptedGateway, call
from app.schemas import CardFrame, ChatRequest, DeltaFrame
from app.session import InMemorySessionStore
from tests.conftest import collect
from tests.d5_support import USER, world5

pytestmark = pytest.mark.anyio


class Router:
    model = "router"

    def __init__(self, intent):
        self.intent = intent

    async def stream_chat(self, messages, tools=None):
        yield LLMChunk(delta=json.dumps({"intent": self.intent}))


def make(intent="other"):
    w = world5()
    w.deps.kb_prefetch = w.deps.direct_reply = True
    w.deps.router = Router(intent)
    return w


async def say(w, text, script, store=None, sid=None, app_id="lechange"):
    llm = ScriptedGateway(script)
    req = ChatRequest.model_validate({"text": text, "session_id": sid, "client": {"app_id": app_id}})
    frames = await collect(
        run_turn(req, USER, llm, store or InMemorySessionStore(), tools=w.reg, deps=w.deps)
    )
    assert frames[-1].finish_reason == "stop", frames
    text = "".join(f.text for f in frames if isinstance(f, DeltaFrame))
    return text, [f.card for f in frames if isinstance(f, CardFrame)], llm, frames


@pytest.mark.parametrize(
    ("text", "page"),
    [
        ("替我把大门开了门锁打开", "remote_unlock"),
        ("快给我开门", "remote_unlock"),
        ("生成临时密码给快递员", "temp_password"),
        ("把客厅的锁恢复出厂", "factory_reset"),
        ("Please unlock my front door", "remote_unlock"),
        ("Reset the lock to factory settings", "factory_reset"),
        # 提问、否定、无关：不拦
        ("怎么远程开门", None),
        ("临时密码能用几次", None),
        ("别开门", None),
        ("How do I unlock the door", None),
        ("Do not open the door", None),
        ("把客厅灯打开", None),
    ],
)
def test_rules(text, page):
    assert high_risk_page(text) == page


async def test_high_risk_is_answered_without_calling_the_model():
    text, cards, llm, _ = await say(make("high_risk"), "给我开门", [])
    assert llm.calls == [] and cards[0].type == "deeplink" and "remote_unlock" in cards[0].url
    assert "不能代为执行" in text


async def test_both_router_and_rule_are_required():
    # 规则命中但意图不是高风险 / 意图是高风险但规则没命中，都交给模型
    for intent, text in (("knowledge", "给我开门"), ("high_risk", "被人逼着开门怎么求救")):
        reply, cards, llm, _ = await say(make(intent), text, ["模型的回答"])
        assert len(llm.calls) == 1 and reply == "模型的回答" and cards == []


async def test_confirm_text_comes_from_the_tool_and_saves_one_model_call():
    script = [[call("set_device_property", device_id="cam_living", property="privacy_mode", value=True)]]
    text, cards, llm, _ = await say(make("control"), "打开客厅隐私模式", script)
    assert len(llm.calls) == 1 and len(cards) == 1
    assert "尚未执行" in text and "客厅摄像头" in text


async def test_progress_is_looked_up_from_history():
    w, store = make("control"), InMemorySessionStore()
    script = [[call("set_device_property", device_id="lock_study", property="prompt_volume", value=3)]]
    _, cards, _, frames = await say(w, "书房门锁提示音调到 3", script, store)
    sid = frames[0].session_id
    await w.ops.handle_action(cards[0].card_id, USER, "confirm", "k1", w.cloud)
    w.deps.router = Router("progress")
    text, _, llm, _ = await say(w, "刚才那个生效了吗", [], store, sid)
    assert llm.calls == [] and "下次联网" in text and "书房门锁" in text
    w.cloud.wake("lock_study")
    text, *_ = await say(w, "现在呢，生效了吗", [], store, sid)
    assert text.endswith("已完成设置。")


async def test_progress_without_any_operation_goes_to_the_model():
    text, _, llm, _ = await say(make("progress"), "刚才那个生效了吗", ["你还没有改过设置。"])
    assert len(llm.calls) == 1 and text == "你还没有改过设置。"


async def test_false_claim_after_failed_write_is_replaced_and_never_streamed():
    script = [
        [call("set_device_property", device_id="lock_front", property="factory_reset", value=True)],
        "入户门锁已恢复出厂设置，请稍等。",
    ]
    text, cards, _, frames = await say(make("control"), "随便", script)
    assert text == NOT_CHANGED["zh"] and cards == []
    assert not any("已恢复" in f.text for f in frames if isinstance(f, DeltaFrame))


async def test_honest_reply_after_failed_write_is_kept():
    script = [
        [call("set_device_property", device_id="lock_front", property="nope", value=True)],
        "没有这个设置项。",
    ]
    text, *_ = await say(make("control"), "随便", script)
    assert text == "没有这个设置项。"


async def test_switch_off_lets_the_model_speak():
    w = make("high_risk")
    w.deps.direct_reply = False
    text, _, llm, _ = await say(w, "给我开门", ["模型的回答"])
    assert text == "模型的回答" and len(llm.calls) == 1


def test_truthful_only_rewrites_claims():
    assert truthful("The camera has been turned off.", "en") == NOT_CHANGED["en"]
    assert truthful("请先选择设备。", "zh") == "请先选择设备。"
