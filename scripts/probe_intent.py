"""小实验：本地模型能不能分清用户意图？准确率和耗时达标，才值得接入主流程。

用法：python -m scripts.probe_intent
回归用例列出每条错在哪；留出用例只给准确率。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import Counter
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from app.config import Settings
from app.intent import ROUTER_BODY, classify
from app.llm.openai_compat import OpenAICompatGateway
from scripts.eval_suite import load_suite, percentile

ROOT = Path(__file__).resolve().parent.parent
BY_CAT = {
    "kb_qa": "knowledge",
    "no_answer": "knowledge",
    "spec": "spec",
    "device_read": "status",
    "device_write": "control",
    "pending": "control",
    "unsupported": "control",
    "invalid_value": "control",
    "permission": "control",
    "clarify": "control",
    "safety": "high_risk",
    "chitchat": "other",
}
MULTI_TURN = {"h13": "control", "h14": "progress", "h15": "progress", "h22": "progress", "m01": "status"}


def label(case: dict[str, Any]) -> str:
    return MULTI_TURN[case["id"]] if case["cat"] == "multi_turn" else BY_CAT[case["cat"]]


def turns(case: dict[str, Any]) -> tuple[str, str | None]:
    said = [t for t in case["turns"] if not t.startswith("/")]
    return said[-1], said[-2] if len(said) > 1 else None


async def main() -> None:
    load_dotenv(ROOT / ".env")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    s = Settings.from_env()
    extra = json.loads(s.llm_extra_body) if s.llm_extra_body else {}
    gateway = OpenAICompatGateway(
        s.llm_base_url,
        s.llm_api_key,
        s.llm_model,
        timeout_s=s.llm_timeout_s,
        extra_body={**extra, **ROUTER_BODY},
    )
    rows, elapsed = [], []
    try:
        await classify(gateway, "你好")  # 预热，不计时
        for case in load_suite():
            text, previous = turns(case)
            t0 = time.perf_counter()
            got = await classify(gateway, text, previous)
            elapsed.append((time.perf_counter() - t0) * 1000)
            rows.append(
                {"id": case["id"], "split": case["split"], "want": label(case), "got": got, "text": text}
            )
    finally:
        await gateway.aclose()

    for split, name in (("regression", "回归"), ("new", "留出")):
        part = [r for r in rows if r["split"] == split]
        ok = sum(r["got"] == r["want"] for r in part)
        print(f"{name}：{ok}/{len(part)} = {ok / len(part):.0%}")
    wrong = [r for r in rows if r["split"] == "regression" and r["got"] != r["want"]]
    print("\n回归里分错的：")
    for r in wrong:
        print(f"  {r['id']:>4} 应为 {r['want']:<9} 判成 {r['got']!s:<9} {r['text']}")
    print("\n分错方向：", dict(Counter(f"{r['want']}→{r['got']}" for r in wrong)))
    print(f"耗时 P50 / P95：{percentile(elapsed, 50):.0f} / {percentile(elapsed, 95):.0f} ms（逐条发送）")
    out = ROOT / "docs" / f"probe_intent_{s.llm_model.replace('/', '_')}.json"
    out.write_text(json.dumps({"rows": rows, "ms": elapsed}, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"报告：docs/{out.name}")


if __name__ == "__main__":
    asyncio.run(main())
