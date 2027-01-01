// 设备模拟器 + 演示设置。只用于开发联调：它“扮演”真实设备和平台，
// 让没有真设备的时候也能看到“离线配置排队 → 设备联网 → 生效 → 通知”的完整链路。
import { useCallback, useEffect, useState } from "react";
import { dev } from "../api";
import type { AppId, DevDevice } from "../types";
import * as I from "./Icons";

export interface DemoSettings {
  appId: AppId;
  userId: string;
  name: string;
}

const STATES: { v: DevDevice["online_state"]; zh: string }[] = [
  { v: "online", zh: "在线" },
  { v: "sleep_keepalive", zh: "休眠·可唤醒" },
  { v: "sleep_no_keepalive", zh: "休眠·不可唤醒" },
  { v: "offline", zh: "离线" },
];

const SCRIPT: Record<AppId, string[]> = {
  lechange: [
    "你好",
    "入户门锁还有多少电",
    "把客厅摄像头的隐私模式打开",
    "书房门锁的提示音调到最大",
    "刚才那个设置生效了吗",
    "通道模式是什么",
    "搬家这几天想让门一直开着，有办法吗",
    "入户门锁最多能录几个指纹",
    "帮我把门打开",
    "把爸妈家摄像头的隐私模式关掉",
    "客厅摄像头动检灵敏度调到 10",
    "门锁能防水吗",
  ],
  imou_life: [
    "Hello",
    "How much battery is left on the front door lock?",
    "Turn on privacy mode on the living room camera",
    "Set the study lock prompt volume to max",
    "Did that change take effect?",
    "Do the lights stay on in privacy mode?",
    "How many temporary passwords can I create?",
    "Help me open the door",
  ],
};

function value(v: unknown): string {
  if (v === true) return "开";
  if (v === false) return "关";
  if (v && typeof v === "object") {
    const b = v as { camera?: number; lock?: number };
    return [b.camera !== undefined ? `摄像机 ${b.camera}%` : "", b.lock !== undefined ? `门锁 ${b.lock}%` : ""]
      .filter(Boolean)
      .join(" / ");
  }
  return String(v);
}

export function DevPanel({
  settings,
  onSettings,
  onAsk,
  onToast,
  refreshKey,
}: {
  settings: DemoSettings;
  onSettings: (s: DemoSettings) => void;
  onAsk: (q: string) => void;
  onToast: (t: string) => void;
  refreshKey: number;
}) {
  const [devices, setDevices] = useState<DevDevice[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setDevices((await dev.devices()).devices);
      setError(null);
    } catch (e) {
      setError(`连不上后端的 /dev 接口：${(e as Error).message}。确认后端已启动、APP_ENV 不是 prod。`);
    }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 2000); // 轮询即可：只是开发面板
    return () => clearInterval(t);
  }, [load, refreshKey]);

  const run = async (key: string, fn: () => Promise<unknown>, done?: string) => {
    setBusy(key);
    try {
      await fn();
      if (done) onToast(done);
      await load();
    } catch (e) {
      onToast(`失败：${(e as Error).message}`);
    } finally {
      setBusy(null);
    }
  };

  const visible = devices.filter((d) => d.owner === settings.userId || settings.userId in d.shared_with);

  return (
    <div className="devpanel">
      <section>
        <h3>演示设置</h3>
        <label>
          App
          <select value={settings.appId} onChange={(e) => onSettings({ ...settings, appId: e.target.value as AppId })}>
            <option value="lechange">乐橙 · 小乐（中文）</option>
            <option value="imou_life">Imou Life · yeemo（英文）</option>
          </select>
        </label>
        <label>
          登录用户
          <select value={settings.userId} onChange={(e) => onSettings({ ...settings, userId: e.target.value })}>
            <option value="u_dev">u_dev（演示家庭主人）</option>
            <option value="u_parent">u_parent（爸妈，只有一台摄像头）</option>
          </select>
        </label>
        <label>
          称呼
          <input value={settings.name} onChange={(e) => onSettings({ ...settings, name: e.target.value })} />
        </label>
      </section>

      <section>
        <h3>
          设备模拟器
          <button className="mini" disabled={busy === "reset"} onClick={() => run("reset", dev.reset, "已恢复演示家庭")}>
            恢复初始状态
          </button>
        </h3>
        {error && <div className="dev-err">{error}</div>}
        {visible.map((d) => {
          const isLock = d.category === "smart_lock";
          const shared = d.owner !== settings.userId;
          const battery = d.properties.battery?.value as { camera?: number; lock?: number } | undefined;
          return (
            <div key={d.device_id} className={`dev-card st-${d.online_state}`}>
              <div className="dev-head">
                {isLock ? <I.Lock size={18} /> : <I.Camera size={18} />}
                <b>{d.name}</b>
                <span className="muted">
                  {d.model} · {d.device_id}
                  {shared ? " · 别人分享的" : ""}
                </span>
              </div>
              <div className="dev-row">
                <select
                  value={d.online_state}
                  onChange={(e) =>
                    run(d.device_id, () => dev.online(d.device_id, e.target.value as DevDevice["online_state"]))
                  }
                >
                  {STATES.map((x) => (
                    <option key={x.v} value={x.v}>
                      {x.zh}
                    </option>
                  ))}
                </select>
                <button
                  className="mini primary"
                  disabled={busy === d.device_id}
                  onClick={() => run(d.device_id, () => dev.wake(d.device_id), `${d.name} 已联网，离线配置已执行`)}
                  title="模拟有人按门铃/开门：设备联网，执行排队中的配置并上报"
                >
                  唤醒
                </button>
                {battery?.camera !== undefined && (
                  <button
                    className="mini"
                    onClick={() =>
                      run(d.device_id, () => dev.battery(d.device_id, { camera: Math.max(0, (battery.camera ?? 0) - 20) }))
                    }
                  >
                    摄像机电量 -20
                  </button>
                )}
                {battery && (
                  <button className="mini" onClick={() => run(d.device_id, () => dev.battery(d.device_id, { camera: 100, lock: 100 }))}>
                    充满
                  </button>
                )}
              </div>
              {d.pending.length > 0 && (
                <div className="dev-pending">⏳ 离线配置排队 {d.pending.length} 条：{JSON.stringify(d.pending)}</div>
              )}
              <table className="dev-props">
                <tbody>
                  {Object.entries(d.properties).map(([k, p]) => (
                    <tr key={k}>
                      <td>{p.label}</td>
                      <td>{value(p.value)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        })}
      </section>

      <section>
        <h3>演示脚本（点一下就发送）</h3>
        <div className="script">
          {SCRIPT[settings.appId].map((q) => (
            <button key={q} onClick={() => onAsk(q)}>
              {q}
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}
