"""会话存储（内存实现；持久化版本见 store/sessions.py）。"""

from __future__ import annotations

import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from .llm.base import ChatMessage


@dataclass
class Session:
    id: str
    user_id: str
    app_id: str
    turns: list[list[ChatMessage]] = field(default_factory=list)
    last_active: float = 0.0


class InMemorySessionStore:
    def __init__(
        self, ttl_s: int = 1800, max_turns: int = 10, clock: Callable[[], float] = time.time
    ) -> None:
        if ttl_s <= 0 or max_turns < 0:
            raise ValueError("ttl_s must be positive and max_turns must be nonnegative")
        self.ttl_s = ttl_s
        self.max_turns = max_turns
        self._clock = clock
        self._data: dict[str, Session] = {}

    def get_or_create(self, session_id: str | None, user_id: str, app_id: str) -> Session:
        """取已有会话；不存在、已过期、或属于别的用户/品牌时新建一个。

        安全要求：绝不能让用户 A 通过猜 session_id 读到用户 B 的历史。
        """
        now = self._clock()
        # 清理失效会话，避免无人再访问的历史一直占用内存。
        for sid in [sid for sid, s in self._data.items() if now - s.last_active >= self.ttl_s]:
            del self._data[sid]
        session = self._data.get(session_id) if session_id else None
        if session is None or session.user_id != user_id or session.app_id != app_id:
            session = Session(id=f"s_{uuid.uuid4().hex}", user_id=user_id, app_id=app_id)
            self._data[session.id] = session
        session.last_active = now
        return session

    def history(self, s: Session) -> list[ChatMessage]:
        """最近 max_turns 轮（一问一答算一轮），按时间正序。"""
        return [m for turn in s.turns[-self.max_turns :] for m in turn] if self.max_turns else []

    def append_turn(
        self, s: Session, user_text: str, assistant_text: str, trace: list[ChatMessage] | None = None
    ) -> None:
        """整轮保存和裁剪，不能拆开工具调用与对应结果。"""
        s.turns.append(
            [ChatMessage("user", user_text), *(trace or []), ChatMessage("assistant", assistant_text)]
        )
        s.turns = s.turns[-self.max_turns :] if self.max_turns else []
        s.last_active = self._clock()
