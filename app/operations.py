"""写操作的状态机。

draft ──确认──▶ dispatched ──设备上报──▶ verified
  │                 │
  │                 └──设备休眠/离线──▶ pending_wake ──设备唤醒并上报──▶ verified
  ├──取消──▶ cancelled
  └──超时──▶ expired
下发报错 ──▶ failed

关键约束：
- 卡片只能由创建它的用户确认（防止 card_id 泄露后被别人点）；
- 幂等：同一个 idempotency_key 重复提交，返回第一次的结果，不重复下发；
- 已经到终态（verified/cancelled/expired/failed）或在途（pending_wake）的操作不会被再次下发。
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from .store.operations import SqliteOperationRepo

from .devices.mock_cloud import CloudError, MockDeviceCloud, PermissionDenied
from .schemas import ActionResponse
from .store.db import transaction

Status = Literal["draft", "dispatched", "pending_wake", "verified", "cancelled", "expired", "failed"]
FINAL = {"verified", "cancelled", "expired", "failed"}

MESSAGES = {
    "zh": {
        "verified": "已完成设置。",
        "processing": "正在下发，请稍后查询操作状态。",
        "pending_cancelled": "设备长时间没有联网，已撤销这次设置，不会生效。",
        "pending_unconfirmed": "暂时无法确认是否生效，请设备联网后核对。",
        "pending_wake": "指令已下发，设备当前无法远程唤醒，会在下次联网时生效。",
        "cancelled": "已取消，没有做任何修改。",
        "expired": "这张卡片已过期，请重新告诉我你想做什么。",
        "failed": "设置失败，请稍后再试。",
        "permission": "你没有修改这台设备设置的权限。",
    },
    "en": {
        "verified": "Done.",
        "processing": "Processing. Please check the operation status shortly.",
        "pending_cancelled": "The pending change was cancelled and will not apply.",
        "pending_unconfirmed": "Unable to confirm the result. Please check after the device connects.",
        "pending_wake": "Sent. The device can't be woken remotely right now; the change applies when it next connects.",
        "cancelled": "Cancelled. Nothing was changed.",
        "expired": "This card has expired. Please tell me again what you'd like to do.",
        "failed": "The change failed. Please try again later.",
        "permission": "You don't have permission to change this device's settings.",
    },
}


@dataclass
class Operation:
    operation_id: str
    card_id: str
    user_id: str
    lang: str  # zh / en，决定回执文案
    device_id: str
    props: dict[str, Any]  # ref -> 物模型值
    created_at: float
    expires_at: float
    status: Status = "draft"
    request_id: str | None = None
    report_seq: int = 0  # 下发时设备云的事件游标，用来找“之后”的上报
    app_id: str = "lechange"
    summary: str = ""
    dispatched_at: float | None = None
    message_key: str = ""


class OperationNotFound(Exception):
    pass


class OperationStore:
    def __init__(
        self,
        ttl_s: int = 300,
        clock: Callable[[], float] = time.time,
        repo: SqliteOperationRepo | None = None,
        pending_ttl_s: int = 7 * 24 * 3600,
        notifier: Any = None,
    ) -> None:
        from .store.db import connect
        from .store.operations import SqliteOperationRepo

        self.ttl_s, self.pending_ttl_s = ttl_s, pending_ttl_s
        self._clock, self.notifier = clock, notifier
        self.repo = repo if repo is not None else SqliteOperationRepo(connect(":memory:"))
        if notifier is not None and getattr(notifier, "conn", self.repo.conn) is not self.repo.conn:
            raise ValueError("Notifier and operation repository must share the connection")
        self._locks: dict[str, asyncio.Lock] = {}

    def create(
        self,
        user_id: str,
        lang: str,
        device_id: str,
        props: dict[str, Any],
        *,
        app_id: str = "lechange",
        summary: str = "",
    ) -> Operation:
        now = self._clock()
        op = Operation(
            operation_id=f"op_{uuid.uuid4().hex[:12]}",
            card_id=f"c_{uuid.uuid4().hex[:12]}",
            user_id=user_id,
            lang=lang,
            device_id=device_id,
            props=dict(props),
            created_at=now,
            expires_at=now + self.ttl_s,
            app_id=app_id,
            summary=summary,
        )
        self.repo.insert(op)
        return op

    def get_for_user(self, card_id: str, user_id: str) -> Operation:
        op = self.repo.get_by_card(card_id)
        if op is None or op.user_id != user_id:
            raise OperationNotFound(card_id)
        return op

    def get_by_id(self, operation_id: str, user_id: str) -> Operation:
        op = self.repo.get(operation_id)
        if op is None or op.user_id != user_id:
            raise OperationNotFound(operation_id)
        return op

    def response_for(self, op: Operation, key: str | None = None) -> ActionResponse:
        status = "processing" if op.status in ("draft", "dispatched") else op.status
        message = MESSAGES.get(op.lang, MESSAGES["en"])[key or op.message_key or status]
        return ActionResponse(
            card_id=op.card_id, operation_id=op.operation_id, status=status, message=message
        )

    async def handle_action(
        self, card_id: str, user_id: str, action: str, idempotency_key: str, cloud: MockDeviceCloud
    ) -> ActionResponse:
        self.get_for_user(card_id, user_id)
        lock = self._locks.setdefault(card_id, asyncio.Lock())
        try:
            async with lock:
                prior = self.repo.get_response(card_id, idempotency_key)
                if prior is not None:
                    return prior
                op = self.get_for_user(card_id, user_id)
                now = self._clock()
                if op.status != "draft":
                    return self.response_for(op)
                fields: dict[str, Any] = {}
                if now > op.expires_at:
                    target = "expired"
                elif action == "cancel":
                    target = "cancelled"
                elif action == "confirm":
                    target = "dispatched"
                    fields = {"report_seq": cloud.latest_seq(), "dispatched_at": now}
                else:
                    raise ValueError("invalid action")
                # CAS 是跨实例的执行权；输家不能将临时 processing 固化成幂等回执。
                won = self.repo.transition(op.operation_id, ["draft"], target, now, **fields)
                current = self.get_by_id(op.operation_id, user_id)
                if not won:
                    return self.response_for(current)
                response = (
                    await self._dispatch(current, cloud)
                    if target == "dispatched"
                    else self.response_for(current)
                )
                return self.repo.put_response(card_id, idempotency_key, response, self._clock())
        finally:
            current = self.repo.get_by_card(card_id)
            if current is not None and current.status != "draft" and self._locks.get(card_id) is lock:
                del self._locks[card_id]

    async def _dispatch(self, op: Operation, cloud: MockDeviceCloud) -> ActionResponse:
        try:
            result = await cloud.set_properties(op.user_id, op.device_id, op.props)
            self.repo.set_request_id(op.operation_id, result.request_id)
        except PermissionDenied:
            self.repo.transition(
                op.operation_id, ["dispatched"], "failed", self._clock(), message_key="permission"
            )
        except CloudError:
            self.repo.transition(op.operation_id, ["dispatched"], "failed", self._clock())
        except Exception:
            logging.getLogger(__name__).exception("设备下发失败：operation_id=%s", op.operation_id)
            self.repo.transition(op.operation_id, ["dispatched"], "failed", self._clock())
        else:
            self.refresh(op, cloud)
            # set_properties 可同步触发 watcher；不能把它已经写入的 verified 覆盖回 pending。
            self.repo.transition(op.operation_id, ["dispatched"], "pending_wake", self._clock())
        return self.response_for(self.get_by_id(op.operation_id, op.user_id))

    def _settle(self, op: Operation, target: str, kind: str, message_key: str = "") -> bool:
        item = None
        with transaction(self.repo.conn):
            won = self.repo.transition(
                op.operation_id, ["pending_wake"], target, self._clock(), message_key=message_key
            )
            if won and self.notifier is not None:
                item = self.notifier.record(self.get_by_id(op.operation_id, op.user_id), kind)
        if item is not None:
            try:
                self.notifier.deliver(item)
            except Exception:
                logging.getLogger(__name__).exception("通知投递失败：operation_id=%s", op.operation_id)
        return won

    def refresh(self, op: Operation, cloud: MockDeviceCloud) -> Operation:
        """只接受生效证据，不用服务端等待时长替平台判执行结果。"""
        current = self.get_by_id(op.operation_id, op.user_id)
        if current.status not in ("dispatched", "pending_wake"):
            return current
        latest = {r.ref: r.value for r in cloud.reports_since(current.report_seq, current.device_id)}
        if current.props and all(
            ref in latest and latest[ref] == value for ref, value in current.props.items()
        ):
            if current.status == "pending_wake":
                self._settle(current, "verified", "operation_verified")
            else:
                self.repo.transition(current.operation_id, ["dispatched"], "verified", self._clock())
        return self.get_by_id(current.operation_id, current.user_id)

    async def sweep(self, cloud: MockDeviceCloud) -> int:
        settled = 0
        outcomes = {
            "cancelled": ("expired", "operation_expired", "pending_cancelled"),
            "applied": ("verified", "operation_verified", ""),
            "not_found": ("expired", "operation_unconfirmed", "pending_unconfirmed"),
        }
        for op in self.repo.find_pending_before(self._clock() - self.pending_ttl_s):
            try:
                result = await cloud.cancel_pending(op.user_id, op.device_id, op.request_id)
            except CloudError:
                logging.getLogger(__name__).warning(
                    "撤销结果未知，等待重试：operation_id=%s", op.operation_id
                )
                continue
            if result not in outcomes:
                logging.getLogger(__name__).warning("平台撤销返回未知状态：operation_id=%s", op.operation_id)
                continue
            target, kind, message_key = outcomes[result]
            try:
                settled += self._settle(op, target, kind, message_key)
            except Exception:
                logging.getLogger(__name__).exception("操作收尾未提交：operation_id=%s", op.operation_id)
        return settled

    def status_of(self, operation_id: str, user_id: str, cloud: MockDeviceCloud) -> ActionResponse:
        return self.response_for(self.refresh(self.get_by_id(operation_id, user_id), cloud))
