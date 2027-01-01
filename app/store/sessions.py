"""会话的 SQLite 实现。接口和 InMemorySessionStore 一样，换存储不改编排层。

生产上：会话元数据和最近几轮放 Redis（读多、要快、可以过期），完整对话异步落 MySQL（审计、评测回放）。
这里用 db.py 里的 sessions / turns 两张表模拟“能扛重启”的那部分。

验收：pytest tests/test_d4_sessions.py（同一套测试也会跑你的内存版）
"""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from collections.abc import Callable

from ..llm.base import ChatMessage
from ..session import Session


class SqliteSessionStore:
    def __init__(
        self,
        conn: sqlite3.Connection,
        ttl_s: int = 1800,
        max_turns: int = 10,
        clock: Callable[[], float] = time.time,  # 落库必须用墙上时间，不能用 monotonic
    ) -> None:
        if ttl_s <= 0 or max_turns < 0:
            raise ValueError("ttl_s must be positive and max_turns must be nonnegative")
        self.conn = conn
        self.ttl_s = ttl_s
        self.max_turns = max_turns
        self._clock = clock

    def get_or_create(self, session_id: str | None, user_id: str, app_id: str) -> Session:
        """规则同内存版：不存在、过期、用户或品牌对不上，一律新建，不报错、不泄露存在性。命中时刷新 last_active。"""
        now = self._clock()
        row = (
            self.conn.execute(
                "SELECT id, user_id, app_id, last_active FROM sessions WHERE id=? AND user_id=? AND app_id=? AND last_active>?",
                (session_id, user_id, app_id, now - self.ttl_s),
            ).fetchone()
            if session_id
            else None
        )
        if row is not None:
            self.conn.execute("UPDATE sessions SET last_active=? WHERE id=?", (now, row["id"]))
            return Session(row["id"], user_id, app_id, last_active=now)
        session = Session(f"s_{uuid.uuid4().hex}", user_id, app_id, last_active=now)
        self.conn.execute(
            "INSERT INTO sessions (id,user_id,app_id,created_at,last_active) VALUES (?,?,?,?,?)",
            (session.id, user_id, app_id, now, now),
        )
        return session

    def history(self, s: Session) -> list[ChatMessage]:
        """最近 max_turns 轮，按时间正序展开成消息列表。用 ChatMessage.from_dict 还原。"""
        if not self.max_turns:
            return []
        rows = self.conn.execute(
            "SELECT messages FROM turns WHERE session_id=? ORDER BY turn_no DESC LIMIT ?",
            (s.id, self.max_turns),
        ).fetchall()
        return [ChatMessage.from_dict(m) for row in reversed(rows) for m in json.loads(row["messages"])]

    def append_turn(
        self,
        s: Session,
        user_text: str,
        assistant_text: str,
        trace: list[ChatMessage] | None = None,
    ) -> None:
        """写一行 turns：messages = [user, *trace, assistant] 的 to_dict() 列表。

        turn_no 怎么算？两个实例同时往同一个会话写，先 SELECT MAX 再 INSERT 会撞主键。
        提示：INSERT ... SELECT COALESCE(MAX(turn_no), 0) + 1 ... 一条语句完成。
        """
        now = self._clock()
        turn = [ChatMessage("user", user_text), *(trace or []), ChatMessage("assistant", assistant_text)]
        payload = json.dumps([m.to_dict() for m in turn], ensure_ascii=False)
        self.conn.execute(
            "INSERT INTO turns(session_id,turn_no,messages,created_at) "
            "SELECT ?,COALESCE(MAX(turn_no),0)+1,?,? FROM turns WHERE session_id=?",
            (s.id, payload, now, s.id),
        )
        self.conn.execute("UPDATE sessions SET last_active=? WHERE id=?", (now, s.id))
        s.last_active = now
