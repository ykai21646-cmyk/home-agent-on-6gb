"""前后端契约：请求体和 SSE 帧。改动前先和前端对齐。"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field


class Mention(BaseModel):
    type: Literal["device"]
    id: str


class ClientInfo(BaseModel):
    app_id: Literal["lechange", "imou_life"] = "lechange"
    platform: Literal["ios", "android", "web"] = "ios"
    app_version: str = "0.0.0"
    locale: str | None = None
    tz: str | None = None


class ChatRequest(BaseModel):
    session_id: str | None = None
    text: str = Field(min_length=1, max_length=2000)
    mentions: list[Mention] = Field(default_factory=list)
    client: ClientInfo = Field(default_factory=ClientInfo)


# ---------- SSE 帧 ----------
# 每一帧都带 message_id；同一条回复的所有帧 message_id 相同。
# 顺序保证：status 一定是第一帧，done 一定是最后一帧，error 只会出现在 done 之前。


class StatusFrame(BaseModel):
    event: Literal["status"] = "status"
    message_id: str
    session_id: str
    stage: Literal["thinking", "retrieving", "calling_tool"] = "thinking"


class DeltaFrame(BaseModel):
    event: Literal["delta"] = "delta"
    message_id: str
    text: str


class ErrorFrame(BaseModel):
    event: Literal["error"] = "error"
    message_id: str
    code: str  # rate_limited / timeout / upstream / auth / bad_request / internal
    message: str  # 给用户看的文案，已按品牌和语言处理


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0


class DoneFrame(BaseModel):
    event: Literal["done"] = "done"
    message_id: str
    finish_reason: Literal["stop", "length", "error"]
    usage: Usage | None = None


# ---------- 卡片与确认 ----------
# 卡片由服务端生成、客户端按 type 渲染（Server-Driven UI）。
# 客户端不认识的 type 一律显示 fallback_text，所以每张卡都必须有 fallback_text。


class Change(BaseModel):
    property: str  # 语义名，如 privacy_mode
    label: str  # 给用户看的名字，如 隐私模式
    from_value: Any = None
    to_value: Any


class ConfirmActionCard(BaseModel):
    type: Literal["confirm_action"] = "confirm_action"
    card_id: str
    title: str
    device_id: str
    device_name: str
    changes: list[Change]
    risk: Literal["write", "high"]
    expires_at: datetime
    fallback_text: str


class DeeplinkCard(BaseModel):
    type: Literal["deeplink"] = "deeplink"
    card_id: str
    title: str
    url: str
    fallback_text: str


class DeviceOption(BaseModel):
    device_id: str
    name: str
    room: str


class DevicePickerCard(BaseModel):
    type: Literal["device_picker"] = "device_picker"
    card_id: str
    title: str
    options: list[DeviceOption]
    fallback_text: str


class SourceItem(BaseModel):
    ref: int  # 回答里的 [1] [2] 对应这里
    doc_id: str
    title: str
    section: str


class SourcesCard(BaseModel):
    """知识库问答的引用来源。客户端点开能看到原文，用户可以自己核对小乐说得对不对。"""

    type: Literal["sources"] = "sources"
    card_id: str
    title: str
    items: list[SourceItem]
    fallback_text: str


Card = Annotated[
    ConfirmActionCard | DeeplinkCard | DevicePickerCard | SourcesCard, Field(discriminator="type")
]


class CardFrame(BaseModel):
    event: Literal["card"] = "card"
    message_id: str
    card: Card


Frame = StatusFrame | DeltaFrame | CardFrame | ErrorFrame | DoneFrame


# ---------- 卡片按钮回调：POST /v1/agent/action ----------


class ActionRequest(BaseModel):
    card_id: str
    action: Literal["confirm", "cancel"]
    idempotency_key: str = Field(min_length=8, max_length=128)


class ActionResponse(BaseModel):
    card_id: str
    operation_id: str | None = None
    # verified：设备已上报新值；pending_wake：已下发，设备下次联网生效；
    # cancelled / expired：未执行；failed：下发失败
    # processing：另一个请求/另一台实例正在下发，稍后用 operation_id 查询
    status: Literal["verified", "pending_wake", "processing", "cancelled", "expired", "failed"]
    message: str


# ---------- 主动通知 ----------
# pending_wake 的操作在设备联网后才生效，用户早就离开了对话页。
# 生效（或最终未生效）时服务端生成一条通知：
# - App 在前台：通过 GET /v1/agent/notifications/stream（SSE）实时收到 notification 帧；
# - App 在后台：由推送通道（APNs / FCM / 厂商通道）推到系统通知栏；
# - 两者都错过：App 下次打开时用 GET /v1/agent/notifications?after=<seq> 补拉。
# 三条路径用同一个 seq 游标，客户端按 notification_id 去重。


class NotificationItem(BaseModel):
    notification_id: str
    seq: int  # 单调递增的游标，补拉时传 after=<最后一个 seq>
    app_id: Literal["lechange", "imou_life"]  # 决定走哪个 App 的推送通道、用哪个品牌文案
    # operation_expired 表示“平台已撤销，不会生效”；
    # operation_unconfirmed 表示“平台查不到这条指令，无法确认是否生效”
    kind: Literal["operation_verified", "operation_expired", "operation_unconfirmed"]
    operation_id: str
    card_id: str
    device_id: str
    title: str
    body: str
    created_at: datetime


class NotificationFrame(BaseModel):
    event: Literal["notification"] = "notification"
    notification: NotificationItem


class NotificationList(BaseModel):
    items: list[NotificationItem]
    next_after: int  # 下次补拉传这个值；没有新通知时等于请求里的 after
