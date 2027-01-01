import { useState } from "react";
import type { Strings } from "../i18n";
import type { CardState, ChatMessage, ConfirmActionCard, DeeplinkCard, SourcesCard } from "../types";
import * as I from "./Icons";

/** 把模型文字转成安全的 HTML：先转义，再处理 **加粗**、[1] 引用角标和换行。 */
function renderText(text: string): string {
  const esc = text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
  return esc
    .replace(/\*\*(.+?)\*\*/g, "<b>$1</b>")
    .replace(/\[(\d{1,2})\]/g, '<sup class="cite">$1</sup>')
    .replace(/\n/g, "<br/>");
}

function fmt(v: unknown, zh: boolean): string {
  if (v === true) return zh ? "开" : "On";
  if (v === false) return zh ? "关" : "Off";
  if (v === null || v === undefined) return "—";
  return String(v);
}

export function UserBubble({ m }: { m: ChatMessage }) {
  return (
    <div className="row row-user">
      <div className="bubble-user">{m.text}</div>
    </div>
  );
}

interface AssistantProps {
  m: ChatMessage;
  s: Strings;
  streaming: boolean;
  onAction: (msgId: string, card: ConfirmActionCard, action: "confirm" | "cancel") => void;
  onToast: (t: string) => void;
}

export function AssistantCard({ m, s, streaming, onAction, onToast }: AssistantProps) {
  const [vote, setVote] = useState<"up" | "down" | null>(null);
  const [showRefs, setShowRefs] = useState(false);
  const cards = m.cards ?? [];
  const sources = cards.find((c) => c.card.type === "sources")?.card as SourcesCard | undefined;
  const others = cards.filter((c) => c.card.type !== "sources");
  const waiting = streaming && !m.text;

  const speak = () => {
    if (!("speechSynthesis" in window)) return onToast(s.voiceUnsupported);
    window.speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(m.text.replace(/\[\d+\]/g, ""));
    u.lang = s.locale;
    window.speechSynthesis.speak(u);
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(m.text.replace(/\[\d+\]/g, ""));
    } catch {
      /* 局域网 http 下剪贴板可能不可用，忽略 */
    }
    onToast(s.copied);
  };

  return (
    <div className="row row-assistant">
      <div className="card-assistant">
        {sources && (
          <div className="gen-head">
            <div className="gen-title">
              <I.Links size={20} /> <span>{s.responseGenerated}</span>
            </div>
            <button className="gen-sub" onClick={() => setShowRefs((v) => !v)}>
              {s.refsFound(sources.items.length)} {streaming ? s.generating : ""}
              <I.Chevron size={14} className={showRefs ? "rot90" : ""} />
            </button>
            {showRefs && (
              <ol className="refs">
                {sources.items.map((it) => (
                  <li key={it.ref}>
                    <sup className="cite">{it.ref}</sup> {it.title} · {it.section}
                  </li>
                ))}
              </ol>
            )}
            <div className="divider" />
          </div>
        )}

        {waiting && (
          <div className="thinking">
            {m.stage === "calling_tool" ? s.callingTool : s.thinking}
            <span className="dots">
              <i />
              <i />
              <i />
            </span>
          </div>
        )}

        {m.text && (
          <div className={`answer ${streaming ? "typing" : ""}`} dangerouslySetInnerHTML={{ __html: renderText(m.text) }} />
        )}

        {others.map((c) => (
          <CardView key={c.card.card_id} c={c} s={s} onAction={(card, a) => onAction(m.id, card, a)} onToast={onToast} />
        ))}

        {m.error && <div className="err">{m.error}</div>}

        {!streaming && m.text && !m.local && (
          <div className="tools-row">
            <button aria-label="copy" onClick={copy}>
              <I.Copy size={20} />
            </button>
            <button aria-label="speak" onClick={speak}>
              <I.Speaker size={20} />
            </button>
            <button aria-label="like" className={vote === "up" ? "on" : ""} onClick={() => setVote(vote === "up" ? null : "up")}>
              <I.ThumbUp size={20} />
            </button>
            <button aria-label="dislike" className={vote === "down" ? "on" : ""} onClick={() => setVote(vote === "down" ? null : "down")}>
              <I.ThumbDown size={20} />
            </button>
          </div>
        )}
      </div>
    </div>
  );
}

function CardView({
  c,
  s,
  onAction,
  onToast,
}: {
  c: CardState;
  s: Strings;
  onAction: (card: ConfirmActionCard, action: "confirm" | "cancel") => void;
  onToast: (t: string) => void;
}) {
  const card = c.card;
  if (card.type === "confirm_action") return <ConfirmView c={c} card={card} s={s} onAction={onAction} />;
  if (card.type === "deeplink") return <DeeplinkView card={card} s={s} onToast={onToast} />;
  if (card.type === "device_picker") {
    return (
      <div className="biz-card">
        <div className="biz-title">{card.title}</div>
        {card.options.map((o) => (
          <div key={o.device_id} className="biz-line">
            {o.name}（{o.room}）
          </div>
        ))}
      </div>
    );
  }
  return <div className="biz-card">{(card as { fallback_text: string }).fallback_text}</div>;
}

function ConfirmView({
  c,
  card,
  s,
  onAction,
}: {
  c: CardState;
  card: ConfirmActionCard;
  s: Strings;
  onAction: (card: ConfirmActionCard, action: "confirm" | "cancel") => void;
}) {
  const st = c.action;
  const resp = st?.response;
  const zh = s.locale.startsWith("zh");
  return (
    <div className={`biz-card ${card.risk === "high" ? "risk-high" : ""}`}>
      <div className="biz-title">{card.title}</div>
      {card.changes.map((ch) => (
        <div key={ch.property} className="biz-line">
          {ch.label}
          {zh ? "：" : ": "}<span className="from">{fmt(ch.from_value, zh)}</span> → <b>{fmt(ch.to_value, zh)}</b>
        </div>
      ))}
      {!st && (
        <div className="biz-actions">
          <button className="pill-btn" onClick={() => onAction(card, "confirm")}>
            <span>{s.confirm}</span>
            <span className="pill-arrow">
              <I.Chevron size={16} />
            </span>
          </button>
          <button className="ghost-btn" onClick={() => onAction(card, "cancel")}>
            {s.cancel}
          </button>
        </div>
      )}
      {st?.phase === "sending" && <div className="biz-status">…</div>}
      {resp && (
        <div className={`biz-status st-${resp.status}`}>
          <b>{s.confirmedTitle[resp.status] ?? resp.status}</b>
          <span>{resp.message}</span>
        </div>
      )}
    </div>
  );
}

function DeeplinkView({ card, s, onToast }: { card: DeeplinkCard; s: Strings; onToast: (t: string) => void }) {
  return (
    <div className="biz-card">
      <div className="biz-title">{card.title}</div>
      <button className="pill-btn" onClick={() => onToast(s.deeplinkToast(card.url))}>
        <span>{s.goToPage}</span>
        <span className="pill-arrow">
          <I.Chevron size={16} />
        </span>
      </button>
    </div>
  );
}
