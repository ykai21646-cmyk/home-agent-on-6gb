// 助手形象：一个原创的小机器人头像（圆角面罩 + 两只发光的眼睛 + 两只耳朵）。
// 只是为了演示气氛，原创示意图，不是任何品牌的正式形象。
export function Mascot({ size = 64, dot = false, blink = true }: { size?: number; dot?: boolean; blink?: boolean }) {
  return (
    <span className="mascot" style={{ width: size, height: size }}>
      <svg viewBox="0 0 64 64" width={size} height={size} aria-hidden>
        <defs>
          <linearGradient id="m-shell" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#bdf3ff" />
            <stop offset="1" stopColor="#5fc8ee" />
          </linearGradient>
          <linearGradient id="m-visor" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#2a4fe0" />
            <stop offset="1" stopColor="#0b1f8f" />
          </linearGradient>
        </defs>
        <path d="M14 22 L12 8 L25 16 Z" fill="url(#m-shell)" />
        <path d="M50 22 L52 8 L39 16 Z" fill="url(#m-shell)" />
        <rect x="8" y="16" width="48" height="38" rx="19" fill="url(#m-shell)" />
        <rect x="13" y="24" width="38" height="24" rx="12" fill="url(#m-visor)" />
        <g className={blink ? "mascot-eyes" : undefined}>
          <rect x="22" y="31" width="6" height="9" rx="3" fill="#bff4ff" />
          <rect x="36" y="31" width="6" height="9" rx="3" fill="#bff4ff" />
        </g>
      </svg>
      {dot && <span className="mascot-dot" />}
    </span>
  );
}
