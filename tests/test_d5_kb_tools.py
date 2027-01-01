"""T3：kb_search / get_model_capabilities 工具，以及它们在对话里的表现。"""

import json

import pytest

from app.agent import run_turn
from app.history import compact_tool_result
from app.llm.scripted import ScriptedGateway, call
from app.schemas import ChatRequest, ClientInfo
from app.session import InMemorySessionStore
from tests.conftest import collect
from tests.d3_support import run_tool
from tests.d5_support import USER, world5

pytestmark = pytest.mark.anyio


async def test_kb_search_returns_numbered_results_and_sources_card():
    w = world5()
    r = await run_tool(w.reg, w.ctx(), "kb_search", query="临时密码最多能生成几个")
    results = r.data["results"]
    assert [x["ref"] for x in results] == list(range(1, len(results) + 1))
    assert results[0]["doc_id"] == "lock-temp-password" and "10 个" in results[0]["text"]
    assert r.card.type == "sources" and [i.ref for i in r.card.items] == [x["ref"] for x in results]
    assert r.card.fallback_text.startswith("[1]")


async def test_kb_search_filters_by_device_model():
    w = world5()
    # lock_study 是 国内K1-W：单向锁的文档适用，人脸文档不适用
    r = await run_tool(w.reg, w.ctx(), "kb_search", query="为什么总显示离线", device_id="lock_study")
    assert r.data["results"][0]["doc_id"] == "lock-oneway"
    r2 = await run_tool(w.reg, w.ctx(), "kb_search", query="人脸识别身高", device_id="lock_study")
    assert all(x["doc_id"] != "lock-face" for x in r2.data.get("results", []))


async def test_kb_search_other_users_device_is_not_found():
    w = world5()
    r = await run_tool(w.reg, w.ctx(user_id="u_parent"), "kb_search", query="离线", device_id="lock_study")
    assert r.data["error"] == "device_not_found"


async def test_kb_search_says_so_when_nothing_relevant():
    w = world5()
    w.deps.kb.min_score = 0.99  # 阈值调到不可能达到：等价于“知识库里没有”
    r = await run_tool(w.reg, w.ctx(), "kb_search", query="临时密码最多能生成几个")
    assert r.data["results"] == [] and r.data["reason"] == "no_relevant_docs"
    assert r.card is None and r.data["say"]


async def test_english_falls_back_to_chinese_docs():
    w = world5()
    r = await run_tool(w.reg, w.ctx(app_id="imou_life"), "kb_search", query="临时密码 生成 几个")
    assert r.data["source_lang"] == "zh" and r.data["results"][0]["doc_id"] == "lock-temp-password"
    r2 = await run_tool(w.reg, w.ctx(app_id="imou_life"), "kb_search", query="privacy mode lights off")
    assert "source_lang" not in r2.data and r2.data["results"][0]["doc_id"] == "en-ipc-privacy"


async def test_kb_unavailable():
    w = world5()
    w.deps.kb = None
    r = await run_tool(w.reg, w.ctx(), "kb_search", query="通道模式")
    assert r.data["error"] == "kb_unavailable"


async def test_capabilities_come_from_structured_data():
    w = world5()
    r = await run_tool(w.reg, w.ctx(), "get_model_capabilities", device_id="lock_front")
    assert r.data["model"] == "LIGHT1-vip"
    assert r.data["key_capacity"]["fingerprint"] == 100 and r.data["key_capacity"]["face"] == 20
    assert r.data["face_height_range"] == "1.2m-2.0m"
    assert "remote_unlock" in r.data["supported"]
    other = await run_tool(w.reg, w.ctx(user_id="u_parent"), "get_model_capabilities", device_id="lock_front")
    assert other.data["error"] == "device_not_found"


def test_history_keeps_only_pointers_for_kb_results():
    data = {
        "results": [{"ref": 1, "doc_id": "lock-modes", "title": "t", "section": "s", "text": "很长" * 300}]
    }
    assert compact_tool_result("kb_search", data) == {
        "results": [{"ref": 1, "doc_id": "lock-modes", "section": "s"}]
    }
    empty = {"results": [], "reason": "no_relevant_docs", "say": "x"}
    assert compact_tool_result("kb_search", empty) == {"results": [], "reason": "no_relevant_docs"}


async def test_chat_turn_emits_sources_card():
    w = world5()
    llm = ScriptedGateway([[call("kb_search", "c1", query="通道模式是什么")], "通道模式是常开模式 [1]。"])
    req = ChatRequest(text="通道模式是什么", client=ClientInfo(app_id="lechange"))
    frames = await collect(run_turn(req, USER, llm, InMemorySessionStore(), tools=w.reg, deps=w.deps))
    card = next(f for f in frames if f.event == "card").card
    assert card.type == "sources" and card.items[0].doc_id == "lock-modes"
    tool_msg = json.loads(llm.calls[1].messages[-1].content)
    assert "text" in tool_msg["results"][0], "发给模型的是完整原文；只有存进历史的才压缩"
