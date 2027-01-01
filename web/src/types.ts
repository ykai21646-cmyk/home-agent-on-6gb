// 和后端 app/schemas.py 对应的前端类型。契约以后端为准，这里只描述前端用到的字段。

export type AppId = "lechange" | "imou_life";

export interface Change {
  property: string;
  label: string;
  from_value: unknown;
  to_value: unknown;
}

export interface ConfirmActionCard {
  type: "confirm_action";
  card_id: string;
  title: string;
  device_id: string;
  device_name: string;
  changes: Change[];
  risk: "write" | "high";
  expires_at: string;
  fallback_text: string;
}

export interface DeeplinkCard {
  type: "deeplink";
  card_id: string;
  title: string;
  url: string;
  fallback_text: string;
}

export interface DevicePickerCard {
  type: "device_picker";
  card_id: string;
  title: string;
  options: { device_id: string; name: string; room: string }[];
  fallback_text: string;
}

export interface SourcesCard {
  type: "sources";
  card_id: string;
  title: string;
  items: { ref: number; doc_id: string; title: string; section: string }[];
  fallback_text: string;
}

export type Card = ConfirmActionCard | DeeplinkCard | DevicePickerCard | SourcesCard;

export type Frame =
  | { event: "status"; message_id: string; session_id: string; stage: "thinking" | "retrieving" | "calling_tool" }
  | { event: "delta"; message_id: string; text: string }
  | { event: "card"; message_id: string; card: Card }
  | { event: "error"; message_id: string; code: string; message: string }
  | {
      event: "done";
      message_id: string;
      finish_reason: "stop" | "length" | "error";
      usage?: { prompt_tokens: number; completion_tokens: number };
    };

export type ActionStatus = "verified" | "pending_wake" | "processing" | "cancelled" | "expired" | "failed";

export interface ActionResponse {
  card_id: string;
  operation_id?: string;
  status: ActionStatus;
  message: string;
}

export interface NotificationItem {
  notification_id: string;
  seq: number;
  app_id: AppId;
  kind: "operation_verified" | "operation_expired" | "operation_unconfirmed";
  operation_id: string;
  card_id: string;
  device_id: string;
  title: string;
  body: string;
  created_at: string;
}

// ---------- 前端自己的状态 ----------

export interface CardState {
  card: Card;
  // 确认卡片的进度：idle → sending → 收到 ActionResponse
  action?: { phase: "sending" | "done"; response?: ActionResponse; chosen?: "confirm" | "cancel" };
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  at: number;
  // 以下只对 assistant 有意义
  stage?: "thinking" | "retrieving" | "calling_tool" | "done";
  toolCalls?: number;
  cards?: CardState[];
  error?: string;
  local?: boolean; // 前端本地生成的说明（不是模型回答）
}

// ---------- 设备模拟器（/dev/devices） ----------

export interface DevDevice {
  device_id: string;
  name: string;
  room: string;
  model: string;
  category: "ipc" | "smart_lock";
  owner: string;
  shared_with: Record<string, string[]>;
  online_state: "online" | "sleep_keepalive" | "sleep_no_keepalive" | "offline";
  pending: Record<string, unknown>[];
  properties: Record<string, { label: string; value: unknown; reported_at: number | null }>;
}
