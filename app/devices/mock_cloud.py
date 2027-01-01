"""模拟设备云（替代 SaaS 设备接口 + PaaS/DMS + 设备本身）。

它刻意复现真实设备平台常见的“坑”，让工具层从第一天就处理这些情况：
- 设备有四种在线状态，休眠不保活 / 离线时写操作只能进“离线配置”排队，等设备唤醒才生效；
- 读到的属性带上报时间，不是实时值；
- 权限：只有设备主人或被授予 device_manage 权限的共享用户才能改配置；
- 物模型只认 ref 和物模型取值（catalog 负责翻译）。

接口全部是 async，和以后换成真实 HTTP 客户端时保持一致。

另外：subscribe(listener)。真实平台里，设备属性上报经 MQTT → DMS → 消息队列（Kafka）
推给订阅方；这里用同步回调模拟“平台推送上报事件”。注意两点（真实 MQ 也一样）：
- 同一批上报可能推送多次（至少一次投递），订阅方必须幂等；
- 回调里不要做耗时操作，更不要抛异常（抛了也只会被记日志，不会影响设备侧）。

另外：cancel_pending(user_id, device_id, request_id)，撤销还在离线配置队列里的指令。
平台撤销是“原子地查并删”：要么还没执行、撤销成功（cancelled），要么已经执行过（applied），
要么平台不认识这个 request_id（not_found，比如队列被设备复位清空）。
只有平台确认撤销了，我们才能告诉用户“不会生效”。
"""

from __future__ import annotations

import copy
import itertools
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any

log = logging.getLogger("xiaole.mock_cloud")

SEED_DIR = Path(__file__).resolve().parent.parent.parent / "seed"


class OnlineState(StrEnum):
    ONLINE = "online"  # 常电在线，指令即时生效
    SLEEP_KEEPALIVE = "sleep_keepalive"  # 休眠保活：平台能唤醒，指令约 2 秒内生效
    SLEEP_NO_KEEPALIVE = "sleep_no_keepalive"  # 省电/超省电/单向锁：平台唤醒不了，只能排队
    OFFLINE = "offline"  # 离线：只能排队


class CloudError(Exception):
    code = "cloud_error"


class DeviceNotFound(CloudError):
    code = "device_not_found"


class PermissionDenied(CloudError):
    code = "permission_denied"


class BadRequest(CloudError):
    code = "bad_request"


@dataclass
class Device:
    device_id: str
    name: str
    room: str
    model: str
    category: str  # ipc / smart_lock
    owner_user_id: str
    online_state: OnlineState
    properties: dict[str, Any] = field(default_factory=dict)  # ref -> 物模型值
    reported_at: dict[str, float] = field(default_factory=dict)  # ref -> 上报时间戳
    shared_with: dict[str, set[str]] = field(default_factory=dict)  # user_id -> 权限集合
    pending: list[dict[str, Any]] = field(default_factory=list)  # 离线配置队列


@dataclass
class SetResult:
    request_id: str
    status: str  # applied / queued
    applied_at: float | None = None


@dataclass
class PropertyReport:
    seq: int
    device_id: str
    ref: str
    value: Any
    reported_at: float


def load_capabilities() -> dict[str, dict]:
    caps: dict[str, dict] = {}
    for fname in ("capability_matrix.json", "capability_ipc.json"):
        for c in json.loads((SEED_DIR / fname).read_text(encoding="utf-8")):
            caps[c["model"]] = c
    return caps


class MockDeviceCloud:
    def __init__(self, clock: Callable[[], float] = time.time):
        self._clock = clock
        self._devices: dict[str, Device] = {}
        self._reports: list[PropertyReport] = []
        self._seq = itertools.count(1)
        self._req = itertools.count(1)
        self._listeners: list[Callable[[list[PropertyReport]], None]] = []
        self._applied: set[str] = set()  # 已经执行过的 request_id
        self.fail_cancel = False  # 测试用：模拟撤销接口网络错误
        self.capabilities = load_capabilities()

    # ---------------- 订阅上报 ----------------
    def subscribe(self, listener: Callable[[list[PropertyReport]], None]) -> None:
        """注册上报事件回调。每次设备上报（立即生效或唤醒后执行离线配置）都会同步调用一次。"""
        self._listeners.append(listener)

    def _publish(self, reports: list[PropertyReport]) -> None:
        if not reports:
            return
        for listener in list(self._listeners):
            try:
                listener(list(reports))
            except Exception:
                log.exception("report listener failed")

    # ---------------- 管理（测试/联调用） ----------------
    def add_device(self, device: Device) -> Device:
        now = self._clock()
        device.reported_at = {ref: now for ref in device.properties}
        self._devices[device.device_id] = device
        return device

    def set_online_state(self, device_id: str, state: OnlineState) -> None:
        self._devices[device_id].online_state = state

    def wake(self, device_id: str) -> list[PropertyReport]:
        """模拟设备被唤醒（有人按门铃、开门等）：拉取离线配置并上报。"""
        d = self._devices[device_id]
        if d.online_state in (OnlineState.SLEEP_NO_KEEPALIVE, OnlineState.OFFLINE):
            d.online_state = OnlineState.SLEEP_KEEPALIVE if d.category == "smart_lock" else OnlineState.ONLINE
        reports: list[PropertyReport] = []
        for item in d.pending:
            reports += self._apply(d, item["props"])
            self._applied.add(item["request_id"])
        d.pending.clear()
        return reports

    # ---------------- 读 ----------------
    async def list_devices(self, user_id: str) -> list[Device]:
        return [d for d in self._devices.values() if d.owner_user_id == user_id or user_id in d.shared_with]

    async def get_device(self, user_id: str, device_id: str) -> Device:
        d = self._devices.get(device_id)
        if d is None or not (d.owner_user_id == user_id or user_id in d.shared_with):
            raise DeviceNotFound(device_id)  # 别人的设备一律当不存在，不泄露存在性
        return d

    async def get_properties(
        self, user_id: str, device_id: str, refs: list[str]
    ) -> dict[str, tuple[Any, float]]:
        d = await self.get_device(user_id, device_id)
        return {r: (copy.deepcopy(d.properties[r]), d.reported_at[r]) for r in refs if r in d.properties}

    # ---------------- 写 ----------------
    async def set_properties(self, user_id: str, device_id: str, props: dict[str, Any]) -> SetResult:
        d = await self.get_device(user_id, device_id)
        if d.owner_user_id != user_id and "device_manage" not in d.shared_with.get(user_id, set()):
            raise PermissionDenied(device_id)
        unknown = [r for r in props if r not in d.properties]
        if unknown:
            raise BadRequest(f"unknown refs: {unknown}")
        rid = f"req_{next(self._req)}"
        if d.online_state in (OnlineState.ONLINE, OnlineState.SLEEP_KEEPALIVE):
            self._applied.add(rid)
            self._apply(d, props)
            return SetResult(rid, "applied", self._clock())
        d.pending.append({"request_id": rid, "props": dict(props)})
        return SetResult(rid, "queued")

    # ---------------- 开发联调（前端设备模拟器用） ----------------
    def simulate_report(self, device_id: str, props: dict[str, Any]) -> list[PropertyReport]:
        """模拟设备主动上报（电量变化、有人在 App 外手动改了设置等）。会触发上报订阅。"""
        d = self._devices[device_id]
        unknown = [r for r in props if r not in d.properties]
        if unknown:
            raise BadRequest(f"unknown refs: {unknown}")
        return self._apply(d, props)

    def reset_demo(self, user_id: str) -> None:
        """恢复演示家庭的初始状态（离线配置队列一起清空）。上报历史保留，游标继续递增。"""
        self._devices.clear()
        seed_demo(self, user_id)

    async def cancel_pending(self, user_id: str, device_id: str, request_id: str) -> str:
        """撤销离线配置队列里的指令。返回 cancelled / applied / not_found；网络问题抛 CloudError。"""
        if self.fail_cancel:
            raise CloudError("cancel failed")
        d = await self.get_device(user_id, device_id)
        for item in d.pending:
            if item["request_id"] == request_id:
                d.pending.remove(item)
                return "cancelled"
        return "applied" if request_id in self._applied else "not_found"

    def _apply(self, d: Device, props: dict[str, Any]) -> list[PropertyReport]:
        now = self._clock()
        out = []
        for ref, value in props.items():
            d.properties[ref] = value
            d.reported_at[ref] = now
            r = PropertyReport(next(self._seq), d.device_id, ref, value, now)
            self._reports.append(r)
            out.append(r)
        self._publish(out)
        return out

    # ---------------- 事件 ----------------
    def latest_seq(self) -> int:
        return self._reports[-1].seq if self._reports else 0

    def reports_since(self, seq: int = 0, device_id: str | None = None) -> list[PropertyReport]:
        return [r for r in self._reports if r.seq > seq and (device_id is None or r.device_id == device_id)]


def seed_demo(cloud: MockDeviceCloud, user_id: str) -> MockDeviceCloud:
    """联调用的演示家庭：两台摄像机、两把锁、一台别人分享的摄像机。"""
    cloud.add_device(
        Device(
            "cam_living",
            "客厅摄像头",
            "客厅",
            "TP7s",
            "ipc",
            user_id,
            OnlineState.ONLINE,
            {
                "privacy_mode": False,
                "motion_detect.enable": True,
                "motion_detect.sensitivity": 3,
                "human_detect.enable": True,
                "night_vision": "smart",
            },
        )
    )
    cloud.add_device(
        Device(
            "cam_door",
            "门口摄像头",
            "门口",
            "Cruiser 2",
            "ipc",
            user_id,
            OnlineState.ONLINE,
            {
                "privacy_mode": False,
                "motion_detect.enable": True,
                "motion_detect.sensitivity": 3,
                "human_detect.enable": True,
                "night_vision": "smart",
            },
        )
    )
    cloud.add_device(
        Device(
            "lock_front",
            "入户门锁",
            "门口",
            "LIGHT1-vip",
            "smart_lock",
            user_id,
            OnlineState.SLEEP_KEEPALIVE,
            {
                "106200": [[0, 0, 62], [0, 1, 85]],
                "106300": 0,
                "106400": 0,
                "1001": True,
                "1002": 15,
                "1003": "mid",
                "108100": 2,
                "107300": False,
            },
        )
    )
    cloud.add_device(
        Device(
            "lock_study",
            "书房门锁",
            "书房",
            "国内K1-W",
            "smart_lock",
            user_id,
            OnlineState.SLEEP_NO_KEEPALIVE,
            {"106200": [[0, 1, 40]], "108100": 1},
        )
    )
    cloud.add_device(
        Device(
            "cam_parents",
            "爸妈家摄像头",
            "爸妈家",
            "TP7s",
            "ipc",
            "u_parent",
            OnlineState.ONLINE,
            {
                "privacy_mode": True,
                "motion_detect.enable": True,
                "motion_detect.sensitivity": 3,
                "human_detect.enable": True,
                "night_vision": "ir",
            },
            shared_with={user_id: {"video_view"}},
        )
    )
    return cloud
