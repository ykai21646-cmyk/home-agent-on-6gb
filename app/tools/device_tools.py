"""设备相关工具。工具描述是写给模型看的“使用说明”，措辞直接影响模型调不调、怎么调。"""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Literal
from urllib.parse import urlencode

from pydantic import BaseModel, Field

from ..devices.catalog import PropertyDef, all_property_names, get_property, properties_for
from ..devices.mock_cloud import DeviceNotFound, MockDeviceCloud, OnlineState
from ..operations import OperationNotFound, OperationStore
from ..schemas import Change, ConfirmActionCard, DeeplinkCard
from ..timefmt import format_time, resolve_tz
from .capability import check_capability
from .registry import ToolContext, ToolRegistry, ToolResult


@dataclass
class ToolDeps:
    cloud: MockDeviceCloud
    operations: OperationStore
    clock: Callable[[], float] = field(default=time.time)
    kb: Any = None
    device_context: bool = False  # 是否把设备清单直接放进上下文，见 app/device_context.py
    kb_prefetch: bool = False  # 是否每轮先检索帮助中心，见 app/kb_context.py
    router: Any = None  # 意图判断用的网关，见 app/intent.py；None = 不判断
    direct_reply: bool = False  # 有确定说法时由代码直接回复，见 app/direct.py
    checker: Any = None  # 判断资料里有没有答案，见 app/answerable.py；None = 不判断


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, UTC).isoformat(timespec="seconds")


def _zh(ctx: ToolContext) -> bool:
    return ctx.locale.lower().startswith("zh")


ONLINE_HINT = {
    OnlineState.ONLINE: "在线，数据实时",
    OnlineState.SLEEP_KEEPALIVE: "休眠中（可远程唤醒），数据为最近一次上报",
    OnlineState.SLEEP_NO_KEEPALIVE: "休眠且无法远程唤醒，数据为最近一次上报；写操作要等设备下次联网才生效",
    OnlineState.OFFLINE: "离线，数据为最近一次上报；写操作要等设备重新上线才生效",
}

PAGES = Literal[
    "remote_unlock",
    "temp_password",
    "factory_reset",
    "device_settings",
    "cloud_storage",
    "notification_settings",
    "network_config",
]
PAGE_TITLES = {
    "remote_unlock": ("远程开门", "Remote unlock"),
    "temp_password": ("临时密码", "Temporary password"),
    "factory_reset": ("恢复出厂设置", "Factory reset"),
    "device_settings": ("设备设置", "Device settings"),
    "cloud_storage": ("云存储", "Cloud storage"),
    "notification_settings": ("通知设置", "Notification settings"),
    "network_config": ("网络配置", "Network settings"),
}


def spoken(value: Any, zh: bool) -> Any:
    """给用户看的取值：开关类说“开 / 关”，不把 True / False 直接露出来。"""
    if isinstance(value, bool):
        return ("开" if value else "关") if zh else ("on" if value else "off")
    return value


def coerce_value(p: PropertyDef, value: Any) -> Any:
    """小模型常把 true 写成 "true"、把 3 写成 "3"。含义没有歧义，在代码里转，不为此多跑一轮模型。

    只认这一种写法差异：不猜“开/关”“大一点”，也不改范围。转不了就原样返回，由后面的校验报错。
    """
    if not isinstance(value, str):
        return value
    text = value.strip()
    if p.kind == "bool":
        return {"true": True, "false": False}.get(text.lower(), value)
    wants_int = p.kind == "int" or (p.kind == "enum" and all(isinstance(k, int) for k in p.choices))
    if wants_int and re.fullmatch(r"-?[0-9]{1,6}", text):
        return int(text)
    return value


class NoArgs(BaseModel):
    pass


class StatusArgs(BaseModel):
    device_id: str = Field(description="用户设备清单里的 device_id，照抄")
    properties: list[str] | None = Field(
        default=None,
        description=f"要查询的属性名；不传则返回全部。可选：{', '.join(all_property_names())}",
    )


class SetArgs(BaseModel):
    device_id: str = Field(description="用户设备清单里的 device_id，照抄")
    property: str = Field(
        description="属性名及合法取值："
        + "; ".join(
            f"{p.name}: "
            + (str(list(p.choices)) if p.choices else f"integer {p.range}" if p.range else "true/false")
            for category in ("ipc", "smart_lock")
            for p in properties_for(category)
            if p.writable
        )
    )
    user_said_value: str | None = Field(
        default=None, description="用户原话中的具体数值，按原样填写；非数值请求可不传，不能用目标值替代原话"
    )
    value: bool | int | str = Field(description="目标值。布尔属性用 true/false；档位属性必须用给定档位之一")


class OperationStatusArgs(BaseModel):
    operation_id: str = Field(description="历史工具结果中的 operation_id，也接受 card_id；不得猜测")


class PageArgs(BaseModel):
    page: PAGES
    device_id: str | None = None


def build_device_tools() -> ToolRegistry:
    reg = ToolRegistry()

    @reg.register(
        "list_devices",
        "列出当前用户的全部设备（含别人分享给他的）。用户提到设备、房间或“我的摄像头/门锁”时先调用它，"
        "不要猜 device_id。",
        NoArgs,
    )
    async def list_devices(args: NoArgs, ctx: ToolContext) -> ToolResult:
        devices = await ctx.deps.cloud.list_devices(ctx.user_id)
        return ToolResult(
            {
                "devices": [
                    {
                        "device_id": d.device_id,
                        "name": d.name,
                        "room": d.room,
                        "model": d.model,
                        "category": d.category,
                        "online_state": str(d.online_state),
                        "shared_to_me": d.owner_user_id != ctx.user_id,
                        "can_manage": d.owner_user_id == ctx.user_id
                        or "device_manage" in d.shared_with.get(ctx.user_id, set()),
                        "unsupported_properties": {
                            p.name: {
                                "label": p.label if _zh(ctx) else p.label_en,
                                "say": f"{d.name}不支持{p.label}，没有替代入口。"
                                if _zh(ctx)
                                else f"{d.name} does not support {p.label_en}; there is no alternative entry.",
                                "alternatives": [],
                            }
                            for p in properties_for(d.category)
                            if check_capability(d.model, p, ctx.deps.cloud.capabilities) is not None
                        },
                    }
                    for d in devices
                ]
            }
        )

    @reg.register(
        "get_device_status",
        "查询一台设备的状态和设置（电量、门状态、隐私模式、徘徊报警等）。返回值带上报时间；"
        "设备休眠时是最近一次上报值，回答时要说明时间。",
        StatusArgs,
    )
    async def get_device_status(args: StatusArgs, ctx: ToolContext) -> ToolResult:
        cloud = ctx.deps.cloud
        try:
            d = await cloud.get_device(ctx.user_id, args.device_id)
        except DeviceNotFound:
            return ToolResult.error("device_not_found", "设备不存在或无权访问")
        available = {p.name: p for p in properties_for(d.category)}
        names = list(available) if args.properties is None else args.properties
        if any(name not in available for name in names):
            return ToolResult.error("unknown_property", "未知属性", available=list(available))
        props = [
            available[n] for n in names if check_capability(d.model, available[n], cloud.capabilities) is None
        ]
        readings = await cloud.get_properties(ctx.user_id, d.device_id, [p.ref for p in props])
        values = {}
        for p in props:
            if p.ref not in readings:
                continue
            raw, ts = readings[p.ref]
            value = p.from_device_value(raw)
            if p.name == "battery":
                labels = ("摄像机电池", "门锁电池") if _zh(ctx) else ("Camera battery", "Lock battery")
                value = [
                    {"label": labels[kind], "percent": percent, "charging": state == 1}
                    for state, kind, percent in sorted(raw, key=lambda item: item[1])
                ]
            values[p.name] = {
                "label": p.label if _zh(ctx) else p.label_en,
                "value": value,
                "reported_at": _iso(ts),
                "reported_at_text": format_time(
                    ts, ctx.deps.clock(), "zh" if _zh(ctx) else "en", resolve_tz(ctx.tz, ctx.brand.region)
                ),
            }
        facts = {}
        if "battery" in values:
            battery = values["battery"]
            details = "; ".join(f"{item['label']}: {item['percent']}%" for item in battery["value"])
            reported = battery["reported_at_text"]
            facts["say"] = (
                f"{d.name}：{details}；最近上报时间：{reported}。"
                if _zh(ctx)
                else f"{d.name}: {details}; last reported {reported}."
            )
        return ToolResult(
            {
                **facts,
                "device_id": d.device_id,
                "name": d.name,
                "model": d.model,
                "online_state": str(d.online_state),
                "freshness": ONLINE_HINT[d.online_state]
                if _zh(ctx)
                else (
                    "Online; current report"
                    if d.online_state == OnlineState.ONLINE
                    else "Last reported values; changes apply when the device next connects"
                ),
                "values": values,
                "unsupported_properties": {
                    p.name: reason
                    for p in properties_for(d.category)
                    if (reason := check_capability(d.model, p, cloud.capabilities))
                },
            }
        )

    @reg.register(
        "set_device_property",
        "修改设备的一项设置。不会立即执行：会给用户展示确认卡片，用户点确认后才下发。"
        "调用后只需简短告诉用户“请确认”，不要说已经完成。一次只改一台设备的一项设置。",
        SetArgs,
        risk="write",
    )
    async def set_device_property(args: SetArgs, ctx: ToolContext) -> ToolResult:
        cloud = ctx.deps.cloud
        try:
            d = await cloud.get_device(ctx.user_id, args.device_id)
        except DeviceNotFound:
            return ToolResult.error("device_not_found", "设备不存在或无权访问")
        p = get_property(d.category, args.property)
        if p is None:
            return ToolResult.error(
                "unknown_property",
                "未知属性",
                available=[p.name for p in properties_for(d.category) if p.writable],
            )
        if not p.writable:
            return ToolResult.error("read_only", "该属性只读")
        args = args.model_copy(update={"value": coerce_value(p, args.value)})
        reason = check_capability(d.model, p, cloud.capabilities)
        if reason:
            say = (
                f"{d.name}（{d.model}）不支持{p.label}，没有替代入口。"
                if _zh(ctx)
                else f"{d.name} ({d.model}) does not support {p.label_en}; there is no alternative entry."
            )
            return ToolResult.error("not_supported", reason, alternatives=[], say=say)
        if d.owner_user_id != ctx.user_id and "device_manage" not in d.shared_with.get(ctx.user_id, set()):
            say = (
                "你没有修改这台设备的权限，请联系设备主人。"
                if _zh(ctx)
                else "You do not have permission to change this device; contact its owner."
            )
            return ToolResult.error("permission_denied", "没有修改这台设备的权限", say=say)
        if args.user_said_value is not None and not isinstance(args.value, bool):
            try:
                original = Decimal(args.user_said_value)
                proposed = Decimal(str(args.value))
            except InvalidOperation:
                pass
            else:
                if original.is_finite() and proposed.is_finite() and original != proposed:
                    say = (
                        f"你要求的是{args.user_said_value}，不能擅自改成{args.value}，请确认你想要的数值。"
                        if _zh(ctx)
                        else f"You requested {args.user_said_value}, not {args.value}. Please clarify the intended value."
                    )
                    return ToolResult.error(
                        "value_mismatch", "目标值与用户原话不一致", user_said=args.user_said_value, say=say
                    )
        try:
            value = p.to_device_value(args.value)
        except ValueError as error:
            extra = (
                {"allowed_range": list(p.range)}
                if p.range is not None
                else {"allowed_values": list(p.choices)}
            )
            allowed = f"{p.range[0]}–{p.range[1]}" if p.range is not None else ", ".join(map(str, p.choices))
            say = (
                f"{args.value}不是合法取值，请在{allowed}中选择。"
                if _zh(ctx)
                else f"{args.value} is invalid. Please choose from {allowed}."
            )
            return ToolResult.error("invalid_value", str(error), say=say, **extra)
        readings = await cloud.get_properties(ctx.user_id, d.device_id, [p.ref])
        old = readings.get(p.ref, (None, None))[0]
        label = p.label if _zh(ctx) else p.label_en
        standard = spoken(p.from_device_value(value), _zh(ctx))
        if old == value:
            say = (
                f"{d.name}的{label}现在就是 {standard}，不用修改。"
                if _zh(ctx)
                else f"{label} on {d.name} is already {standard}; no change needed."
            )
            return ToolResult({"status": "no_change", "message": "当前已是目标值", "say": say})
        summary = f"{d.name}的{label} → {standard}" if _zh(ctx) else f"{label} on {d.name} → {standard}"
        op = ctx.deps.operations.create(
            ctx.user_id,
            "zh" if _zh(ctx) else "en",
            d.device_id,
            {p.ref: value},
            app_id=ctx.brand.app_id,
            summary=summary,
        )
        label = p.label if _zh(ctx) else p.label_en
        note = (
            "请在卡片上确认，尚未执行。"
            if _zh(ctx)
            else "Please confirm the card. Nothing has been changed yet."
        )
        if d.online_state in (OnlineState.SLEEP_NO_KEEPALIVE, OnlineState.OFFLINE):
            note += " 设备下次联网时生效。" if _zh(ctx) else " Applies when the device next connects."
        if p.risk == "high":
            note += " 高风险设置，请仔细核对。" if _zh(ctx) else " High risk: check the setting carefully."
        title = f"修改{d.name}的{label}" if _zh(ctx) else f"Change {label} on {d.name}"
        if d.online_state in (OnlineState.SLEEP_NO_KEEPALIVE, OnlineState.OFFLINE):
            title += "（下次联网时生效）" if _zh(ctx) else " (applies when next connected)"
        card = ConfirmActionCard(
            card_id=op.card_id,
            title=title,
            device_id=d.device_id,
            device_name=d.name,
            changes=[
                Change(
                    property=p.name,
                    label=label,
                    from_value=p.from_device_value(old),
                    to_value=p.from_device_value(value),
                )
            ],
            risk=p.risk,
            expires_at=datetime.fromtimestamp(op.expires_at, UTC),
            fallback_text=f"{title}: {spoken(p.from_device_value(old), _zh(ctx))} → {standard}. {note}",
        )
        return ToolResult(
            {
                "status": "awaiting_confirmation",
                "card_id": op.card_id,
                "operation_id": op.operation_id,
                "note": note,
                "say": f"{note} 拟修改：{op.summary}。"
                if _zh(ctx)
                else f"{note} Proposed change: {op.summary}.",
            },
            card,
        )

    @reg.register(
        "open_native_page",
        "给用户一个跳转到 App 页面的入口。远程开门、生成临时密码、恢复出厂等高风险操作，"
        "你不能代替用户执行，只能用这个工具给入口。",
        PageArgs,
    )
    async def open_native_page(args: PageArgs, ctx: ToolContext) -> ToolResult:
        if args.device_id is not None:
            try:
                await ctx.deps.cloud.get_device(ctx.user_id, args.device_id)
            except DeviceNotFound:
                return ToolResult.error("device_not_found", "设备不存在或无权访问")
        title = PAGE_TITLES[args.page][0 if _zh(ctx) else 1]
        url = ctx.brand.deeplink_scheme + args.page
        if args.device_id is not None:
            url += "?" + urlencode({"device_id": args.device_id})
        card = DeeplinkCard(
            card_id=f"c_{uuid.uuid4().hex[:12]}", title=title, url=url, fallback_text=f"{title}: {url}"
        )
        return ToolResult({"status": "link_shown", "page": args.page, "url": url, "title": title}, card)

    @reg.register(
        "get_operation_status",
        "查询之前设置操作是否已生效。用历史中的operation_id或card_id查询；只读，不能确认或下发。",
        OperationStatusArgs,
    )
    async def get_operation_status(args: OperationStatusArgs, ctx: ToolContext) -> ToolResult:
        operations = ctx.deps.operations
        try:
            try:
                op = operations.get_by_id(args.operation_id, ctx.user_id)
            except OperationNotFound:
                op = operations.get_for_user(args.operation_id, ctx.user_id)
        except OperationNotFound:
            return ToolResult.error("operation_not_found", "操作不存在或无权访问")
        if op.status == "draft":
            status = "card_expired" if ctx.deps.clock() > op.expires_at else "awaiting_confirmation"
            message = (
                "等待用户确认卡片，尚未下发。" if _zh(ctx) else "Awaiting card confirmation; nothing sent."
            )
            if status == "card_expired":
                message = (
                    "确认卡片已过期，请重新提出请求。"
                    if _zh(ctx)
                    else "The confirmation card expired; please request again."
                )
        else:
            op = operations.refresh(op, ctx.deps.cloud)
            response = operations.response_for(op)
            status, message = response.status, response.message
        return ToolResult(
            {
                "operation_id": op.operation_id,
                "card_id": op.card_id,
                "device_id": op.device_id,
                "status": status,
                "summary": op.summary,
                "message": message,
            }
        )

    return reg
