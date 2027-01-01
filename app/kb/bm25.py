"""BM25：经典的关键词检索打分。

score(q, d) = Σ_t IDF(t) · tf(t,d)·(k1+1) / (tf(t,d) + k1·(1 - b + b·|d|/avgdl))
IDF(t) = ln((N - n_t + 0.5) / (n_t + 0.5) + 1)

- tf 越高分越高，但有上限（k1 控制饱和速度）：一个词出现 10 次不比出现 3 次重要多少；
- 长文档要打折（b 控制力度），否则长文档靠“词多”占便宜；
- 罕见词 IDF 高：“胁迫”比“门锁”更能区分文档。
"""

from __future__ import annotations

import math
from collections import Counter


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75) -> None:
        """预先算好：每篇的词频 Counter（self.tfs）、长度（self.lens）、平均长度（self.avgdl，
        docs 为空时记 0）、每个词的 IDF（self.idf，公式见模块说明）。保存 self.k1、self.b。"""
        self.k1, self.b = k1, b
        self.tfs = [Counter(doc) for doc in docs]
        self.lens = [len(doc) for doc in docs]
        self.avgdl = sum(self.lens) / len(docs) if docs else 0.0
        df = Counter(token for tf in self.tfs for token in tf)
        self.idf = {
            token: math.log((len(docs) - count + 0.5) / (count + 0.5) + 1) for token, count in df.items()
        }

    def scores(self, query: list[str]) -> list[float]:
        """返回每篇文档的分数（和 docs 顺序一致）。查询里重复的词按次数累加；文档里没有的词跳过；空查询全为 0。"""
        out = []
        for tf, length in zip(self.tfs, self.lens, strict=True):
            score = 0.0
            for token in query:
                freq = tf.get(token, 0)
                if freq:
                    score += (
                        self.idf[token]
                        * freq
                        * (self.k1 + 1)
                        / (freq + self.k1 * (1 - self.b + self.b * length / (self.avgdl or 1)))
                    )
            out.append(score)
        return out
