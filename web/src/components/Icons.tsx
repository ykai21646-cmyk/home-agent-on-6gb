// 线条图标（自己画的，避免引入图标库）。统一 24×24、currentColor 描边。
import type { ReactNode, SVGProps } from "react";

type P = SVGProps<SVGSVGElement> & { size?: number };

function Svg({ size = 24, children, ...rest }: P & { children: ReactNode }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8}
      strokeLinecap="round" strokeLinejoin="round" {...rest}>
      {children}
    </svg>
  );
}

export const Back = (p: P) => <Svg {...p}><path d="M15 5l-7 7 7 7" /></Svg>;
export const Mute = (p: P) => (
  <Svg {...p}><path d="M4 9.5h3.5L12 6v12l-4.5-3.5H4z" /><path d="M16 9.5l4 5M20 9.5l-4 5" /></Svg>
);
export const Speaker = (p: P) => (
  <Svg {...p}><path d="M4 9.5h3.5L12 6v12l-4.5-3.5H4z" /><path d="M15.5 9.5a3.5 3.5 0 010 5M18 7.5a6.5 6.5 0 010 9" /></Svg>
);
export const NewChat = (p: P) => (
  <Svg {...p}><path d="M14 4H6a2 2 0 00-2 2v9a2 2 0 002 2h1v3l4-3h7a2 2 0 002-2v-5" /><path d="M18 2v6M15 5h6" /></Svg>
);
export const History = (p: P) => (
  <Svg {...p}><path d="M3.5 12a8.5 8.5 0 102.5-6" /><path d="M3 4v4h4" /><path d="M12 8v4.5l3 2" /></Svg>
);
export const Copy = (p: P) => (
  <Svg {...p}><rect x="8" y="8" width="12" height="12" rx="2.5" /><path d="M16 8V6a2 2 0 00-2-2H6a2 2 0 00-2 2v8a2 2 0 002 2h2" /></Svg>
);
export const ThumbUp = (p: P) => (
  <Svg {...p}><path d="M7 11v9H4v-9zM7 11l4-7a2 2 0 012 2.5L12.3 10H18a2 2 0 012 2.3l-1.2 6A2 2 0 0116.8 20H7" /></Svg>
);
export const ThumbDown = (p: P) => (
  <Svg {...p}><path d="M7 13V4H4v9zM7 13l4 7a2 2 0 002-2.5L12.3 14H18a2 2 0 002-2.3l-1.2-6A2 2 0 0016.8 4H7" /></Svg>
);
export const Chevron = (p: P) => <Svg {...p}><path d="M10 7l5 5-5 5" /></Svg>;
export const Reply = (p: P) => <Svg {...p}><path d="M5 7v4a3 3 0 003 3h10" /><path d="M15 10l3 4-3 4" /></Svg>;
export const Links = (p: P) => (
  <Svg {...p}>
    <rect x="3" y="3" width="10" height="10" rx="3.5" transform="rotate(45 8 8)" />
    <rect x="11" y="11" width="10" height="10" rx="3.5" transform="rotate(45 16 16)" />
  </Svg>
);
export const Voice = (p: P) => (
  <Svg {...p}><circle cx="6" cy="12" r="1.6" fill="currentColor" stroke="none" /><path d="M10 8.5a5 5 0 010 7M14 6a8.5 8.5 0 010 12" /></Svg>
);
export const Send = (p: P) => <Svg {...p}><path d="M5 12h13M13 6l6 6-6 6" /></Svg>;
export const Stop = (p: P) => <Svg {...p}><rect x="7" y="7" width="10" height="10" rx="2" fill="currentColor" /></Svg>;
export const Close = (p: P) => <Svg {...p}><path d="M6 6l12 12M18 6L6 18" /></Svg>;
export const Wrench = (p: P) => (
  <Svg {...p}><path d="M14.5 5.5a4 4 0 00-5 5L4 16l4 4 5.5-5.5a4 4 0 005-5l-2.5 2.5-2.5-.5-.5-2.5z" /></Svg>
);
export const Bell = (p: P) => (
  <Svg {...p}><path d="M6 16V11a6 6 0 0112 0v5l1.5 2h-15z" /><path d="M10 20a2 2 0 004 0" /></Svg>
);
export const Lock = (p: P) => (
  <Svg {...p}><rect x="5" y="10" width="14" height="10" rx="2.5" /><path d="M8 10V7.5a4 4 0 018 0V10" /></Svg>
);
export const Camera = (p: P) => (
  <Svg {...p}><rect x="4" y="5" width="16" height="11" rx="5.5" /><circle cx="12" cy="10.5" r="2.5" /><path d="M9 20h6M12 16v4" /></Svg>
);
