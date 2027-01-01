// 和后端通信。所有请求都走相对路径，由 Vite 转发到后端（见 vite.config.ts）。
//
// 为什么不用 EventSource：EventSource 只能发 GET、不能带自定义请求头（X-User-Id），
// 而聊天接口是 POST。所以用 fetch 读响应流，自己按 SSE 格式切帧。

import type { ActionResponse, AppId, DevDevice, Frame, NotificationItem } from "./types";

/** 按 SSE 规范解析：帧之间空行分隔，每帧有 event: 和 data: 两行；以 ":" 开头的是心跳注释。 */
async function* readSSE(res: Response, signal?: AbortSignal): AsyncGenerator<{ event: string; data: string }> {
  if (!res.body) return;
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      if (signal?.aborted) return;
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      buffer = buffer.replace(/\r\n/g, "\n");
      let idx: number;
      while ((idx = buffer.indexOf("\n\n")) >= 0) {
        const block = buffer.slice(0, idx);
        buffer = buffer.slice(idx + 2);
        let event = "message";
        const data: string[] = [];
        for (const line of block.split("\n")) {
          if (line.startsWith(":")) continue; // 心跳
          if (line.startsWith("event:")) event = line.slice(6).trim();
          else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
        }
        if (data.length) yield { event, data: data.join("\n") };
      }
    }
  } finally {
    reader.releaseLock();
  }
}

export interface ChatParams {
  text: string;
  sessionId: string | null;
  appId: AppId;
  userId: string;
  locale: string;
  tz: string;
  signal?: AbortSignal;
}

export async function* chat(p: ChatParams): AsyncGenerator<Frame> {
  const res = await fetch("/v1/agent/chat", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-User-Id": p.userId },
    body: JSON.stringify({
      text: p.text,
      session_id: p.sessionId,
      client: { app_id: p.appId, platform: "web", app_version: "0.1.0-demo", locale: p.locale, tz: p.tz },
    }),
    signal: p.signal,
  });
  if (!res.ok) {
    throw new Error(`HTTP ${res.status}: ${(await res.text()).slice(0, 200)}`);
  }
  for await (const { event, data } of readSSE(res, p.signal)) {
    yield { event, ...JSON.parse(data) } as Frame;
  }
}

/** crypto.randomUUID 只在 https 或 localhost 下可用；手机通过局域网 http 访问时要退回普通随机数。 */
export function newKey(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto && window.isSecureContext) {
    return crypto.randomUUID().replace(/-/g, "");
  }
  return Array.from({ length: 32 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
}

export async function sendAction(
  userId: string,
  cardId: string,
  action: "confirm" | "cancel",
): Promise<ActionResponse> {
  const res = await fetch("/v1/agent/action", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-User-Id": userId },
    // 每次点击生成新的幂等 key；网络重试时应复用同一个 key（这里演示不做自动重试）
    body: JSON.stringify({ card_id: cardId, action, idempotency_key: newKey() }),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export async function listNotifications(userId: string, after = 0): Promise<{ items: NotificationItem[]; next_after: number }> {
  const res = await fetch(`/v1/agent/notifications?after=${after}&limit=100`, { headers: { "X-User-Id": userId } });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

/** 前台实时通知流。断线后由调用方重连，并用 after 游标补拉，不会漏也不会重复。 */
export async function* notificationStream(userId: string, after: number, signal: AbortSignal): AsyncGenerator<NotificationItem> {
  const res = await fetch(`/v1/agent/notifications/stream?after=${after}`, { headers: { "X-User-Id": userId }, signal });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  for await (const { event, data } of readSSE(res, signal)) {
    if (event === "notification") yield JSON.parse(data).notification as NotificationItem;
  }
}

// ---------- 设备模拟器（只在开发环境可用） ----------

async function devJson<T>(path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method: body === undefined ? "GET" : "POST",
    headers: body === undefined ? undefined : { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  return res.json();
}

export const dev = {
  devices: () => devJson<{ devices: DevDevice[] }>("/dev/devices"),
  wake: (id: string) => devJson<{ reports: number }>(`/dev/devices/${id}/wake`, {}),
  online: (id: string, state: DevDevice["online_state"]) => devJson<DevDevice>(`/dev/devices/${id}/online`, { state }),
  battery: (id: string, b: { camera?: number; lock?: number }) => devJson<DevDevice>(`/dev/devices/${id}/battery`, b),
  reset: () => devJson<{ status: string }>("/dev/reset", {}),
};
