// 两个品牌的文案。新增品牌只改这里（和后端 brand.py 的思路一样）。

import type { AppId } from "./types";

export interface Chip {
  label: string;
  badge?: string;
  /** 点击后直接发送的问题；为空表示走 action */
  ask?: string;
  action?: "devices" | "daily_report" | "coming_soon";
}

export interface Strings {
  assistant: string;
  locale: string;
  hi: (name: string) => string;
  intro: string;
  watchTitle: string;
  watchDesc: string;
  suggestions: string[];
  chips: Chip[];
  placeholder: string;
  placeholderWelcome: string;
  disclaimer: string;
  responseGenerated: string;
  refsFound: (n: number) => string;
  generating: string;
  thinking: string;
  callingTool: string;
  confirm: string;
  cancel: string;
  confirmedTitle: Record<string, string>;
  goToPage: string;
  deeplinkToast: (url: string) => string;
  comingSoon: string;
  voiceUnsupported: string;
  copied: string;
  newChat: string;
  devicesSheet: string;
  inbox: string;
  inboxEmpty: string;
  errorPrefix: string;
  dailyReportCard: { title: string; body: string };
  stoppedHint: string;
}

const zh: Strings = {
  assistant: "小乐",
  locale: "zh-CN",
  hi: (n) => `Hi ${n}`,
  intro: "我可以帮你设置设备、查看设备状态，解答使用中的问题。",
  watchTitle: "需要我帮你看家吗？",
  watchDesc: "开启看家任务后，小乐会帮你留意家里的动静。",
  suggestions: ["小乐能帮我做什么？", "入户门锁还有多少电？", "通道模式是什么？"],
  chips: [
    { label: "@设备", action: "devices" },
    { label: "每日报告", badge: "new", action: "daily_report" },
    { label: "故障排查", ask: "门锁收不到徘徊报警怎么办？" },
    { label: "智能场景", action: "coming_soon" },
    { label: "服务", ask: "设备巡检服务多少钱？" },
    { label: "账号管理", action: "coming_soon" },
  ],
  placeholder: "有问题尽管问我",
  placeholderWelcome: "设备离线了怎么办…",
  disclaimer: "内容由 AI 生成，仅供参考",
  responseGenerated: "回答已生成",
  refsFound: (n) => `为你找到 ${n} 条参考资料。`,
  generating: "正在为你生成回答…",
  thinking: "小乐正在思考",
  callingTool: "正在查询你的设备",
  confirm: "确认执行",
  cancel: "取消",
  confirmedTitle: {
    verified: "已生效",
    pending_wake: "已下发，等待设备联网",
    processing: "处理中",
    cancelled: "已取消",
    expired: "已过期",
    failed: "执行失败",
  },
  goToPage: "前往 App 页面",
  deeplinkToast: (u) => `演示环境：真实 App 会打开 ${u}`,
  comingSoon: "这个功能还在规划中",
  voiceUnsupported: "演示版暂不支持语音输入",
  copied: "已复制",
  newChat: "已开启新对话",
  devicesSheet: "选择要提问的设备",
  inbox: "消息通知",
  inboxEmpty: "还没有通知。确认一个“下次联网生效”的设置，再在设备模拟器里唤醒设备试试。",
  errorPrefix: "出错了",
  dailyReportCard: {
    title: "每日报告",
    body: "每日报告还在开发中。上线后我会每天定时帮你总结家里的重要事件。",
  },
  stoppedHint: "已停止",
};

const en: Strings = {
  assistant: "Yeemo",
  locale: "en-US",
  hi: (n) => `Hi ${n}`,
  intro: "I can help you set up devices and search for footages.",
  watchTitle: "Would you like help watching your home?",
  watchDesc: "Once tasks are enabled, they help watch over your home.",
  suggestions: ["What can Yeemo help me with?", "How much battery is left on the front door lock?", "Do the lights stay on in privacy mode?"],
  chips: [
    { label: "@Devices", action: "devices" },
    { label: "Daily report", badge: "new", action: "daily_report" },
    { label: "Troubleshooting", ask: "My lock stopped sending loitering alerts. What should I check?" },
    { label: "Smart Scenes", action: "coming_soon" },
    { label: "Service", ask: "How much does the device inspection service cost?" },
    { label: "Account Management", action: "coming_soon" },
  ],
  placeholder: "Ask me anything",
  placeholderWelcome: "What should I do if my device goes offline…",
  disclaimer: "AI-generated content. Please use for reference only.",
  responseGenerated: "Response generated.",
  refsFound: (n) => `${n} reference${n > 1 ? "s have" : " has"} been found for you.`,
  generating: "Generating an answer for you.",
  thinking: "Yeemo is thinking",
  callingTool: "Checking your devices",
  confirm: "Confirm",
  cancel: "Cancel",
  confirmedTitle: {
    verified: "Applied",
    pending_wake: "Sent · waiting for the device",
    processing: "Processing",
    cancelled: "Cancelled",
    expired: "Expired",
    failed: "Failed",
  },
  goToPage: "Open in app",
  deeplinkToast: (u) => `Demo: the real app would open ${u}`,
  comingSoon: "Coming soon",
  voiceUnsupported: "Voice input isn't available in this demo",
  copied: "Copied",
  newChat: "New chat started",
  devicesSheet: "Pick a device to ask about",
  inbox: "Notifications",
  inboxEmpty: "No notifications yet. Confirm a change on a sleeping device, then wake it in the simulator.",
  errorPrefix: "Error",
  dailyReportCard: {
    title: "Daily report",
    body: "Daily report is still in development. Once it's live, I'll summarize key events at home for you every day.",
  },
  stoppedHint: "Stopped",
};

export const STRINGS: Record<AppId, Strings> = { lechange: zh, imou_life: en };
