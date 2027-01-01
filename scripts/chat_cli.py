"""命令行对话，用来手动联调本地服务。

用法：
    python scripts/chat_cli.py                    # 乐橙 / 小乐
    python scripts/chat_cli.py --app imou_life    # Imou Life / yeemo

命令：
    /new            开新会话
    /ok  /no        确认 / 取消最近一张确认卡片
    /op             查询最近一次确认操作的状态（pending_wake 时用）
    /wake <设备ID>  模拟设备被唤醒（有人按门铃），触发离线配置生效
    /inbox          查看全部通知
    /quit           退出

每次输入后自动补拉新通知（GET /v1/agent/notifications?after=游标），有新的就打印 🔔。
真实 App 在前台时用 /v1/agent/notifications/stream 实时接收，这里为了简单用补拉。
"""

from __future__ import annotations

import argparse
import json
import time
import uuid

import httpx


def show_card(card: dict) -> None:
    t = card.get("type")
    if t == "confirm_action":
        print(f"\n  ┌ [确认卡片] {card['title']}（风险：{card['risk']}）")
        for c in card["changes"]:
            print(f"  │ {c['label']}：{c.get('from_value')} → {c['to_value']}")
        print("  └ 输入 /ok 确认，/no 取消")
    elif t == "deeplink":
        print(f"\n  [跳转入口] {card['title']} → {card['url']}")
    elif t == "sources":
        print(
            "\n  [参考资料] " + "；".join(f"[{i['ref']}] {i['title']}·{i['section']}" for i in card["items"])
        )
    elif t == "device_picker":
        names = "、".join(f"{o['name']}({o['device_id']})" for o in card["options"])
        print(f"\n  [选择设备] {card['title']}：{names}")
    else:
        print(f"\n  [卡片] {card.get('fallback_text')}")


def show_notifications(client: httpx.Client, url: str, headers: dict, after: int) -> int:
    r = client.get(f"{url}/v1/agent/notifications", params={"after": after}, headers=headers)
    if r.status_code != 200:
        return after
    page = r.json()
    for n in page["items"]:
        print(f"\n  🔔 [{n['kind']}] {n['title']}：{n['body']}")
    return page["next_after"]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--app", default="lechange", choices=["lechange", "imou_life"])
    ap.add_argument("--user", default="u_dev")
    args = ap.parse_args()
    headers = {"X-User-Id": args.user}

    session_id = None
    last_card: str | None = None
    last_op: str | None = None
    cursor = 0
    with httpx.Client(timeout=None) as client:
        cursor = show_notifications(client, args.url, headers, cursor)
        while True:
            cursor = show_notifications(client, args.url, headers, cursor)
            try:
                text = input("\n你 > ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if text in ("/quit", "/q"):
                break
            if text == "/inbox":
                show_notifications(client, args.url, headers, 0)
                continue
            if text == "/new":
                session_id = None
                print("（已开新会话）")
                continue
            if text in ("/ok", "/no"):
                if not last_card:
                    print("（没有待确认的卡片）")
                    continue
                body = {
                    "card_id": last_card,
                    "action": "confirm" if text == "/ok" else "cancel",
                    "idempotency_key": uuid.uuid4().hex,
                }
                r = client.post(f"{args.url}/v1/agent/action", json=body, headers=headers)
                print(f"[{r.status_code}] {r.text}")
                if r.status_code == 200:
                    last_op = r.json().get("operation_id")
                continue
            if text == "/op":
                if not last_op:
                    print("（还没有确认过操作）")
                    continue
                r = client.get(f"{args.url}/v1/agent/operations/{last_op}", headers=headers)
                print(f"[{r.status_code}] {r.text}")
                continue
            if text.startswith("/wake "):
                device_id = text.split(maxsplit=1)[1]
                r = client.post(f"{args.url}/dev/devices/{device_id}/wake")
                print(f"[{r.status_code}] {r.text}")
                cursor = show_notifications(client, args.url, headers, cursor)
                continue
            if not text:
                continue

            body = {"text": text, "session_id": session_id, "client": {"app_id": args.app}}
            t0, first = time.perf_counter(), None
            with client.stream("POST", f"{args.url}/v1/agent/chat", json=body, headers=headers) as r:
                if r.status_code != 200:
                    print(f"[HTTP {r.status_code}] {r.read().decode()}")
                    continue
                event = None
                for line in r.iter_lines():
                    if line.startswith("event: "):
                        event = line[7:]
                    elif line.startswith("data: "):
                        data = json.loads(line[6:])
                        if event == "status":
                            if data.get("stage") == "calling_tool":
                                print(" ⚙", end="", flush=True)
                            else:
                                session_id = data["session_id"]
                                print("助手 > ", end="", flush=True)
                        elif event == "delta":
                            first = first or time.perf_counter()
                            print(data["text"], end="", flush=True)
                        elif event == "card":
                            show_card(data["card"])
                            if data["card"].get("type") == "confirm_action":
                                last_card = data["card"]["card_id"]
                        elif event == "error":
                            print(f"\n[error:{data['code']}] {data['message']}", end="")
                        elif event == "done":
                            ttft = f"{(first - t0) * 1000:.0f}ms" if first else "-"
                            total = f"{(time.perf_counter() - t0) * 1000:.0f}ms"
                            print(
                                f"\n  ↳ {data['finish_reason']} | 首字 {ttft} | 总计 {total} | {data.get('usage')}"
                            )


if __name__ == "__main__":
    main()
