"""写操作的持久化（SQLite 实现，生产换 MySQL）。

为什么不能再靠 asyncio.Lock 防重复下发：
线上至少两台实例，用户第一次点确认打到 A，网络重试打到 B。两台机器的内存锁互相看不见。
能跨实例保证“只下发一次”的只有数据库：

    UPDATE operations SET status='dispatched' WHERE operation_id=? AND status='draft'

这条语句是原子的，两台实例同时执行，只有一台 rowcount == 1，赢的那台去下发，输的那台什么都不做。
这就是 compare-and-set（CAS）。状态机里每一次状态变化都走 transition()，都是 CAS。

验收：pytest tests/test_d4_operations.py
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable
from typing import Any

from ..operations import Operation
from ..schemas import ActionResponse

OPEN = ("dispatched", "pending_wake")
_FIELDS = ("request_id", "report_seq", "message_key", "dispatched_at")


def _row_to_op(row: sqlite3.Row) -> Operation:
    return Operation(
        operation_id=row["operation_id"],
        card_id=row["card_id"],
        user_id=row["user_id"],
        lang=row["lang"],
        device_id=row["device_id"],
        props=json.loads(row["props"]),
        created_at=row["created_at"],
        expires_at=row["expires_at"],
        status=row["status"],
        request_id=row["request_id"],
        report_seq=row["report_seq"],
        message_key=row["message_key"],
        app_id=row["app_id"],
        summary=row["summary"],
        dispatched_at=row["dispatched_at"],
    )


class SqliteOperationRepo:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn

    def insert(self, op: Operation) -> None:
        self.conn.execute(
            "INSERT INTO operations (operation_id, card_id, user_id, app_id, lang, device_id, props, summary,"
            " status, message_key, request_id, report_seq, created_at, expires_at, dispatched_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                op.operation_id,
                op.card_id,
                op.user_id,
                op.app_id,
                op.lang,
                op.device_id,
                json.dumps(op.props, ensure_ascii=False),
                op.summary,
                op.status,
                op.message_key,
                op.request_id,
                op.report_seq,
                op.created_at,
                op.expires_at,
                op.dispatched_at,
                op.created_at,
            ),
        )

    def get(self, operation_id: str) -> Operation | None:
        row = self.conn.execute("SELECT * FROM operations WHERE operation_id = ?", (operation_id,)).fetchone()
        return _row_to_op(row) if row else None

    def get_by_card(self, card_id: str) -> Operation | None:
        row = self.conn.execute("SELECT * FROM operations WHERE card_id = ?", (card_id,)).fetchone()
        return _row_to_op(row) if row else None

    def transition(self, operation_id: str, from_: Iterable[str], to: str, now: float, **fields: Any) -> bool:
        """CAS：只有当前状态在 from_ 里才改成 to（同时更新 updated_at=now 和 fields），返回是否改成功。

        - 必须是一条 UPDATE ... WHERE operation_id=? AND status IN (...)，用 cursor.rowcount 判断；
          先 SELECT 再 UPDATE 不是原子的，两台实例会同时“看到 draft”。
        - fields 只允许 _FIELDS 里的列，其他键抛 ValueError（列名拼进 SQL，不校验就是注入点）。
        """
        invalid = set(fields) - set(_FIELDS)
        if invalid:
            raise ValueError("Unknown operation field")
        statuses = tuple(from_)
        if not statuses:
            return False
        assignments = ["status=?", "updated_at=?", *[f"{name}=?" for name in fields]]
        placeholders = ",".join("?" for _ in statuses)
        cursor = self.conn.execute(
            f"UPDATE operations SET {','.join(assignments)} WHERE operation_id=? AND status IN ({placeholders})",
            (to, now, *fields.values(), operation_id, *statuses),
        )
        return cursor.rowcount == 1

    def set_request_id(self, operation_id: str, request_id: str) -> None:
        """记录设备云返回的 request_id（排查问题用），不改状态。"""
        self.conn.execute(
            "UPDATE operations SET request_id=? WHERE operation_id=?", (request_id, operation_id)
        )

    def find_open(self, device_id: str) -> list[Operation]:
        """这台设备上所有在途（dispatched / pending_wake）的操作，按创建时间排序。上报回调用它。"""
        rows = self.conn.execute(
            "SELECT * FROM operations WHERE device_id=? AND status IN (?,?) ORDER BY created_at,operation_id",
            (device_id, *OPEN),
        ).fetchall()
        return [_row_to_op(row) for row in rows]

    def find_pending_before(self, dispatched_before: float) -> list[Operation]:
        """status = pending_wake 且 dispatched_at < dispatched_before 的操作。定时扫描用它。"""
        rows = self.conn.execute(
            "SELECT * FROM operations WHERE status='pending_wake' AND dispatched_at<? ORDER BY dispatched_at,operation_id",
            (dispatched_before,),
        ).fetchall()
        return [_row_to_op(row) for row in rows]

    def get_response(self, card_id: str, key: str) -> ActionResponse | None:
        """查幂等记录；没有返回 None。"""
        row = self.conn.execute(
            "SELECT response FROM action_responses WHERE card_id=? AND idempotency_key=?", (card_id, key)
        ).fetchone()
        return ActionResponse.model_validate_json(row["response"]) if row else None

    def put_response(self, card_id: str, key: str, response: ActionResponse, now: float) -> ActionResponse:
        """先到先得：同一个 (card_id, key) 已经有记录就不覆盖，返回已有的那条；没有就写入并返回它。

        提示：INSERT OR IGNORE（MySQL 是 INSERT IGNORE / ON DUPLICATE KEY）+ 再读一次。
        """
        self.conn.execute(
            "INSERT OR IGNORE INTO action_responses(card_id,idempotency_key,response,created_at) VALUES (?,?,?,?)",
            (card_id, key, response.model_dump_json(), now),
        )
        saved = self.get_response(card_id, key)
        assert saved is not None
        return saved
