"""对比关键词、语义与混合检索；只用评测集标定阈值，不修改知识原文。"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import statistics
from dataclasses import replace
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from app.config import Settings
from app.kb.bm25 import BM25
from app.kb.docs import load_dir
from app.kb.embed import CachedEmbedder, cosine
from app.kb.factory import KB_DIR, build_embedder
from app.kb.index import KnowledgeIndex
from app.kb.text import tokenize

ROOT = Path(__file__).resolve().parent.parent


def distribution(values: list[float]) -> dict[str, float]:
    return {"min": min(values), "median": statistics.median(values), "max": max(values)}


async def evaluate(provider: str, settings: Settings) -> dict[str, Any]:
    chunks = load_dir(settings.kb_dir or KB_DIR)
    rows = [
        json.loads(line)
        for line in (ROOT / "seed/eval_kb.jsonl").read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    configured = replace(
        settings,
        embed_provider=provider,
        embed_model="text-embedding-3-small",
        kb_cache_path=str(ROOT / f"data/kb_{provider}_cache.json"),
    )
    embedder = build_embedder(configured)
    index = KnowledgeIndex(chunks, embedder)
    try:
        await index.ensure_built()
        query_embed = getattr(embedder, "embed_query", embedder.embed)
        qvecs = await query_embed([row["query"] for row in rows])
        results = []
        for row, qvec in zip(rows, qvecs, strict=True):
            allowed = [
                i for i, chunk in enumerate(chunks) if index._allowed(chunk, row["lang"], None, row["model"])
            ]
            scores = dict(
                zip(
                    allowed,
                    BM25([tokenize(chunks[i].search_text) for i in allowed]).scores(tokenize(row["query"])),
                    strict=True,
                )
            )
            similarities = {i: cosine(qvec, index._vectors[i]) for i in allowed}
            bm = sorted((i for i in allowed if scores[i] > 0), key=lambda i: (-scores[i], chunks[i].chunk_id))
            vec = sorted(allowed, key=lambda i: (-similarities[i], chunks[i].chunk_id))
            fused: dict[int, float] = {}
            for ranking in (bm[: index.candidates], vec[: index.candidates]):
                for rank, i in enumerate(ranking, 1):
                    fused[i] = fused.get(i, 0.0) + 1 / (index.rrf_k + rank)
            hybrid = sorted(fused, key=lambda i: (-fused[i], chunks[i].chunk_id))
            methods = {}
            for name, ranking in (("bm25", bm), ("vector", vec), ("hybrid", hybrid)):
                first = next(
                    (rank for rank, i in enumerate(ranking, 1) if chunks[i].doc_id in row["expect_docs"]),
                    None,
                )
                methods[name] = {
                    "hit_at_3": first is not None and first <= 3,
                    "rr": 1 / first if first else 0.0,
                    "top3": [
                        {
                            "chunk_id": chunks[i].chunk_id,
                            "doc_id": chunks[i].doc_id,
                            "bm25": scores[i],
                            "cosine": similarities[i],
                        }
                        for i in ranking[:3]
                    ],
                }
            results.append(
                {
                    **row,
                    "max_cosine": max(similarities.values(), default=0.0),
                    "tool_max_cosine": max((similarities[i] for i in hybrid[:3]), default=0.0),
                    "methods": methods,
                }
            )
        positives = [r for r in results if r["expect_docs"]]
        negatives = [r for r in results if not r["expect_docs"]]
        metrics = {
            name: {
                "recall_at_3": sum(r["methods"][name]["hit_at_3"] for r in positives) / len(positives),
                "mrr": statistics.mean(r["methods"][name]["rr"] for r in positives),
            }
            for name in ("bm25", "vector", "hybrid")
        }
        answer_scores = distribution([r["tool_max_cosine"] for r in positives])
        noanswer_scores = distribution([r["tool_max_cosine"] for r in negatives])
        paraphrases = [r for r in results if r["id"].startswith("p")]
        pmin = min(r["tool_max_cosine"] for r in paraphrases)
        nmax = noanswer_scores["max"]
        threshold = (pmin + nmax) / 2 if pmin > nmax else nmax + 0.001
        report = {
            "provider": provider,
            "model": embedder.model,
            "documents": len({c.doc_id for c in chunks}),
            "chunks": len(chunks),
            "positive_count": len(positives),
            "negative_count": len(negatives),
            "metrics": metrics,
            "answer_scores": answer_scores,
            "noanswer_scores": noanswer_scores,
            "paraphrase_min": pmin,
            "selected_threshold": threshold,
            "threshold_separates_paraphrases": pmin > nmax,
            "threshold_rejects": [r["id"] for r in results if r["tool_max_cosine"] < threshold],
            "corpus_sha256": hashlib.sha256("".join(c.search_text for c in chunks).encode()).hexdigest(),
            "results": results,
        }
        (ROOT / f"docs/retrieval_{provider}.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            json.dumps({k: v for k, v in report.items() if k != "results"}, ensure_ascii=False, indent=2),
            flush=True,
        )
        return report
    finally:
        inner = embedder.inner if isinstance(embedder, CachedEmbedder) else embedder
        close = getattr(inner, "aclose", None)
        if close is not None:
            await close()


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--provider", choices=["hash", "openai", "both"], default="both")
    options = parser.parse_args()
    load_dotenv(ROOT / ".env")
    settings = Settings.from_env()
    for provider in ["hash", "openai"] if options.provider == "both" else [options.provider]:
        await evaluate(provider, settings)


if __name__ == "__main__":
    asyncio.run(main())
