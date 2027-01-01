"""兼容未来结束原因时，不能把已完成的回答转成错误。"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest

from app.agent import run_turn
from app.llm.base import ChatMessage, LLMChunk
from app.llm.fake import FakeGateway
from app.schemas import ChatRequest
from app.session import InMemorySessionStore
from tests.conftest import collect

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize("reason", ["stop", "length", "tool_calls", "content_filter", "future_reason"])
async def test_finish_reason_preserves_reply_history_and_usage(
    reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    class FinishedGateway(FakeGateway):
        async def stream_chat(self, messages: list[ChatMessage]) -> AsyncIterator[LLMChunk]:
            yield LLMChunk(delta="answer")
            yield LLMChunk(finish_reason=reason, usage={"prompt_tokens": 3, "completion_tokens": 2})

    store = InMemorySessionStore()
    request = ChatRequest(text="question")
    frames = await collect(run_turn(request, "u_test", FinishedGateway(), store))
    assert [frame.event for frame in frames] == ["status", "delta", "done"]
    assert frames[-1].finish_reason == (reason if reason in ("stop", "length") else "stop")
    assert frames[-1].usage.completion_tokens == 2
    session = store.get_or_create(frames[0].session_id, "u_test", request.client.app_id)
    assert [message.content for message in store.history(session)] == ["question", "answer"]
    if reason not in ("stop", "length"):
        assert reason in caplog.text and "using stop" in caplog.text
    else:
        assert not caplog.records
