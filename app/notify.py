"""主动通知：pending_wake 的操作最终生效（或超时没生效）时告诉用户。

三条送达路径（见 schemas.py 的说明）：收件箱补拉、前台 SSE 实时流、后台系统推送。
收件箱是唯一的事实来源，另外两条只是“尽快送到”的加速通道，丢了也能补拉回来。

去重靠 notifications.dedupe_key 的唯一索引：
同一个操作的同一种结果，不管被上报回调、查询接口、定时扫描触发多少次，只会插入成功一次，
只有插入成功的那一次才往外推。

验收：pytest tests/test_d4_notify.py
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal, Protocol

from .operations import Operation
from .schemas import NotificationItem, NotificationList

log = logging.getLogger("xiaole.notify")

SettledKind = Literal["operation_verified", "operation_expired", "operation_unconfirmed"]

TEXT = {
    "zh": {
        "operation_verified": ("设置已生效", "{summary}，设备联网后已生效。"),
        "operation_expired": ("设置已撤销", "{summary}：设备长时间没有联网，已撤销这次设置，不会生效。"),
        "operation_unconfirmed": ("设置结果待确认", "{summary}：暂时无法确认是否生效，请设备联网后核对。"),
    },
    "en": {
        "operation_verified": ("Setting applied", "{summary} was applied when the device came online."),
        "operation_expired": (
            "Setting cancelled",
            "{summary}: the pending change was cancelled and will not apply.",
        ),
        "operation_unconfirmed": (
            "Setting result unconfirmed",
            "{summary}: unable to confirm the result; please check after the device connects.",
        ),
    },
}


class PushGateway(Protocol):
    def send(self, user_id: str, item: NotificationItem) -> None: ...


class MockPush:
    """模拟推送通道（APNs / FCM / 厂商通道）。真实实现按 item.app_id 选择 App 的推送证书。"""

    def __init__(self) -> None:
        self.sent: list[tuple[str, NotificationItem]] = []

    def send(self, user_id: str, item: NotificationItem) -> None:
        self.sent.append((user_id, item))


def _row_to_item(row: sqlite3.Row) -> NotificationItem:
    return NotificationItem(
        notification_id=row["notification_id"],
        seq=row["seq"],
        app_id=row["app_id"],
        kind=row["kind"],
        operation_id=row["operation_id"],
        card_id=row["card_id"],
        device_id=row["device_id"],
        title=row["title"],
        body=row["body"],
        created_at=datetime.fromtimestamp(row["created_at"], UTC),
    )


class NotificationCenter:
    def __init__(
        self,
        conn: sqlite3.Connection,
        push: PushGateway | None = None,
        clock: Callable[[], float] = time.time,
        queue_size: int = 100,
    ) -> None:
        self.conn = conn
        self.push = push
        self._clock = clock
        self._queue_size = queue_size
        self._subscribers: dict[str, set[asyncio.Queue[NotificationItem]]] = defaultdict(set)

    def record(self, op: Operation, kind: SettledKind) -> NotificationItem | None:
        """只写收件箱；唯一键防重复，与状态共用外层事务才能一起回滚。"""
        title, template = TEXT.get(op.lang, TEXT["en"])[kind]
        body = template.format(summary=op.summary or op.device_id)
        cursor = self.conn.execute(
            "INSERT OR IGNORE INTO notifications(notification_id,dedupe_key,user_id,app_id,kind,operation_id,"
            "card_id,device_id,title,body,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                f"n_{uuid.uuid4().hex[:12]}",
                f"{op.operation_id}:{kind}",
                op.user_id,
                op.app_id,
                kind,
                op.operation_id,
                op.card_id,
                op.device_id,
                title,
                body,
                self._clock(),
            ),
        )
        if cursor.rowcount != 1:
            return None
        row = self.conn.execute("SELECT * FROM notifications WHERE seq=?", (cursor.lastrowid,)).fetchone()
        item = _row_to_item(row)
        return item

    def deliver(self, item: NotificationItem) -> None:
        """收件箱已提交之后才调用；用户归属从收件箱取，不信任外部输入。"""
        if self.conn.in_transaction:
            raise RuntimeError("Notifications must be delivered after commit")
        row = self.conn.execute(
            "SELECT user_id FROM notifications WHERE notification_id=?", (item.notification_id,)
        ).fetchone()
        if row is not None:
            self._fan_out(row["user_id"], item)

    def notify_operation(self, op: Operation, kind: SettledKind) -> NotificationItem | None:
        item = self.record(op, kind)
        if item is not None:
            self.deliver(item)
        return item

    def _fan_out(self, user_id: str, item: NotificationItem) -> None:
        """推给这个用户所有在线的订阅队列（put_nowait），再交给 self.push（如果有）。

        - 队列满了（asyncio.QueueFull）：记 warning，跳过这一路，不能抛出去；
        - push.send 抛异常：记日志，不能抛出去。
        任何一路失败都不影响收件箱——收件箱已经写进数据库了。
        """
        for q in tuple(self._subscribers.get(user_id, ())):
            try:
                q.put_nowait(item)
            except asyncio.QueueFull:
                log.warning("通知订阅队列已满：seq=%s", item.seq)
        if self.push is not None:
            try:
                self.push.send(user_id, item)
            except Exception:
                log.exception("通知推送失败：seq=%s", item.seq)

    def list_for_user(self, user_id: str, after: int = 0, limit: int = 50) -> NotificationList:
        """该用户 seq > after 的通知，按 seq 升序，最多 limit 条。
        next_after = 最后一条的 seq；没有新通知时等于传入的 after。
        """
        rows = self.conn.execute(
            "SELECT * FROM notifications WHERE user_id=? AND seq>? ORDER BY seq LIMIT ?",
            (user_id, after, limit),
        ).fetchall()
        items = [_row_to_item(row) for row in rows]
        return NotificationList(items=items, next_after=items[-1].seq if items else after)

    def subscribe(self, user_id: str) -> asyncio.Queue[NotificationItem]:
        """给前台 SSE 连接用：新建 asyncio.Queue(maxsize=self._queue_size)，登记到 self._subscribers[user_id]，返回它。"""
        q: asyncio.Queue[NotificationItem] = asyncio.Queue(maxsize=self._queue_size)
        self._subscribers[user_id].add(q)
        return q

    def unsubscribe(self, user_id: str, q: asyncio.Queue[NotificationItem]) -> None:
        """连接断开时调用：移除队列；该用户没有队列了就把键也删掉（不然 dict 只增不减）。"""
        subscribers = self._subscribers.get(user_id)
        if subscribers is None:
            return
        subscribers.discard(q)
        if not subscribers:
            del self._subscribers[user_id]
