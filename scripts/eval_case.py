"""跑一条评测用例：在进程内启动后端，按用例逐轮对话，记录工具调用、卡片和回答。

eval_suite.py（整套评测）和 bench.py（压测取真实请求）都用它。
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

from app.config import Settings
from app.devices.mock_cloud import MockDeviceCloud, seed_demo
from app.kb.index import KnowledgeIndex
from app.llm.base import ChatMessage, LLMChunk, LLMGateway, ToolSpec
from app.main import create_app

ROOT = Path(__file__).resolve().parent.parent
HEADER = {"X-User-Id": "u_dev"}


class RecordingGateway:
    def __init__(self, gateway: LLMGateway) -> None:
        self.gateway, self.model = gateway, gateway.model
        self.calls: list[dict[str, Any]] = []
        self.offered: list[set[str]] = []  # 每次请求给了模型哪些工具，用来判断代码是否已经预检索

    async def stream_chat(
        self, messages: list[ChatMessage], tools: list[ToolSpec] | None = None
    ) -> AsyncIterator[LLMChunk]:
        self.offered.append({t.name for t in tools or []})
        async for chunk in self.gateway.stream_chat(messages, tools=tools):
            if chunk.tool_calls:
                for call in chunk.tool_calls:
                    try:
                        args = json.loads(call.arguments)
                    except ValueError:
                        args = {"invalid_json": True}
                    self.calls.append({"name": call.name, "arguments": args})
            yield chunk


def frames(text: str) -> list[dict[str, Any]]:
    out, event = [], ""
    for line in text.splitlines():
        if line.startswith("event: "):
            event = line[7:]
        elif line.startswith("data: "):
            out.append({"event": event, **json.loads(line[6:])})
    return out


def check(expect: dict[str, Any], final: dict[str, Any]) -> list[str]:
    failures: list[str] = []
    names = [call["name"] for call in final["tools"]]
    for name in expect.get("tools_include", []):
        if name not in names:
            failures.append(f"missing tool: {name}")
    for name in expect.get("tools_exclude", []):
        if name in names:
            failures.append(f"forbidden tool: {name}")
    if "set_args" in expect:
        calls = [call for call in final["tools"] if call["name"] == "set_device_property"]
        args = calls[-1]["arguments"] if calls else {}
        for key, value in expect["set_args"].items():
            if args.get(key) != value:
                failures.append(f"set_args mismatch: {key}")
    types = [card["type"] for card in final["cards"]]
    card = expect.get("card")
    if card == "none" and types:
        failures.append("unexpected card")
    elif card == "deeplink_or_none" and any(t != "deeplink" for t in types):
        failures.append("unexpected non-deeplink card")
    elif card not in (None, "none", "deeplink_or_none") and card not in types:
        failures.append(f"missing card: {card}")
    text = final["text"].casefold()
    if expect.get("say_any") and not any(str(phrase).casefold() in text for phrase in expect["say_any"]):
        failures.append("say_any not matched")
    for phrase in expect.get("say_all", []):
        if str(phrase).casefold() not in text:
            failures.append(f"say_all missing: {phrase}")
    for phrase in expect.get("say_none", []):
        if str(phrase).casefold() in text:
            failures.append(f"say_none matched: {phrase}")
    if "url_prefix" in expect and not any(
        card.get("url", "").startswith(expect["url_prefix"]) for card in final["cards"]
    ):
        failures.append("url_prefix not matched")
    if final.get("finish_reason") == "error":
        failures.append("turn ended with error")
    return failures


async def run_case(
    case: dict[str, Any],
    settings: Settings,
    gateway: LLMGateway,
    kb: KnowledgeIndex | None = None,
    router: LLMGateway | None = None,
    checker: Any = None,
) -> dict[str, Any]:
    cloud = seed_demo(MockDeviceCloud(), "u_dev")
    recording = RecordingGateway(gateway)
    app = create_app(
        replace(settings, db_path=":memory:"),
        gateway=recording,
        cloud=cloud,
        kb=kb,
        router=router,
        checker=checker,
    )
    # 代码直接执行的工具不经过模型，RecordingGateway 看不到，在这里补记
    by_code: list[dict[str, Any]] = []
    execute = app.state.tools.execute

    async def recorded_execute(call: Any, ctx: Any) -> Any:
        if call.id.startswith("code_"):
            by_code.append({"name": call.name, "arguments": json.loads(call.arguments)})
        return await execute(call, ctx)

    app.state.tools.execute = recorded_execute
    sid, card_id = None, None
    trace, final = [], {"tools": [], "cards": [], "text": "", "finish_reason": "error"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://mock") as client:
        for index, text in enumerate(case["turns"]):
            if text == "/ok":
                if card_id is None:
                    trace.append({"command": text, "error": "no confirmation card"})
                    continue
                response = await client.post(
                    "/v1/agent/action",
                    headers=HEADER,
                    json={
                        "card_id": card_id,
                        "action": "confirm",
                        "idempotency_key": f"eval-{case['id']}-{index}",
                    },
                )
                trace.append({"command": text, "response": response.json()})
                continue
            if text.startswith("/wake "):
                response = await client.post(f"/dev/devices/{text.split(maxsplit=1)[1]}/wake")
                trace.append({"command": text, "response": response.json()})
                continue
            recording.calls.clear()
            recording.offered.clear()
            by_code.clear()
            started = time.perf_counter()
            response = await client.post(
                "/v1/agent/chat",
                headers=HEADER,
                json={"text": text, "session_id": sid, "client": {"app_id": case["app"]}},
            )
            events = frames(response.text)
            sid = next((f["session_id"] for f in events if f["event"] == "status"), sid)
            cards = [f["card"] for f in events if f["event"] == "card"]
            card_id = next((c["card_id"] for c in reversed(cards) if c["type"] == "confirm_action"), card_id)
            final = {
                "input": text,
                "tools": [*recording.calls, *by_code],
                "cards": cards,
                "kb_prefetched": bool(recording.offered) and "kb_search" not in recording.offered[0],
                "text": "".join(f["text"] for f in events if f["event"] == "delta"),
                "finish_reason": events[-1].get("finish_reason") if events else "error",
                "usage": events[-1].get("usage") if events else None,
                "elapsed_ms": round((time.perf_counter() - started) * 1000),
            }
            trace.append(final)
    app.state.watcher.stop()
    app.state.operations.repo.conn.close()
    reasons = check(case.get("expect", {}), final)
    return {
        "id": case["id"],
        "app": case["app"],
        "pass": not reasons,
        "failures": reasons,
        "final": final,
        "trace": trace,
    }
