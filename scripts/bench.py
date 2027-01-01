"""压测：并发越来越高时，用户要等多久才看到第一个字（TTFT）。

两个目标分开测，才知道时间花在哪：
  engine  直接打 vLLM，请求内容和小乐真实发出的一样 → 只看推理引擎
  api     打小乐后端 /v1/agent/chat → 用户真实感受，多了意图判断、检索、工具调用

测法：
- 闭环：N 个虚拟用户，各自收完一条回答马上发下一条，所以“并发 N”就是一直有 N 条在进行；
- 每档先预热再计时，每档至少 100 个请求，否则 P95 没有意义；
- 每个问题前加一个随机编号，避免整条 prompt 都命中缓存，得到好看但不真实的数字；
- 只选需要模型回答的问题。开门之类由代码直接回复，几十毫秒就返回，混进来会拉低 TTFT。

用法（vLLM 要开着；测 api 还要先启动后端）：
  python -m scripts.bench --target engine
  python -m scripts.bench --target api
  python -m scripts.bench --target engine --tag no_prefix_cache   # vLLM 关掉前缀缓存后重测
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import random
import re
import time
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

from app.config import Settings
from app.kb.factory import build_index
from app.llm.base import ChatMessage, LLMChunk, ToolSpec
from app.llm.openai_compat import OpenAICompatGateway
from scripts.eval_case import run_case

ROOT = Path(__file__).resolve().parent.parent
STATUS_QUESTIONS = [
    "入户门锁还有多少电",
    "书房门锁还有多少电",
    "客厅摄像头的隐私模式开着吗",
    "门口摄像头的夜视是什么模式",
    "入户门现在锁好了吗",
]
METRICS = re.compile(
    r"^vllm:(prefix_cache_hits_total|prefix_cache_queries_total|num_preemptions_total)(?:\{[^}]*\})?\s+(\S+)",
    re.MULTILINE,
)


@dataclass
class Sample:
    kind: str
    ttft_ms: float | None  # None = 没收到正文
    total_ms: float
    tokens: int = 0
    prompt_tokens: int = 0
    error: str = ""

    @property
    def tpot_ms(self) -> float | None:
        if self.ttft_ms is None or self.tokens < 2:
            return None
        return (self.total_ms - self.ttft_ms) / (self.tokens - 1)


def pct(values: list[float], q: float) -> float | None:
    """最近秩法：P95 是真实出现过的某个值，不做插值。"""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * q / 100) - 1)]


async def sse_events(response: httpx.Response) -> AsyncIterator[tuple[str, str]]:
    event = "message"
    async for line in response.aiter_lines():
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            yield event, line[5:].strip()
        elif not line:
            event = "message"


async def hit_api(client: httpx.AsyncClient, base: str, text: str, kind: str) -> Sample:
    t0 = time.perf_counter()
    first, tokens, prompt, error = None, 0, 0, ""
    try:
        async with client.stream(
            "POST",
            f"{base}/v1/agent/chat",
            headers={"X-User-Id": "u_dev"},
            json={"text": text, "client": {"app_id": "lechange", "platform": "web"}},
        ) as r:
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            async for event, data in sse_events(r):
                if event == "delta" and first is None:
                    first = (time.perf_counter() - t0) * 1000
                elif event == "error":
                    error = json.loads(data).get("code", "error")
                elif event == "done":
                    usage = json.loads(data).get("usage") or {}
                    tokens, prompt = usage.get("completion_tokens", 0), usage.get("prompt_tokens", 0)
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"[:120]
    return Sample(kind, first, (time.perf_counter() - t0) * 1000, tokens, prompt, error)


async def hit_engine(client: httpx.AsyncClient, base: str, payload: dict, headers: dict) -> Sample:
    t0 = time.perf_counter()
    first, tokens, prompt, error = None, 0, 0, ""
    try:
        async with client.stream("POST", f"{base}/chat/completions", json=payload, headers=headers) as r:
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code}")
            async for _, data in sse_events(r):
                if data == "[DONE]":
                    continue  # 不能 break：要读到结尾，连接才能复用
                chunk = json.loads(data)
                if chunk.get("usage"):
                    tokens = chunk["usage"].get("completion_tokens", 0)
                    prompt = chunk["usage"].get("prompt_tokens", 0)
                for choice in chunk.get("choices", []):
                    delta = choice.get("delta") or {}
                    if first is None and (delta.get("content") or delta.get("tool_calls")):
                        first = (time.perf_counter() - t0) * 1000
    except Exception as exc:
        error = f"{type(exc).__name__}: {exc}"[:120]
    return Sample("engine", first, (time.perf_counter() - t0) * 1000, tokens, prompt, error)


class CaptureGateway:
    """不调用模型，只把小乐第一轮要发出去的内容截下来。"""

    model = "capture"

    def __init__(self) -> None:
        self.messages: list[ChatMessage] = []
        self.tools: list[ToolSpec] | None = None

    async def stream_chat(
        self, messages: list[ChatMessage], tools: list[ToolSpec] | None = None
    ) -> AsyncIterator[LLMChunk]:
        self.messages, self.tools = list(messages), tools
        yield LLMChunk(delta="ok", finish_reason="stop")


def knowledge_questions() -> list[str]:
    rows = [
        json.loads(x) for x in (ROOT / "seed/eval_kb.jsonl").read_text(encoding="utf-8").splitlines() if x
    ]
    return [r["query"] for r in rows if r["lang"] == "zh"]


async def engine_payloads(settings: Settings, questions: list[str]) -> list[dict]:
    kb = build_index(settings)
    shape = OpenAICompatGateway(
        settings.llm_base_url,
        "",
        settings.llm_model,
        extra_body=json.loads(settings.llm_extra_body) if settings.llm_extra_body else {},
    )
    out = []
    try:
        for q in questions:
            cap = CaptureGateway()
            await run_case({"id": "b", "app": "lechange", "turns": [q], "expect": {}}, settings, cap, kb)
            out.append({**shape._payload(cap.messages, cap.tools), "max_tokens": 128})
    finally:
        await shape.aclose()
        inner = getattr(kb.embedder, "inner", kb.embedder)
        if hasattr(inner, "aclose"):
            await inner.aclose()
    return out


async def vllm_counters(client: httpx.AsyncClient, base: str) -> dict[str, float]:
    try:
        r = await client.get(base.removesuffix("/v1") + "/metrics")
        out: dict[str, float] = {}
        for name, value in METRICS.findall(r.text):
            out[name] = out.get(name, 0.0) + float(value)
        return out
    except Exception:
        return {}


async def run_level(one: Any, concurrency: int, requests: int) -> tuple[list[Sample], float]:
    """闭环：concurrency 个虚拟用户，共发 requests 条。"""
    left = requests
    samples: list[Sample] = []

    async def user() -> None:
        nonlocal left
        while left > 0:
            left -= 1
            samples.append(await one())

    t0 = time.perf_counter()
    await asyncio.gather(*(user() for _ in range(concurrency)))
    return samples, time.perf_counter() - t0


def summarize(samples: list[Sample], wall_s: float) -> dict[str, Any]:
    ok = [s for s in samples if not s.error and s.ttft_ms is not None]
    ttft = [s.ttft_ms for s in ok if s.ttft_ms is not None]
    tpot = [t for s in ok if (t := s.tpot_ms) is not None]
    row = {
        "requests": len(samples),
        "failed": len(samples) - len(ok),
        "ttft_p50_ms": pct(ttft, 50),
        "ttft_p95_ms": pct(ttft, 95),
        "total_p50_ms": pct([s.total_ms for s in ok], 50),
        "total_p95_ms": pct([s.total_ms for s in ok], 95),
        "tpot_p50_ms": pct(tpot, 50),
        "requests_per_s": len(ok) / wall_s,
        "output_tokens_per_s": sum(s.tokens for s in ok) / wall_s,
        "prompt_tokens_p50": pct([float(s.prompt_tokens) for s in ok], 50),
        "by_kind": {
            k: {
                "n": len(v),
                "ttft_p50_ms": pct(v, 50),
                "ttft_p95_ms": pct(v, 95),
            }
            for k in sorted({s.kind for s in ok})
            if (v := [s.ttft_ms for s in ok if s.kind == k and s.ttft_ms is not None])
        },
        "errors": sorted({s.error for s in samples if s.error})[:5],
    }
    return {k: round(v, 1) if isinstance(v, float) else v for k, v in row.items()}


def markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# 压测：{report['target']}（{report['model']}{'，' + report['tag'] if report['tag'] else ''}）",
        "",
        f"- 时间：{report['started_at']}；每档 {report['requests']} 个请求，闭环",
        f"- 备注：{report['note'] or '无'}",
        "",
        "| 并发 | TTFT P50 | TTFT P95 | 整条 P95 | 每字间隔 P50 | 请求/秒 | 输出 token/秒 | 前缀缓存命中 | 抢占 | 失败 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in report["levels"]:
        hit = f"{r['prefix_hit_rate']:.0%}" if r["prefix_hit_rate"] is not None else "-"
        lines.append(
            f"| {r['concurrency']} | {r['ttft_p50_ms']} ms | {r['ttft_p95_ms']} ms | {r['total_p95_ms']} ms "
            f"| {r['tpot_p50_ms']} ms | {r['requests_per_s']} | {r['output_tokens_per_s']} | {hit} "
            f"| {r['preemptions']} | {r['failed']} |"
        )
    return "\n".join(lines) + "\n"


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", choices=["engine", "api"], required=True)
    ap.add_argument("--levels", default="1,2,4,8")
    ap.add_argument("--requests", type=int, default=100, help="每档请求数，低于 100 时 P95 不可靠")
    ap.add_argument("--api", default="http://127.0.0.1:8000")
    ap.add_argument("--tag", default="")
    ap.add_argument("--note", default="", help="记下环境，例如“插电、高性能模式、max_model_len=4096”")
    opt = ap.parse_args()

    load_dotenv(ROOT / ".env")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    s = replace(Settings.from_env(), db_path=":memory:")
    rng = random.Random(7)  # 固定种子：前后两次压测的题目顺序相同，可以直接对比
    knowledge = knowledge_questions()
    headers = {"Authorization": f"Bearer {s.llm_api_key}"} if s.llm_api_key else {}

    limits = httpx.Limits(max_connections=64, max_keepalive_connections=64)
    async with httpx.AsyncClient(timeout=httpx.Timeout(120, connect=5), limits=limits) as client:
        if opt.target == "engine":
            print("准备真实请求内容（含检索到的资料）…", flush=True)
            payloads = await engine_payloads(s, knowledge)

            async def one() -> Sample:
                p = rng.choice(payloads)
                last = p["messages"][-1]
                marked = {**last, "content": f"（编号{rng.randrange(10**6):06d}）{last['content']}"}
                return await hit_engine(
                    client, s.llm_base_url, {**p, "messages": [*p["messages"][:-1], marked]}, headers
                )
        else:
            health = (await client.get(f"{opt.api}/healthz")).json()
            if health.get("llm_provider") != s.llm_provider or health.get("llm_model") != s.llm_model:
                raise SystemExit(f"后端用的模型和 .env 不一致，先重启后端：{health}")

            async def one() -> Sample:
                status = rng.random() < 0.3
                text = rng.choice(STATUS_QUESTIONS if status else knowledge)
                return await hit_api(
                    client,
                    opt.api,
                    f"（编号{rng.randrange(10**6):06d}）{text}",
                    "status" if status else "knowledge",
                )

        print("预热…", flush=True)
        warm, _ = await run_level(one, 4, 12)
        if all(x.error or x.ttft_ms is None for x in warm):
            raise SystemExit(f"预热全部失败：{warm[0].error or '没有收到正文'}")

        report: dict[str, Any] = {
            "target": opt.target,
            "model": s.llm_model,
            "tag": opt.tag,
            "note": opt.note,
            "requests": opt.requests,
            "started_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "levels": [],
        }
        for level in (int(x) for x in opt.levels.split(",")):
            before = await vllm_counters(client, s.llm_base_url)
            samples, wall = await run_level(one, level, opt.requests)
            after = await vllm_counters(client, s.llm_base_url)
            diff = {k: after[k] - before.get(k, 0.0) for k in after}
            queries = diff.get("prefix_cache_queries_total", 0)
            row = {
                "concurrency": level,
                **summarize(samples, wall),
                "prefix_hit_rate": diff.get("prefix_cache_hits_total", 0) / queries if queries else None,
                "preemptions": int(diff.get("num_preemptions_total", 0)),
                "samples": [asdict(x) for x in samples],
            }
            report["levels"].append(row)
            print(
                f"并发 {level}: TTFT P50 {row['ttft_p50_ms']} / P95 {row['ttft_p95_ms']} ms，"
                f"{row['requests_per_s']} 请求/秒，失败 {row['failed']}",
                flush=True,
            )
            if row["errors"]:
                print("  错误：", row["errors"], flush=True)

    name = f"bench_{opt.target}_{s.llm_model.replace('/', '_')}" + (f"_{opt.tag}" if opt.tag else "")
    (ROOT / "docs" / f"{name}.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    text = markdown(report)
    (ROOT / "docs" / f"{name}.md").write_text(text, encoding="utf-8")
    print("\n" + text + f"\n报告：docs/{name}.md")


if __name__ == "__main__":
    asyncio.run(main())
