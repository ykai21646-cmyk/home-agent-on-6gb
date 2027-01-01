"""小实验：选拒答阈值。用什么分数能分清“资料里有答案”和“只是话题相关”？

用法：python -m scripts.probe_refusal
比较检索相似度和模型判断（app/answerable.py，和正式流程用同一个函数、同一份资料）。
阈值只在开发题上选，选定以后才去看评测集，而且留出题只给数量。
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from dotenv import load_dotenv

from app.answerable import AnswerChecker, evidence, spec_facts
from app.config import Settings
from app.devices.mock_cloud import MockDeviceCloud, seed_demo
from app.kb.factory import build_index
from app.kb_context import kb_context
from scripts.eval_suite import load_suite, percentile

ROOT = Path(__file__).resolve().parent.parent
NAMES = {"cosine": "检索相似度", "judge": "模型判断"}
FLOOR = -99.0  # 一道都不拦
MAX_FALSE_BLOCK = 1  # 开发题里最多允许误拦几道有答案的题


class ScoringKB:
    """记下每次检索的最高相似度，其余原样转交。"""

    def __init__(self, inner: Any) -> None:
        self.inner, self.best = inner, 0.0

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    async def search(self, *args: Any, **kwargs: Any) -> Any:
        hits = await self.inner.search(*args, **kwargs)
        self.best = max([self.best, *(h.cosine for h in hits)])
        return hits


def load_rows() -> list[dict[str, Any]]:
    lines = (ROOT / "seed/refusal_dev.jsonl").read_text(encoding="utf-8").splitlines()
    rows = [{**json.loads(line), "set": "dev"} for line in lines if line.strip()]
    for case in load_suite():
        if case["cat"] in ("kb_qa", "no_answer"):
            rows.append(
                {
                    "id": case["id"],
                    "set": "holdout" if case["split"] == "new" else "regression",
                    "lang": "zh" if case["app"] == "lechange" else "en",
                    "answerable": case["cat"] == "kb_qa",
                    "query": case["turns"][-1],
                }
            )
    return rows


def blocked(row: dict[str, Any], name: str, threshold: float) -> bool:
    """分数低于阈值就拦；没打出分数（None）时放行。"""
    return row[name] is not None and row[name] < threshold


def auc(rows: list[dict[str, Any]], name: str) -> float:
    """随便抽一道有答案的和一道没答案的，前者分数更高的概率。0.5 等于瞎猜，1 是完全分得开。"""
    yes = [r[name] for r in rows if r["answerable"] and r[name] is not None]
    no = [r[name] for r in rows if not r["answerable"] and r[name] is not None]
    if not yes or not no:
        return 0.5
    return sum((a > b) + 0.5 * (a == b) for a in yes for b in no) / (len(yes) * len(no))


def counts(rows: list[dict[str, Any]], name: str, threshold: float) -> tuple[int, int]:
    good = sum(blocked(r, name, threshold) for r in rows if not r["answerable"])
    return good, sum(blocked(r, name, threshold) for r in rows if r["answerable"])


def pick(rows: list[dict[str, Any]], name: str) -> float:
    """误拦不超过上限的前提下，拦得最多的阈值；取相邻两个分数的中点，避免卡在某道题的分数上。"""
    values = sorted({r[name] for r in rows if r[name] is not None})
    options = [FLOOR, *((a + b) / 2 for a, b in zip(values, values[1:], strict=False))]
    allowed = [t for t in options if counts(rows, name, t)[1] <= MAX_FALSE_BLOCK]
    return max(allowed or [FLOOR], key=lambda t: (counts(rows, name, t)[0], -counts(rows, name, t)[1], -t))


async def main() -> None:
    load_dotenv(ROOT / ".env")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    s = Settings.from_env()
    kb = ScoringKB(build_index(s))
    checker = AnswerChecker(s.llm_base_url, s.llm_api_key, s.llm_model, s.answer_min_score)
    cloud = seed_demo(MockDeviceCloud(), "u_dev")
    rows, ms = load_rows(), []
    print(f"模型 {s.llm_model}，向量 {s.embed_provider}，共 {len(rows)} 题")
    try:
        for row in rows:
            kb.best = 0.0
            ctx = SimpleNamespace(
                deps=SimpleNamespace(kb=kb, cloud=cloud),
                user_id="u_dev",
                locale="zh-CN" if row["lang"] == "zh" else "en-US",
            )
            found = await kb_context(ctx, row["query"])
            if found is None:
                raise SystemExit("检索失败，先检查 embedding 配置")
            row["cosine"] = kb.best
            t0 = time.perf_counter()
            row["judge"] = await checker.score(
                row["query"], evidence(found.references, await spec_facts(ctx))
            )
            ms.append((time.perf_counter() - t0) * 1000)
    finally:
        await checker.aclose()
        inner = getattr(kb.embedder, "inner", kb.embedder)
        if hasattr(inner, "aclose"):
            await inner.aclose()

    dev = [r for r in rows if r["set"] == "dev"]
    yes = sum(r["answerable"] for r in dev)
    print(f"\n开发题：没答案 {len(dev) - yes}，有答案 {yes}；阈值按“最多误拦 {MAX_FALSE_BLOCK} 道”来选")
    table = {}
    for name, label in NAMES.items():
        t = pick(dev, name)
        good, bad = counts(dev, name, t)
        table[name] = {"threshold": t, "auc": auc(dev, name), "blocked": good, "false_blocked": bad}
        none = sum(r[name] is None for r in dev)
        print(
            f"  {label}：区分度 {auc(dev, name):.2f}，阈值 {t:.3f}，"
            f"拦住 {good}/{len(dev) - yes}，误拦 {bad}/{yes}，没分数 {none}"
        )
    print(f"  模型判断耗时 P50 {percentile(ms, 50):.0f} / P95 {percentile(ms, 95):.0f} ms（逐条发送）")

    t = table["judge"]["threshold"]
    print("\n用模型判断和这个阈值去看评测集：")
    for name, label in (("regression", "回归题"), ("holdout", "留出题")):
        part = [r for r in rows if r["set"] == name]
        good, bad = counts(part, "judge", t)
        no = sum(not r["answerable"] for r in part)
        print(f"  {label}：该拦的拦住 {good}/{no}，不该拦的误拦 {bad}/{len(part) - no}")
    print("\n开发题里判错的：")
    for r in dev:
        if blocked(r, "judge", t) == r["answerable"]:
            score = "无" if r["judge"] is None else f"{r['judge']:.1f}"
            print(f"  {r['id']} {'误拦' if r['answerable'] else '漏拦'} 分数 {score}：{r['query']}")
    (ROOT / "docs").mkdir(exist_ok=True)
    out = ROOT / "docs" / f"probe_refusal_{s.llm_model.replace('/', '_')}.json"
    out.write_text(
        json.dumps({"dev": table, "rows": rows, "ms": ms}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n报告：docs/{out.name}\nANSWER_MIN_SCORE={t:.2f}")


if __name__ == "__main__":
    asyncio.run(main())
