"""混合检索：BM25（关键词）+ 向量（语义），用 RRF 融合。

为什么混合：
- 向量擅长同义改写：“开不了门”≈“无法解锁”；但对型号名、数字不敏感（“K1-W”“90 秒”）；
- BM25 擅长精确词，但不懂同义词。两路各取前 N，再融合。

为什么用 RRF（Reciprocal Rank Fusion）而不是把两种分数加权相加：
BM25 分数没有上限，余弦在 0~1，量纲不同，加权系数怎么调都别扭。RRF 只看名次：
    rrf(d) = Σ 1 / (k + rank_i(d))，k 一般取 60
在两路里都排得靠前的块胜出。

为什么先过滤再排名（pre-filter）：
如果先取前 4 再按型号过滤，可能 4 个都被过滤掉，用户就“查不到”。过滤条件（语言、品类、型号）
是硬约束，要在打分之前把不适用的块拿掉。

注意 RRF 分数只表示相对名次，不表示“相关程度”。判断“知识库里到底有没有答案”要看绝对分数
（这里用最高的余弦），见 kb_search 工具里的阈值。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

from .bm25 import BM25
from .docs import Chunk
from .embed import Embedder, cosine
from .text import tokenize


@dataclass
class Hit:
    chunk: Chunk
    score: float  # RRF 融合分，只用来排序
    bm25: float
    cosine: float


class KnowledgeIndex:
    def __init__(
        self,
        chunks: list[Chunk],
        embedder: Embedder,
        rrf_k: int = 60,
        candidates: int = 20,
        min_score: float = 0.2,
    ) -> None:
        self.chunks = chunks
        self.min_score = min_score  # 最高余弦低于它就当“知识库里没有”；不同 embedding 模型阈值不同，要标定
        self.embedder = embedder
        self.rrf_k = rrf_k
        self.candidates = candidates
        self._bm25 = BM25([tokenize(c.search_text) for c in chunks])
        self._vectors: list[list[float]] | None = None
        self._lock = asyncio.Lock()

    async def ensure_built(self) -> None:
        """第一次调用时把全部 chunk 的 search_text 交给 embedder 向量化，存进 self._vectors。
        并发调用也只能向量化一次（用 self._lock，进锁后再判断一次）。"""
        if self._vectors is None:
            async with self._lock:
                if self._vectors is None:
                    self._vectors = await self.embedder.embed([c.search_text for c in self.chunks])

    def _allowed(self, c: Chunk, lang: str | None, category: str | None, model: str | None) -> bool:
        """过滤条件（硬约束，在打分之前用）：
        - lang 给了就必须相等；
        - category 给了：块的 category 等于它，或者是 "service"（服务类对所有设备都适用）；
        - model 给了：块的 models 为空（通用），或者包含这个型号。"""
        return (
            (lang is None or c.lang == lang)
            and (category is None or c.category in (category, "service"))
            and (model is None or not c.models or model in c.models)
        )

    async def search(
        self,
        query: str,
        *,
        lang: str | None = None,
        category: str | None = None,
        model: str | None = None,
        top_k: int = 4,
    ) -> list[Hit]:
        """混合检索，返回最多 top_k 个 Hit：
        1. ensure_built；用 _allowed 筛出候选，没有就返回 []；
        2. 问题向量用 getattr(self.embedder, "embed_query", self.embedder.embed)（缓存版不缓存问题）；
        3. BM25：候选里分数 > 0 的按分数降序取前 self.candidates；向量：候选按余弦降序取前 self.candidates；
        4. RRF：fused[i] = Σ 1/(self.rrf_k + 名次)，名次从 1 开始；
        5. 按 fused 降序（并列按 chunk_id 升序，保证结果确定）取 top_k；Hit 里带上 bm25 和 cosine 原始分。"""
        await self.ensure_built()
        allowed = [i for i, c in enumerate(self.chunks) if self._allowed(c, lang, category, model)]
        if not allowed or top_k <= 0:
            return []
        query_embed = getattr(self.embedder, "embed_query", self.embedder.embed)
        [qvec] = await query_embed([query])
        # 先过滤，避免不适用型号占掉候选名额；IDF 也基于适用文档。
        bm = BM25([tokenize(self.chunks[i].search_text) for i in allowed]).scores(tokenize(query))
        bm_scores = dict(zip(allowed, bm, strict=True))
        similarities = {i: cosine(qvec, self._vectors[i]) for i in allowed}
        bm_rank = sorted(
            (i for i in allowed if bm_scores[i] > 0), key=lambda i: (-bm_scores[i], self.chunks[i].chunk_id)
        )[: self.candidates]
        vec_rank = sorted(allowed, key=lambda i: (-similarities[i], self.chunks[i].chunk_id))[
            : self.candidates
        ]
        fused = {}
        for ranking in (bm_rank, vec_rank):
            for rank, i in enumerate(ranking, 1):
                fused[i] = fused.get(i, 0.0) + 1 / (self.rrf_k + rank)
        chosen = sorted(fused, key=lambda i: (-fused[i], self.chunks[i].chunk_id))[:top_k]
        return [Hit(self.chunks[i], fused[i], bm_scores[i], similarities[i]) for i in chosen]
