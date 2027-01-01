"""向量化（embedding）。

和 LLMGateway 一样只依赖接口：开发用 OpenAI 的 /v1/embeddings，生产用 vLLM 部署的 bge-m3 一类模型
（vLLM 同样提供 OpenAI 兼容的 /v1/embeddings），测试用 HashEmbedder，不联网、结果确定。

⚠️ 用户的问题会被发去做 embedding。所以和聊天模型一样：prod 只允许 vllm（私有部署）。
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Protocol

import httpx

from ..llm.base import LLMError
from .text import tokenize


class Embedder(Protocol):
    model: str

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """每段文本返回一个 L2 归一化的向量（这样余弦相似度 = 点积）。出错抛 LLMError。"""
        ...


def normalize(v: list[float]) -> list[float]:
    n = math.sqrt(sum(x * x for x in v)) or 1.0
    return [x / n for x in v]


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b, strict=True))


class HashEmbedder:
    """把分词结果哈希到固定维度的词袋向量。不懂语义（“开不了门”和“无法解锁”不相似），
    但确定、免费、离线，足够测试检索流程；语义效果用真实模型评测。"""

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim
        self.model = f"hash-{dim}"

    async def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for text in texts:
            v = [0.0] * self.dim
            for tok in tokenize(text):
                h = int.from_bytes(hashlib.md5(tok.encode()).digest()[:4], "little")
                v[h % self.dim] += 1.0
            out.append(normalize(v))
        return out


class OpenAICompatEmbedder:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        batch_size: int = 64,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.batch_size = batch_size
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(30.0, connect=5.0))

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """按 batch_size 分批 POST {base_url}/embeddings，body = {"model": ..., "input": [...]}；有 key 时带 Bearer。
        - 返回的 data 要按 index 排序（接口不保证顺序），每个向量 normalize；
        - 返回条数和这批输入不一致 → LLMError("upstream")；字段缺失/格式不对 → LLMError("upstream")；
        - 超时 → LLMError("timeout", retryable=True)；网络错误 → LLMError("upstream", retryable=True)；
        - 401/403 → auth，429 → rate_limited，其他非 200 → upstream；错误信息里只放 HTTP 状态码，不放响应体。
        """
        if self.batch_size < 1:
            raise ValueError("batch_size must be positive")
        out = []
        dimensions = None
        for offset in range(0, len(texts), self.batch_size):
            batch = texts[offset : offset + self.batch_size]
            try:
                response = await self._client.post(
                    f"{self.base_url}/embeddings",
                    headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {},
                    json={"model": self.model, "input": batch},
                )
            except httpx.TimeoutException as error:
                raise LLMError("timeout", retryable=True) from error
            except httpx.RequestError as error:
                raise LLMError("upstream", retryable=True) from error
            if response.status_code != 200:
                status = response.status_code
                code = "auth" if status in (401, 403) else "rate_limited" if status == 429 else "upstream"
                raise LLMError(code, f"HTTP {status}", retryable=status == 429 or status >= 500)
            try:
                data = response.json()["data"]
                if not isinstance(data, list) or len(data) != len(batch):
                    raise ValueError("Invalid count")
                data = sorted(data, key=lambda item: item["index"])
                if [item["index"] for item in data] != list(range(len(batch))):
                    raise ValueError("Invalid indexes")
                for item in data:
                    raw = item["embedding"]
                    if not isinstance(raw, list) or not raw:
                        raise ValueError("Invalid vector")
                    if any(
                        isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x)
                        for x in raw
                    ):
                        raise ValueError("Invalid values")
                    dimensions = dimensions or len(raw)
                    if len(raw) != dimensions or not any(raw):
                        raise ValueError("Invalid dimensions")
                    vector = normalize(raw)
                    if not all(math.isfinite(x) for x in vector):
                        raise ValueError("Invalid norm")
                    out.append(vector)
            except (ValueError, KeyError, TypeError, OverflowError) as error:
                raise LLMError("upstream", "Invalid embedding response") from error
        return out

    async def aclose(self) -> None:
        await self._client.aclose()


class CachedEmbedder:
    """按（模型名 + 文本）的 sha256 缓存向量到 JSON 文件：知识库不变就不重复花钱。

    只缓存文档块，不缓存用户问题（问题千变万化，缓存命中率低，还会把用户原文写进磁盘）。
    """

    def __init__(self, inner: Embedder, path: str | Path) -> None:
        self.inner, self.model, self.path = inner, inner.model, Path(path)
        self._cache: dict[str, list[float]] = (
            json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}
        )

    def _key(self, text: str) -> str:
        return hashlib.sha256(f"{self.model}\n{text}".encode()).hexdigest()

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """（加分）缓存里没有的文本去重后一次交给 inner；写回缓存文件（目录不存在要先建）；按输入顺序返回。"""
        missing = list(dict.fromkeys(text for text in texts if self._key(text) not in self._cache))
        if missing:
            vectors = await self.inner.embed(missing)
            if len(vectors) != len(missing):
                raise LLMError("upstream", "Invalid embedding count")
            self._cache.update(
                {self._key(text): vector for text, vector in zip(missing, vectors, strict=True)}
            )
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # 原子替换，重启时不会读到半份 JSON。
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")
            temporary.write_text(json.dumps(self._cache), encoding="utf-8")
            temporary.replace(self.path)
        return [self._cache[self._key(text)] for text in texts]

    async def embed_query(self, texts: list[str]) -> list[list[float]]:
        return await self.inner.embed(texts)
