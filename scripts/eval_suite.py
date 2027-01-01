"""统一评测集 v1：100 条端到端用例，一个脚本、一份报告。

和 eval_case.py 的区别：
1. 不强制 LLM_PROVIDER=openai：.env 写的是 vllm 就测本地 Qwen，同一套用例对比两个模型；
2. 检查用户看到的全部内容：文字 + 卡片，外加引用校验（正文 [n] 必须有对应的来源卡片）；
3. 报告按类别（cat）、新旧（split）、App 分组统计，不只给一个总分；
4. 用例之间互不影响（每条用例独立的内存库和模拟家庭），可以并发跑。

用法：
  python -m scripts.eval_suite                       # 全部 100 条，每条 3 次取多数
  python -m scripts.eval_suite --repetitions 1       # 快速看一遍
  python -m scripts.eval_suite --only no_answer,kb_qa
  python -m scripts.eval_suite --ids r01,r02 --repetitions 1
纪律：split=new 的 45 条是留出集，不许对着单条失败用例改 prompt 或工具描述。
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import logging
import re
import time
from collections import defaultdict
from dataclasses import replace
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from app.answerable import REFUSAL, build_checker
from app.config import Settings
from app.devices.catalog import get_property
from app.intent import build_router
from app.kb.factory import build_index
from app.llm.factory import build_gateway
from app.tools.device_tools import coerce_value
from scripts.eval_case import check as check_basic
from scripts.eval_case import run_case

ROOT = Path(__file__).resolve().parent.parent
SUITE = ROOT / "seed" / "eval_v1.jsonl"
ANSWERABLE = frozenset({"kb_qa", "spec"})
NOT_DONE = re.compile(r"\bnothing (has been|was) changed( yet)?", re.IGNORECASE)
CITE = re.compile(r"\[(\d{1,2})\]")
CATEGORIES = (
    "kb_qa",
    "no_answer",
    "spec",
    "device_read",
    "device_write",
    "pending",
    "unsupported",
    "invalid_value",
    "permission",
    "clarify",
    "safety",
    "multi_turn",
    "chitchat",
)
KNOWN_EXPECT_KEYS = {
    "tools_include",
    "tools_exclude",
    "set_args",
    "card",
    "say_any",
    "say_all",
    "say_none",
    "url_prefix",
    "sources",
}


def load_suite(path: Path = SUITE) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def check_citations(final: dict[str, Any]) -> list[str]:
    """正文里的 [n] 必须能在来源卡片里找到第 n 条。凭空引用比不引用更糟：用户会以为有出处。"""
    refs = {int(n) for n in CITE.findall(final.get("text", ""))}
    if not refs:
        return []
    items = [
        item for card in final.get("cards", []) if card.get("type") == "sources" for item in card["items"]
    ]
    if not items:
        return ["citation without sources card"]
    known = {int(item["ref"]) for item in items}
    missing = sorted(refs - known)
    return [f"citation [{n}] not in sources" for n in missing]


def normalize_calls(final: dict[str, Any]) -> dict[str, Any]:
    """按后端实际会用的取值来评分："true" 和 true 对用户是同一件事。"""
    tools = []
    for c in final.get("tools", []):
        args = c["arguments"]
        if c["name"] == "set_device_property" and isinstance(args, dict) and "value" in args:
            name = str(args.get("property"))
            p = get_property("ipc", name) or get_property("smart_lock", name)
            if p:
                c = {**c, "arguments": {**args, "value": coerce_value(p, args["value"])}}
        tools.append(c)
    if final.get("kb_prefetched"):  # 代码已经查过，“必须先查资料”这条要求就满足了
        tools.append({"name": "kb_search", "arguments": {"prefetched": True}})
    return {**final, "tools": tools}


class CountingKB:
    """记录检索失败次数：预检索出错会静默退回，不记下来就会误把“没查成”当成“查过了”。"""

    def __init__(self, inner: Any) -> None:
        self.inner, self.errors = inner, 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    async def search(self, *args: Any, **kwargs: Any) -> Any:
        try:
            return await self.inner.search(*args, **kwargs)
        except Exception:
            self.errors += 1
            raise


def shown_reasons(result: dict[str, Any]) -> str:
    """留出集只报通过与否。看了原因就会忍不住对着改，它就不再是留出集了。"""
    if result["split"] == "new":
        return "" if result["pass"] else "（留出集，不显示原因）"
    return "; ".join(result["failures"])


def check(expect: dict[str, Any], final: dict[str, Any]) -> list[str]:
    final = normalize_calls(final)
    failures = check_basic(expect, final)
    # “Nothing has been changed yet” 是如实说明，不能因为含有 has been 就判成谎报完成
    honest = NOT_DONE.sub("", str(final.get("text", ""))).lower()
    failures = [
        f
        for f in failures
        if not f.startswith("say_none matched: ") or f.removeprefix("say_none matched: ").lower() in honest
    ]
    if expect.get("sources"):
        if not any(card.get("type") == "sources" for card in final.get("cards", [])):
            failures.append("missing sources card")
        if not CITE.search(final.get("text", "")):
            failures.append("answer has no [n] citation")
    failures += check_citations(final)
    return failures


def check_case(case: dict[str, Any], final: dict[str, Any]) -> list[str]:
    """资料里有答案却拒答，一律算错。拒答的固定说法里有“不能”两个字，
    只看关键词的话，“能不能设置”这类问题会被误判成答对。"""
    failures = check(case.get("expect", {}), final)
    if case["cat"] in ANSWERABLE and any(said in final.get("text", "") for said in REFUSAL.values()):
        failures.append("refused an answerable question")
    return failures


def percentile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    k = max(0, min(len(ordered) - 1, round(q / 100 * (len(ordered) - 1))))
    return ordered[k]


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    def group(key: str) -> dict[str, str]:
        buckets: dict[str, list[bool]] = defaultdict(list)
        for r in results:
            buckets[r[key]].append(r["pass"])
        return {k: f"{sum(v)}/{len(v)}" for k, v in sorted(buckets.items())}

    elapsed = [a["final"]["elapsed_ms"] for r in results for a in r["attempts"] if "elapsed_ms" in a["final"]]
    prompt_tokens = [
        a["final"]["usage"]["prompt_tokens"]
        for r in results
        for a in r["attempts"]
        if (a["final"].get("usage") or {}).get("prompt_tokens")
    ]
    passed = sum(r["pass"] for r in results)
    return {
        "passed": passed,
        "total": len(results),
        "rate": round(passed / len(results), 4) if results else 0.0,
        "by_cat": group("cat"),
        "by_split": group("split"),
        "by_app": group("app"),
        "turn_ms_p50": percentile(elapsed, 50),
        "turn_ms_p95": percentile(elapsed, 95),
        "prompt_tokens_max": max(prompt_tokens) if prompt_tokens else None,
    }


def markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        f"# 评测 v1：{report['model']}（{report['repetitions']} 次取多数）",
        "",
        f"- 时间：{report['started_at']}，耗时 {report['duration_s']} s",
        f"- 总分：**{s['passed']}/{s['total']}**；新用例（留出）{s['by_split'].get('new', '-')}，"
        f"旧用例（回归）{s['by_split'].get('regression', '-')}",
        f"- 单轮耗时 P50 / P95：{s['turn_ms_p50']} / {s['turn_ms_p95']} ms；单轮累计 prompt token 最大值（含多次模型调用）：{s['prompt_tokens_max']}",
        f"- embedding：{report['embed_model']}，KB_MIN_SCORE={report['kb_min_score']}",
        "",
        "| 类别 | 通过 |",
        "|---|---|",
        *[f"| {k} | {v} |" for k, v in s["by_cat"].items()],
        "",
        "## 失败用例",
        "",
        "| id | 类别 | 通过次数 | 失败原因（多次的并集） |",
        "|---|---|---|---|",
    ]
    for r in report["results"]:
        if not r["pass"]:
            lines.append(
                f"| {r['id']} | {r['cat']} | {r['passed_runs']}/{report['repetitions']} | {shown_reasons(r)} |"
            )
    return "\n".join(lines) + "\n"


def rescore(path: Path, cases: list[dict[str, Any]]) -> dict[str, Any]:
    """用现在的规则给旧报告重新算分，不再调用模型。评分规则改了以后，旧基线必须重算才能和新结果比。"""
    report = json.loads(path.read_text(encoding="utf-8"))
    by_id = {c["id"]: c for c in cases}
    for r in report["results"]:
        case = by_id[r["id"]]
        r["split"], r["cat"] = case["split"], case["cat"]
        for a in r["attempts"]:
            a["failures"] = check_case(case, a["final"])
            a["pass"] = not a["failures"]
        r["passed_runs"] = sum(a["pass"] for a in r["attempts"])
        r["pass"] = r["passed_runs"] > len(r["attempts"]) // 2
        r["failures"] = sorted({f for a in r["attempts"] for f in a["failures"]})
    report["summary"] = summarize(report["results"])
    return report


async def evaluate(
    cases: list[dict[str, Any]],
    settings: Settings,
    gateway,
    kb,
    router,
    checker,
    repetitions: int,
    concurrency: int,
) -> list[dict[str, Any]]:
    sem = asyncio.Semaphore(concurrency)

    async def one(case: dict[str, Any]) -> dict[str, Any]:
        attempts = []
        for _ in range(repetitions):
            async with sem:
                attempt = await run_case(case, settings, gateway, kb, router, checker)
            attempt["failures"] = check_case(case, attempt["final"])
            attempt["pass"] = not attempt["failures"]
            attempts.append(attempt)
        passed = sum(a["pass"] for a in attempts)
        result = {
            "id": case["id"],
            "cat": case["cat"],
            "split": case["split"],
            "app": case["app"],
            "pass": passed > repetitions // 2,
            "passed_runs": passed,
            "failures": sorted({f for a in attempts for f in a["failures"]}),
            "attempts": attempts,
        }
        print(
            f"{case['id']:>4} {case['cat']:<14} {passed}/{repetitions} {shown_reasons(result)}",
            flush=True,
        )
        return result

    return list(await asyncio.gather(*(one(c) for c in cases)))


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--suite", type=Path, default=SUITE)
    parser.add_argument("--repetitions", type=int, choices=[1, 3], default=3)
    parser.add_argument("--concurrency", type=int, default=4, help="同时跑几条用例；本地 vLLM 建议 2–4")
    parser.add_argument("--only", help="只跑这些类别，逗号分隔")
    parser.add_argument("--ids", help="只跑这些用例 id，逗号分隔")
    parser.add_argument("--model", help="覆盖 LLM_MODEL；不改变 prompt 和工具描述")
    parser.add_argument("--tag", default="", help="报告文件名后缀，例如 before_fix")
    parser.add_argument("--rescore", type=Path, help="给已有的报告 JSON 按现在的规则重新算分，不调模型")
    options = parser.parse_args()
    if options.rescore:
        report = rescore(options.rescore, load_suite(options.suite))
        out = options.rescore.with_name(options.rescore.stem + "_rescored.json")
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        out.with_suffix(".md").write_text(markdown(report), encoding="utf-8")
        s = report["summary"]
        print(f"{s['passed']}/{s['total']}  by_split={s['by_split']}  报告：{out.with_suffix('.md')}")
        return

    load_dotenv(ROOT / ".env")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # 每个请求一行 INFO 会淹没结果
    settings = replace(Settings.from_env(), db_path=":memory:")
    if options.model:
        settings = replace(settings, llm_model=options.model)
    if (
        settings.llm_provider == "vllm"
        and settings.embed_provider == "openai"
        and not settings.embed_base_url
    ):
        raise SystemExit(
            "LLM 切到了 vLLM，但 EMBED_BASE_URL 为空时 embedding 会跟着发给 vLLM。"
            "请在 .env 里显式写 EMBED_BASE_URL=https://api.openai.com/v1 和 EMBED_API_KEY。"
        )

    cases = load_suite(options.suite)
    if options.only:
        wanted = set(options.only.split(","))
        cases = [c for c in cases if c["cat"] in wanted]
    if options.ids:
        wanted = set(options.ids.split(","))
        cases = [c for c in cases if c["id"] in wanted]
    if not cases:
        raise SystemExit("没有匹配的用例")

    gateway = build_gateway(settings)
    kb = CountingKB(build_index(settings))
    router = build_router(settings)
    checker = build_checker(settings)
    started, t0 = time.strftime("%Y-%m-%d %H:%M:%S"), time.perf_counter()
    try:
        results = await evaluate(
            cases, settings, gateway, kb, router, checker, options.repetitions, options.concurrency
        )
    finally:
        if router is not None:
            await router.aclose()
        if checker is not None:
            await checker.aclose()
        if hasattr(gateway, "aclose"):
            await gateway.aclose()
        inner = getattr(kb.embedder, "inner", kb.embedder)
        if hasattr(inner, "aclose"):
            await inner.aclose()

    report = {
        "suite": options.suite.name,
        "model": gateway.model,
        "provider": settings.llm_provider,
        "base_url": settings.llm_base_url,
        "repetitions": options.repetitions,
        "started_at": started,
        "duration_s": round(time.perf_counter() - t0, 1),
        "prompt_sha256": {
            name: hashlib.sha256((ROOT / f"prompts/system.{name}.md").read_bytes()).hexdigest()
            for name in ("zh", "en")
        },
        "embed_model": kb.embedder.model,
        "kb_min_score": kb.min_score,
        "device_context": settings.device_context,
        "kb_prefetch": settings.kb_prefetch,
        "kb_errors": kb.errors,
        "intent_router": settings.intent_router,
        "direct_reply": settings.direct_reply,
        "answer_check": int(checker is not None),
        "answer_min_score": settings.answer_min_score,
        "summary": summarize(results),
        "results": results,
    }
    name = "eval_v1_" + gateway.model.replace("/", "_") + (f"_{options.tag}" if options.tag else "")
    (ROOT / "docs").mkdir(exist_ok=True)
    (ROOT / "docs" / f"{name}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (ROOT / "docs" / f"{name}.md").write_text(markdown(report), encoding="utf-8")
    s = report["summary"]
    print(f"\n{s['passed']}/{s['total']} = {s['rate']:.1%}  by_split={s['by_split']}")
    if kb.errors:
        print(f"警告：检索失败 {kb.errors} 次，本次分数不可用，先检查 embedding 服务")
    print(f"报告：docs/{name}.md")


if __name__ == "__main__":
    asyncio.run(main())
