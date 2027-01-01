from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from scripts.bench import METRICS, Sample, hit_api, hit_engine, pct, run_level, summarize

pytestmark = pytest.mark.anyio


def test_percentile_is_nearest_rank():
    values = [float(i) for i in range(1, 101)]
    assert (pct(values, 50), pct(values, 95), pct([3.0], 95), pct([], 95)) == (50.0, 95.0, 3.0, None)


async def test_closed_loop_keeps_exact_concurrency_and_count():
    running, peak = 0, 0

    async def one():
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.001)
        running -= 1
        return Sample("x", 1.0, 2.0)

    samples, _ = await run_level(one, 8, 50)
    assert len(samples) == 50 and peak == 8


async def test_failures_are_counted_not_hidden_in_latency():
    s = summarize([Sample("a", 10.0, 20.0, tokens=11), Sample("a", None, 5.0, error="HTTP 500")], 1.0)
    assert s["failed"] == 1 and s["ttft_p95_ms"] == 10.0 and s["tpot_p50_ms"] == 1.0
    assert s["errors"] == ["HTTP 500"]


async def test_api_ttft_starts_at_first_delta_not_status():
    body = (
        'event: status\ndata: {"session_id": "s"}\n\n'
        'event: delta\ndata: {"text": "你好"}\n\n'
        'event: done\ndata: {"usage": {"prompt_tokens": 9, "completion_tokens": 2}}\n\n'
    )
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=body)))
    s = await hit_api(client, "http://x", "问", "knowledge")
    assert s.ttft_ms is not None and (s.tokens, s.prompt_tokens, s.error) == (2, 9, "")
    only_status = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text=body.split("event: delta")[0]))
    )
    assert (await hit_api(only_status, "http://x", "问", "knowledge")).ttft_ms is None


async def test_engine_ignores_role_only_chunk():
    chunks = [
        {"choices": [{"delta": {"role": "assistant", "content": ""}}]},
        {"choices": [], "usage": {"prompt_tokens": 5, "completion_tokens": 0}},
    ]
    text = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
    client = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=text)))
    assert (await hit_engine(client, "http://x/v1", {}, {})).ttft_ms is None


def test_metric_names_with_labels():
    text = 'vllm:prefix_cache_hits_total{engine="0",model_name="q"} 120.0\n# TYPE x\nvllm:num_preemptions_total 2.0\n'
    assert dict(METRICS.findall(text)) == {"prefix_cache_hits_total": "120.0", "num_preemptions_total": "2.0"}
