"""测试用的假模型：不联网、结果确定，单测和本地联调都用它。"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Callable

from .base import ChatMessage, LLMChunk, LLMError, ToolSpec


class FakeGateway:
    model = "fake"

    def __init__(
        self,
        reply: str | Callable[[list[ChatMessage]], str] | None = None,
        chunk_size: int = 2,
        fail_with: LLMError | None = None,
        fail_after_chunks: int = 0,
    ) -> None:
        self.reply = reply
        self.chunk_size = chunk_size
        self.fail_with = fail_with
        self.fail_after_chunks = fail_after_chunks
        self.calls: list[list[ChatMessage]] = []

    def _text(self, messages: list[ChatMessage]) -> str:
        if callable(self.reply):
            return self.reply(messages)
        if self.reply is not None:
            return self.reply
        users = [m.content for m in messages if m.role == "user"]
        user = users[-1]
        system = next((m.content for m in messages if m.role == "system"), "")
        locale = re.search(r"(?:用户语言：|User locale: )([^;；\s]+)", system)
        chinese = locale is None or locale.group(1).lower().startswith("zh")
        # 离线模型只验证语言和历史传递，不模拟设备知识或实际推理。
        if user.strip().lower().rstrip("?？") in ("我刚才问了什么", "what did i just ask"):
            if len(users) > 1:
                return f"你刚才问的是：{users[-2]}" if chinese else f"You just asked: {users[-2]}"
            return "这是本会话的第一条消息。" if chinese else "This is the first message in this session."
        return f"收到：{user}" if chinese else f"Received: {user}"

    async def stream_chat(
        self, messages: list[ChatMessage], tools: list[ToolSpec] | None = None
    ) -> AsyncIterator[LLMChunk]:
        self.calls.append(list(messages))
        text = self._text(messages)
        pieces = [text[i : i + self.chunk_size] for i in range(0, len(text), self.chunk_size)]
        for n, piece in enumerate(pieces):
            if self.fail_with is not None and n == self.fail_after_chunks:
                raise self.fail_with
            yield LLMChunk(delta=piece)
        if self.fail_with is not None and self.fail_after_chunks >= len(pieces):
            raise self.fail_with
        yield LLMChunk(
            finish_reason="stop",
            usage={"prompt_tokens": sum(len(m.content) for m in messages), "completion_tokens": len(text)},
        )
