"""内部堆栈要可定位，上游异常正文则不能进入日志。"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from app.agent import run_turn
from app.llm.base import ChatMessage, LLMChunk, LLMError
from app.llm.fake import FakeGateway
from app.schemas import ChatRequest
from app.session import InMemorySessionStore
from tests.conftest import collect

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("internal", [False, True])
async def test_exception_logging_and_failed_history(internal: bool, caplog: pytest.LogCaptureFixture) -> None:
    class BrokenGateway(FakeGateway):
        async def stream_chat(self, messages: list[ChatMessage]) -> AsyncIterator[LLMChunk]:
            yield LLMChunk(delta="partial")
            if internal:
                raise KeyError("missing_field")
            raise LLMError("upstream", "private upstream message")

    store = InMemorySessionStore()
    request = ChatRequest(text="question")
    frames = await collect(run_turn(request, "u_test", BrokenGateway(), store))
    assert [frame.event for frame in frames] == ["status", "delta", "error", "done"]
    assert frames[-1].finish_reason == "error"
    assert frames[-2].code == ("internal" if internal else "upstream")
    session = store.get_or_create(frames[0].session_id, "u_test", request.client.app_id)
    assert store.history(session) == []
    record = caplog.records[-1]
    if internal:
        assert record.exc_info is not None and record.exc_info[0] is KeyError
        assert "Traceback" in caplog.text and "missing_field" in caplog.text
    else:
        assert record.exc_info is None
        assert "private upstream message" not in caplog.text
