"""分词：BM25 和 HashEmbedder 共用。不引入 jieba 等依赖。

中文没有空格，最省事又够用的办法是“字二元组”（bigram）：
“徘徊报警” → 徘徊 / 徊报 / 报警。“报警”这个词一定会出现在 bigram 里，
多出来的“徊报”这类噪音词在大量文档里分布很散，BM25 的 IDF 会把它压下去。

英文和型号按“单词”切，并保留型号里的连字符和小数点：
“LIGHT1-vip” → light1-vip，“1.2m” → 1.2m，“K1-W” → k1-w。
型号名、数字这类“精确匹配”的词正是 BM25 比向量检索强的地方。
"""

from __future__ import annotations

import re

_TOKEN = re.compile(r"[a-z0-9]+(?:[-.][a-z0-9]+)*|[一-鿿]+")


def tokenize(text: str) -> list[str]:
    out: list[str] = []
    for piece in _TOKEN.findall(text.lower()):
        if "一" <= piece[0] <= "鿿":
            if len(piece) == 1:
                out.append(piece)
            else:
                out.extend(piece[i : i + 2] for i in range(len(piece) - 1))
        else:
            out.append(piece)
    return out
