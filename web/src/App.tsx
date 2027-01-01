import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { chat, dev, listNotifications, notificationStream, sendAction } from "./api";
import { DevPanel, type DemoSettings } from "./components/DevPanel";
import * as I from "./components/Icons";
import { Mascot } from "./components/Mascot";
import { AssistantCard, UserBubble } from "./components/Messages";
import { STRINGS } from "./i18n";
import type { ChatMessage, ConfirmActionCard, DevDevice, NotificationItem } from "./types";

const uid = () => Math.random().toString(36).slice(2, 10);
const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone;

function loadSettings(): DemoSettings {
  try {
    const raw = localStorage.getItem("xiaole.settings");
    if (raw) return JSON.parse(raw);
  } catch {
    /* 隐私模式下 localStorage 可能不可用 */
  }
  return { appId: "lechange", userId: "u_dev", name: "Alex" };
}

function clock(t: number) {
  const d = new Date(t);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

export default function App() {
  const [settings, setSettings] = useState<DemoSettings>(loadSettings);
  const s = STRINGS[settings.appId];
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [input, setInput] = useState("");
  const [streamingId, setStreamingId] = useState<string | null>(null);
  const [muted, setMuted] = useState(false);
  const [toast, setToast] = useState<string | null>(null);
  const [banner, setBanner] = useState<NotificationItem | null>(null);
  const [inbox, setInbox] = useState<NotificationItem[]>([]);
  const [sheet, setSheet] = useState<null | "inbox" | "devices" | "dev">(null);
  const [sheetDevices, setSheetDevices] = useState<DevDevice[]>([]);
  const [refreshKey, setRefreshKey] = useState(0);
  const abortRef = useRef<AbortController | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const toastTimer = useRef<number>(0);
  const bannerTimer = useRef<number>(0);

  useEffect(() => {
    try {
      localStorage.setItem("xiaole.settings", JSON.stringify(settings));
    } catch {
      /* 忽略 */
    }
    document.documentElement.lang = s.locale;
    document.title = `${s.assistant} · Demo`;
  }, [settings, s]);

  const showToast = useCallback((t: string) => {
    setToast(t);
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(null), 2200);
  }, []);

  // 换品牌或换用户 = 换了一个登录态：清空对话
  const resetChat = useCallback(() => {
    abortRef.current?.abort();
    setMessages([]);
    setSessionId(null);
    setStreamingId(null);
  }, []);
  const prevKey = useRef(`${settings.appId}/${settings.userId}`);
  useEffect(() => {
    const key = `${settings.appId}/${settings.userId}`;
    if (key !== prevKey.current) {
      prevKey.current = key;
      resetChat();
    }
  }, [settings.appId, settings.userId, resetChat]);

  // 自动滚到底
  useEffect(() => {
    listRef.current?.scrollTo({ top: listRef.current.scrollHeight, behavior: "smooth" });
  }, [messages]);

  // ---------- 主动通知：先拿游标，再连实时流；断了 3 秒后重连并用游标补拉 ----------
  useEffect(() => {
    const ctrl = new AbortController();
    let cursor = 0;
    let stopped = false;
    const onItem = (n: NotificationItem) => {
      cursor = Math.max(cursor, n.seq);
      setInbox((xs) => (xs.some((x) => x.notification_id === n.notification_id) ? xs : [n, ...xs]));
      setBanner(n);
      window.clearTimeout(bannerTimer.current);
      bannerTimer.current = window.setTimeout(() => setBanner(null), 5000);
      // 把对话里对应的确认卡片也更新成最终状态
      const status = n.kind === "operation_verified" ? "verified" : "expired";
      setMessages((ms) =>
        ms.map((m) => ({
          ...m,
          cards: m.cards?.map((c) =>
            c.card.card_id === n.card_id && c.action?.response
              ? { ...c, action: { ...c.action, response: { ...c.action.response, status, message: n.body } } }
              : c,
          ),
        })),
      );
      setRefreshKey((k) => k + 1);
    };
    (async () => {
      try {
        const page = await listNotifications(settings.userId, 0);
        cursor = page.next_after;
        setInbox(page.items.slice().reverse());
      } catch {
        /* 后端没起来时静默，下面重连 */
      }
      while (!stopped) {
        try {
          for await (const n of notificationStream(settings.userId, cursor, ctrl.signal)) onItem(n);
        } catch {
          if (ctrl.signal.aborted) return;
        }
        await new Promise((r) => setTimeout(r, 3000));
      }
    })();
    return () => {
      stopped = true;
      ctrl.abort();
    };
  }, [settings.userId]);

  // ---------- 发消息 ----------
  const ask = useCallback(
    async (text: string) => {
      const q = text.trim();
      if (!q || streamingId) return;
      setInput("");
      const userMsg: ChatMessage = { id: uid(), role: "user", text: q, at: Date.now() };
      const aid = uid();
      const bot: ChatMessage = { id: aid, role: "assistant", text: "", at: Date.now(), stage: "thinking", cards: [] };
      setMessages((ms) => [...ms, userMsg, bot]);
      setStreamingId(aid);
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      const patch = (f: (m: ChatMessage) => ChatMessage) => setMessages((ms) => ms.map((m) => (m.id === aid ? f(m) : m)));
      try {
        for await (const f of chat({
          text: q,
          sessionId,
          appId: settings.appId,
          userId: settings.userId,
          locale: s.locale,
          tz: TZ,
          signal: ctrl.signal,
        })) {
          if (f.event === "status") {
            if (f.stage === "thinking") setSessionId(f.session_id);
            patch((m) => ({ ...m, stage: f.stage, toolCalls: (m.toolCalls ?? 0) + (f.stage === "calling_tool" ? 1 : 0) }));
          } else if (f.event === "delta") {
            patch((m) => ({ ...m, text: m.text + f.text }));
          } else if (f.event === "card") {
            patch((m) => ({ ...m, cards: [...(m.cards ?? []), { card: f.card }] }));
          } else if (f.event === "error") {
            patch((m) => ({ ...m, error: f.message }));
          } else if (f.event === "done") {
            patch((m) => ({ ...m, stage: "done" }));
          }
        }
      } catch (e) {
        if (ctrl.signal.aborted) patch((m) => ({ ...m, error: s.stoppedHint }));
        else patch((m) => ({ ...m, error: `${s.errorPrefix}：${(e as Error).message}` }));
      } finally {
        patch((m) => ({ ...m, stage: "done" }));
        setStreamingId(null);
        setRefreshKey((k) => k + 1);
      }
    },
    [streamingId, sessionId, settings, s],
  );

  const onAction = useCallback(
    async (msgId: string, card: ConfirmActionCard, action: "confirm" | "cancel") => {
      const set = (fn: (c: NonNullable<ChatMessage["cards"]>[number]) => NonNullable<ChatMessage["cards"]>[number]) =>
        setMessages((ms) =>
          ms.map((m) =>
            m.id !== msgId ? m : { ...m, cards: m.cards?.map((c) => (c.card.card_id === card.card_id ? fn(c) : c)) },
          ),
        );
      set((c) => ({ ...c, action: { phase: "sending", chosen: action } }));
      try {
        const response = await sendAction(settings.userId, card.card_id, action);
        set((c) => ({ ...c, action: { phase: "done", chosen: action, response } }));
      } catch (e) {
        set((c) => ({ ...c, action: undefined }));
        showToast(`${s.errorPrefix}：${(e as Error).message}`);
      }
      setRefreshKey((k) => k + 1);
    },
    [settings.userId, s, showToast],
  );

  const onChip = async (i: number) => {
    const chip = s.chips[i];
    if (chip.ask) return ask(chip.ask);
    if (chip.action === "devices") {
      try {
        const all = (await dev.devices()).devices;
        setSheetDevices(all.filter((d) => d.owner === settings.userId || settings.userId in d.shared_with));
      } catch {
        setSheetDevices([]);
      }
      return setSheet("devices");
    }
    if (chip.action === "daily_report") {
      const card = s.dailyReportCard;
      setMessages((ms) => [
        ...ms,
        { id: uid(), role: "assistant", text: `**${card.title}**\n${card.body}`, at: Date.now(), local: true, cards: [] },
      ]);
      return;
    }
    showToast(s.comingSoon);
  };

  const welcome = messages.length === 0;
  const firstAt = messages[0]?.at;
  const devPanel = (
    <DevPanel
      settings={settings}
      onSettings={setSettings}
      onAsk={(q) => {
        setSheet(null);
        ask(q);
      }}
      onToast={showToast}
      refreshKey={refreshKey}
    />
  );

  const phone = (
    <div className="phone">
      <div className="statusbar">
        <span>{clock(Date.now())}</span>
        <span className="sb-right">5G ▮▮▮</span>
      </div>

      <header className="topbar">
        <button className="icon-btn" aria-label="back" onClick={() => showToast(s.comingSoon)}>
          <I.Back size={26} />
        </button>
        <div className="topbar-center">{welcome ? <b className="title">{s.assistant}</b> : <Mascot size={52} />}</div>
        <div className="topbar-right">
          <button className="icon-btn" aria-label="mute" onClick={() => setMuted((v) => !v)}>
            {muted ? <I.Mute size={24} /> : <I.Speaker size={24} />}
          </button>
          {welcome ? (
            <button className="icon-btn badge-wrap" aria-label="inbox" onClick={() => setSheet("inbox")}>
              <I.History size={24} />
              {inbox.length > 0 && <span className="badge-dot" />}
            </button>
          ) : (
            <button
              className="icon-btn"
              aria-label="new chat"
              onClick={() => {
                resetChat();
                showToast(s.newChat);
              }}
            >
              <I.NewChat size={24} />
            </button>
          )}
        </div>
      </header>

      {banner && (
        <div className="banner" onClick={() => setSheet("inbox")}>
          <I.Bell size={18} />
          <div>
            <b>{banner.title}</b>
            <span>{banner.body}</span>
          </div>
        </div>
      )}

      <main className="scroll" ref={listRef}>
        {welcome ? (
          <div className="welcome">
            <Mascot size={92} dot />
            <h1 className="hi">{s.hi(settings.name)}</h1>
            <p className="intro">{s.intro}</p>
            <div className="watch-card" onClick={() => showToast(s.comingSoon)}>
              <b>{s.watchTitle}</b>
              <span>{s.watchDesc}</span>
            </div>
            <div className="suggests">
              {s.suggestions.map((q) => (
                <button key={q} className="suggest" onClick={() => ask(q)}>
                  {q}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="msgs">
            {firstAt && <div className="time-chip">{clock(firstAt)}</div>}
            {messages.map((m) =>
              m.role === "user" ? (
                <UserBubble key={m.id} m={m} />
              ) : (
                <AssistantCard key={m.id} m={m} s={s} streaming={streamingId === m.id} onAction={onAction} onToast={showToast} />
              ),
            )}
          </div>
        )}
      </main>

      <footer className="composer">
        <div className="chips">
          {s.chips.map((c, i) => (
            <button key={c.label} className="chip" onClick={() => onChip(i)}>
              {c.label}
              {c.badge && <span className="chip-badge">{c.badge}</span>}
            </button>
          ))}
        </div>
        <form
          className="input-wrap"
          onSubmit={(e) => {
            e.preventDefault();
            ask(input);
          }}
        >
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={welcome ? s.placeholderWelcome : s.placeholder}
            enterKeyHint="send"
          />
          {streamingId ? (
            <button type="button" className="round-btn" aria-label="stop" onClick={() => abortRef.current?.abort()}>
              <I.Stop size={22} />
            </button>
          ) : input.trim() ? (
            <button type="submit" className="round-btn send" aria-label="send">
              <I.Send size={22} />
            </button>
          ) : (
            <button type="button" className="round-btn" aria-label="voice" onClick={() => showToast(s.voiceUnsupported)}>
              <I.Voice size={26} />
            </button>
          )}
        </form>
        <div className="disclaimer">{s.disclaimer}</div>
      </footer>

      {toast && <div className="toast">{toast}</div>}

      {sheet && sheet !== "dev" && (
        <div className="sheet-mask" onClick={() => setSheet(null)}>
          <div className="sheet" onClick={(e) => e.stopPropagation()}>
            <div className="sheet-head">
              <b>{sheet === "inbox" ? s.inbox : s.devicesSheet}</b>
              <button className="icon-btn" onClick={() => setSheet(null)}>
                <I.Close size={20} />
              </button>
            </div>
            {sheet === "inbox" &&
              (inbox.length === 0 ? (
                <p className="muted pad">{s.inboxEmpty}</p>
              ) : (
                inbox.map((n) => (
                  <div key={n.notification_id} className="inbox-item">
                    <b>{n.title}</b>
                    <span>{n.body}</span>
                    <i>{new Date(n.created_at).toLocaleString()}</i>
                  </div>
                ))
              ))}
            {sheet === "devices" &&
              sheetDevices.map((d) => (
                <button
                  key={d.device_id}
                  className="inbox-item as-btn"
                  onClick={() => {
                    setInput(`@${d.name} `);
                    setSheet(null);
                  }}
                >
                  <b>{d.name}</b>
                  <span>
                    {d.room} · {d.model}
                  </span>
                </button>
              ))}
          </div>
        </div>
      )}
    </div>
  );

  // 桌面：手机框 + 右侧模拟器；手机：全屏 + 右下角扳手打开模拟器
  const narrow = useMemo(() => window.matchMedia("(max-width: 820px)").matches, []);
  return (
    <div className="stage">
      <div className="phone-frame">{phone}</div>
      {narrow ? (
        <>
          {!sheet && (
            <button className="dev-fab" aria-label="simulator" onClick={() => setSheet("dev")}>
              <I.Wrench size={22} />
            </button>
          )}
          {sheet === "dev" && (
            <div className="dev-drawer">
              <div className="sheet-head">
                <b>设备模拟器</b>
                <button className="icon-btn" onClick={() => setSheet(null)}>
                  <I.Close size={20} />
                </button>
              </div>
              {devPanel}
            </div>
          )}
        </>
      ) : (
        <aside className="dev-side">{devPanel}</aside>
      )}
    </div>
  );
}
