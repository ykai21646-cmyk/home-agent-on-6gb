"""每轮预检索：查到给资料，查不到明说，出错能退回，引用和卡片对得上。"""

from __future__ import annotations

import pytest

from app.agent import run_turn
from app.llm.scripted import ScriptedGateway
from app.schemas import CardFrame, ChatRequest, DoneFrame
from app.session import InMemorySessionStore
from tests.conftest import collect
from tests.d5_support import USER, world5

pytestmark = pytest.mark.anyio


async def ask(w, text, answer, app_id="lechange", **script):
    llm = ScriptedGateway([answer])
    req = ChatRequest.model_validate({"text": text, "client": {"app_id": app_id}})
    frames = await collect(run_turn(req, USER, llm, InMemorySessionStore(), tools=w.reg, deps=w.deps))
    assert frames[-1].finish_reason == "stop"
    return llm.calls[0], frames


def on():
    w = world5()
    w.deps.kb_prefetch = True
    return w


async def test_hit_goes_right_before_the_user_message_and_tool_is_removed():
    first, _ = await ask(on(), "通道模式是什么", "门锁常开 [1]。")
    assert first.messages[-1].content == "通道模式是什么"
    assert first.messages[-2].role == "system" and "常开模式" in first.messages[-2].content
    names = {t.name for t in first.tools}
    assert "kb_search" not in names and "get_model_capabilities" in names


async def test_only_cited_sources_are_shown_and_before_done():
    _, frames = await ask(on(), "通道模式是什么", "门锁常开 [2]。")
    cards = [f.card for f in frames if isinstance(f, CardFrame)]
    assert len(cards) == 1 and [i.ref for i in cards[0].items] == [2]
    assert isinstance(frames[-1], DoneFrame) and isinstance(frames[-2], CardFrame)


async def test_no_citation_or_unknown_number_means_no_card():
    for answer in ("好的，请确认。", "门锁常开 [9]。"):
        _, frames = await ask(on(), "通道模式是什么", answer)
        assert not [f for f in frames if isinstance(f, CardFrame)]


async def test_miss_tells_the_model_nothing_was_found():
    w = on()
    w.deps.kb.min_score = 2.0  # 余弦不可能超过 1，等于强制查不到
    first, frames = await ask(w, "门锁能防水吗", "没有找到相关说明 [1]。")
    assert "没有找到" in first.messages[-2].content
    assert not [f for f in frames if isinstance(f, CardFrame)]


async def test_search_failure_keeps_the_tool_for_the_model():
    w = on()

    async def boom(*a, **k):
        raise RuntimeError("embedding down")

    w.deps.kb.search = boom
    first, _ = await ask(w, "通道模式是什么", "稍等。")
    assert [m.role for m in first.messages] == ["system", "user"]
    assert "kb_search" in {t.name for t in first.tools}


async def test_switch_off_keeps_old_behaviour():
    first, _ = await ask(world5(), "通道模式是什么", "稍等。")
    assert [m.role for m in first.messages] == ["system", "user"]
    assert "kb_search" in {t.name for t in first.tools}


async def test_english():
    first, _ = await ask(on(), "Do the lights stay on in privacy mode?", "No [1].", app_id="imou_life")
    assert first.messages[-2].content.startswith(("Help-center references", "The help center was searched"))
