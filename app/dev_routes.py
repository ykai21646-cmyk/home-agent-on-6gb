"""开发联调接口：给前端的“设备模拟器”面板用。只在非 prod 环境注册（main.py 里判断）。

真实环境里这些事由设备和平台完成：设备休眠/联网、电量变化、离线配置执行。
没有真设备时，我们用这些接口在模拟设备云上“扮演设备”，观察小乐和通知链路的反应。

设计约束：
- 只面向演示家庭（u_dev 和 u_parent 的设备），不提供任意改数据的后门；
- 改设备一律走模拟设备云的公开方法，这样上报订阅、通知、核验和真实流程完全一样。
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .devices.catalog import properties_for
from .devices.mock_cloud import MockDeviceCloud, OnlineState

DEMO_USERS = ("u_dev", "u_parent")


class OnlineBody(BaseModel):
    state: Literal["online", "sleep_keepalive", "sleep_no_keepalive", "offline"]


class BatteryBody(BaseModel):
    camera: int | None = Field(default=None, ge=0, le=100)
    lock: int | None = Field(default=None, ge=0, le=100)


def _describe(cloud: MockDeviceCloud, device_id: str) -> dict[str, Any]:
    d = cloud._devices[device_id]
    props: dict[str, Any] = {}
    for p in properties_for(d.category):
        if p.ref not in d.properties:
            continue
        raw = d.properties[p.ref]
        if p.name == "battery":
            names = {0: "camera", 1: "lock"}
            value: Any = {names[kind]: percent for _, kind, percent in raw}
        else:
            value = p.from_device_value(raw)
        props[p.name] = {"label": p.label, "value": value, "reported_at": d.reported_at.get(p.ref)}
    return {
        "device_id": d.device_id,
        "name": d.name,
        "room": d.room,
        "model": d.model,
        "category": d.category,
        "owner": d.owner_user_id,
        "shared_with": {u: sorted(perms) for u, perms in d.shared_with.items()},
        "online_state": str(d.online_state),
        "pending": [item["props"] for item in d.pending],
        "properties": props,
    }


def _check(cloud: MockDeviceCloud, device_id: str) -> None:
    d = cloud._devices.get(device_id)
    if d is None or d.owner_user_id not in DEMO_USERS:
        raise HTTPException(status_code=404, detail="Device not found")


def register_dev_routes(app: FastAPI, cloud: MockDeviceCloud) -> None:
    @app.get("/dev/devices")
    async def dev_devices() -> dict:
        ids = [i for i, d in cloud._devices.items() if d.owner_user_id in DEMO_USERS]
        return {"devices": [_describe(cloud, i) for i in ids], "latest_seq": cloud.latest_seq()}

    @app.post("/dev/devices/{device_id}/online")
    async def dev_online(device_id: str, body: OnlineBody) -> dict:
        _check(cloud, device_id)
        cloud.set_online_state(device_id, OnlineState(body.state))
        return _describe(cloud, device_id)

    @app.post("/dev/devices/{device_id}/battery")
    async def dev_battery(device_id: str, body: BatteryBody) -> dict:
        _check(cloud, device_id)
        d = cloud._devices[device_id]
        if "106200" not in d.properties:
            raise HTTPException(status_code=400, detail="Device has no battery")
        wanted = {0: body.camera, 1: body.lock}
        raw = [
            [state, kind, wanted[kind] if wanted.get(kind) is not None else pct]
            for state, kind, pct in d.properties["106200"]
        ]
        cloud.simulate_report(device_id, {"106200": raw})
        return _describe(cloud, device_id)

    @app.post("/dev/reset")
    async def dev_reset() -> dict:
        cloud.reset_demo("u_dev")
        return {"status": "ok"}
