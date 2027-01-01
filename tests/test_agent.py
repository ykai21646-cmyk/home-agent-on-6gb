import pytest

from app.agent import run_turn
from app.llm.base import LLMError
from app.llm.fake import FakeGateway
from app.schemas import ChatRequest, ClientInfo
from app.session import InMemorySessionStore
from tests.conftest import collect

pytestmark = pytest.mark.anyio


def req(text, session_id=None, app_id="lechange", locale=None):
    return ChatRequest(text=text, session_id=session_id, client=ClientInfo(app_id=app_id, locale=locale))


async def test_frame_order_and_ids():
    frames = await collect(
        run_turn(req("隐私模式是什么"), "u1", FakeGateway(reply="隐私模式会关闭画面"), InMemorySessionStore())
    )
    kinds = [f.event for f in frames]
    assert kinds[0] == "status" and kinds[-1] == "done"
    assert set(kinds[1:-1]) == {"delta"}
    assert len({f.message_id for f in frames}) == 1
    assert "".join(f.text for f in frames if f.event == "delta") == "隐私模式会关闭画面"
    assert frames[-1].finish_reason == "stop" and frames[-1].usage is not None


async def test_multi_turn_history_sent_to_model():
    llm, st = FakeGateway(), InMemorySessionStore()
    f1 = await collect(run_turn(req("第一句"), "u1", llm, st))
    sid = f1[0].session_id
    await collect(run_turn(req("第二句", session_id=sid), "u1", llm, st))
    sent = llm.calls[-1]
    assert sent[0].role == "system"
    assert [m.content for m in sent[1:]] == ["第一句", "收到：第一句", "第二句"]


async def test_brand_system_prompt():
    llm = FakeGateway()
    await collect(run_turn(req("hi", app_id="imou_life"), "u1", llm, InMemorySessionStore()))
    assert "yeemo" in llm.calls[0][0].content


async def test_llm_error_ends_with_error_then_done_and_not_saved():
    st = InMemorySessionStore()
    llm = FakeGateway(
        reply="一半一半", fail_with=LLMError("rate_limited", retryable=True), fail_after_chunks=1
    )
    frames = await collect(run_turn(req("你好"), "u1", llm, st))
    kinds = [f.event for f in frames]
    assert kinds == ["status", "delta", "error", "done"]
    assert frames[-2].code == "rate_limited" and "稍后" in frames[-2].message
    assert frames[-1].finish_reason == "error"
    session = st.get_or_create(frames[0].session_id, "u1", "lechange")
    assert st.history(session) == []


async def test_error_message_follows_locale():
    llm = FakeGateway(fail_with=LLMError("timeout"))
    frames = await collect(run_turn(req("hi", app_id="imou_life"), "u1", llm, InMemorySessionStore()))
    assert frames[-2].event == "error" and "again" in frames[-2].message


async def test_unexpected_exception_still_closes_stream():
    class Boom(FakeGateway):
        async def stream_chat(self, messages):
            raise RuntimeError("bug")
            yield  # pragma: no cover

    frames = await collect(run_turn(req("x"), "u1", Boom(), InMemorySessionStore()))
    assert [f.event for f in frames] == ["status", "error", "done"]
    assert frames[1].code == "internal"
