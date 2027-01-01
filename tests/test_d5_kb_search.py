"""T3：分词、BM25、混合检索。全部用 HashEmbedder，结果确定。"""

import asyncio
import json
from pathlib import Path

import pytest

from app.kb.bm25 import BM25
from app.kb.embed import HashEmbedder
from app.kb.index import KnowledgeIndex
from app.kb.text import tokenize
from tests.d5_support import kb_index

pytestmark = pytest.mark.anyio
SEED = Path(__file__).resolve().parent.parent / "seed" / "eval_kb.jsonl"


def test_tokenize_keeps_model_names_and_numbers():
    assert tokenize("LIGHT1-vip 身高1.2m") == ["light1-vip", "身高", "1.2m"]
    assert tokenize("K1-W离线") == ["k1-w", "离线"]
    assert tokenize("徘徊报警") == ["徘徊", "徊报", "报警"]
    assert tokenize("锁") == ["锁"]


def test_bm25_prefers_rare_terms_and_handles_empty():
    docs = [tokenize("门锁 门锁 胁迫"), tokenize("门锁 指纹"), tokenize("门锁 密码")]
    bm = BM25(docs)
    assert bm.idf["胁迫"] > bm.idf["门锁"]
    s = bm.scores(tokenize("胁迫"))
    assert s[0] > 0 and s[1] == s[2] == 0
    assert bm.scores([]) == [0.0, 0.0, 0.0]


async def test_keyword_questions_recall_at_3():
    """HashEmbedder 只懂字面，所以只考“关键词问法”（k 开头、e01–e03）；同义改写留给真实模型评测（T4）。"""
    idx = kb_index()
    rows = [json.loads(line) for line in SEED.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [r for r in rows if r["id"].startswith("k") or r["id"] in ("e01", "e02", "e03")]
    hit = 0
    for r in rows:
        hits = await idx.search(r["query"], lang=r["lang"], model=r["model"], top_k=3)
        hit += any(h.chunk.doc_id in r["expect_docs"] for h in hits)
    assert hit / len(rows) >= 0.9, f"recall@3 = {hit}/{len(rows)}"


async def test_pre_filter_by_model_and_lang():
    idx = kb_index()
    hits = await idx.search("人脸识别 身高", lang="zh", model="V8", top_k=5)
    assert all("V8" in h.chunk.models or not h.chunk.models for h in hits), "不适用 V8 的文档不能出现"
    assert all(h.chunk.doc_id != "lock-face" for h in hits)
    en = await idx.search("privacy mode lights", lang="en", top_k=5)
    assert en and all(h.chunk.lang == "en" for h in en)


async def test_category_filter_keeps_service_docs():
    idx = kb_index()
    hits = await idx.search("电话提醒 联系人", lang="zh", category="ipc", top_k=3)
    assert hits[0].chunk.doc_id == "vas-phone-call", "服务类文档对所有品类都适用"
    assert all(h.chunk.category in ("ipc", "service") for h in hits)


async def test_hybrid_uses_both_rankings():
    idx = kb_index()
    [top] = await idx.search("胁迫密码能设成人脸吗", lang="zh", top_k=1)
    assert top.chunk.doc_id == "lock-duress" and top.bm25 > 0 and top.cosine > 0
    assert top.score > 1 / (idx.rrf_k + 1), "只在一路出现的块最多 1/(k+1)；超过它说明两路都召回了"


async def test_results_are_deterministic():
    idx = kb_index()
    a = [h.chunk.chunk_id for h in await idx.search("录像 8 秒", lang="zh")]
    b = [h.chunk.chunk_id for h in await idx.search("录像 8 秒", lang="zh")]
    assert a == b and len(a) == 4


async def test_index_embeds_documents_once_under_concurrency():
    class Counting(HashEmbedder):
        def __init__(self):
            super().__init__()
            self.batches = 0

        async def embed(self, texts):
            self.batches += 1
            await asyncio.sleep(0)
            return await super().embed(texts)

    from app.kb.docs import load_dir
    from app.kb.factory import KB_DIR

    emb = Counting()
    idx = KnowledgeIndex(load_dir(KB_DIR), emb)
    await asyncio.gather(*(idx.search("门锁", lang="zh") for _ in range(5)))
    assert emb.batches == 1 + 5, "文档只向量化一次（1 批），之后每次检索只向量化问题"


async def test_empty_filter_returns_nothing():
    idx = kb_index()
    assert await idx.search("门锁", lang="fr") == []
