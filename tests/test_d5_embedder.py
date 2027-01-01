"""T3：embedding 网关（MockTransport，不联网）与向量缓存。"""

import json
import math

import httpx
import pytest

from app.config import Settings
from app.kb.embed import CachedEmbedder, HashEmbedder, OpenAICompatEmbedder
from app.kb.factory import build_embedder
from app.llm.base import LLMError

pytestmark = pytest.mark.anyio


def fake_api(status=200, shuffle=False, drop=False):
    requests = []

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        requests.append(body)
        if status != 200:
            return httpx.Response(status, json={"error": {"message": "secret user text"}})
        data = [{"index": i, "embedding": [float(len(t)), 1.0, 0.0]} for i, t in enumerate(body["input"])]
        if shuffle:
            data.reverse()  # 接口不保证按输入顺序返回
        if drop:
            data = data[:-1]
        return httpx.Response(200, json={"data": data, "model": body["model"]})

    return requests, httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_batches_and_restores_order():
    requests, client = fake_api(shuffle=True)
    emb = OpenAICompatEmbedder("http://mock/v1", "k", "m", batch_size=2, client=client)
    vecs = await emb.embed(["a", "bb", "ccc", "dddd", "eeeee"])
    assert [len(r["input"]) for r in requests] == [2, 2, 1]
    assert requests[0]["model"] == "m"
    lengths = [round(v[0] / v[1]) for v in vecs]  # 第一维是文本长度，第二维是 1
    assert lengths == [1, 2, 3, 4, 5]
    assert all(math.isclose(sum(x * x for x in v), 1.0) for v in vecs), "要 L2 归一化"


@pytest.mark.parametrize("status, code", [(401, "auth"), (429, "rate_limited"), (500, "upstream")])
async def test_http_errors_map_to_llm_error(status, code):
    _, client = fake_api(status=status)
    emb = OpenAICompatEmbedder("http://mock/v1", "k", "m", client=client)
    with pytest.raises(LLMError) as e:
        await emb.embed(["x"])
    assert e.value.code == code and "secret" not in str(e.value)


async def test_count_mismatch_is_an_error():
    _, client = fake_api(drop=True)
    with pytest.raises(LLMError):
        await OpenAICompatEmbedder("http://mock/v1", "k", "m", client=client).embed(["a", "b"])


async def test_cache_avoids_paying_twice(tmp_path):
    class Counting(HashEmbedder):
        calls: list[list[str]] = []

        async def embed(self, texts):
            self.calls.append(list(texts))
            return await super().embed(texts)

    inner = Counting()
    path = tmp_path / "cache.json"
    a = await CachedEmbedder(inner, path).embed(["门锁", "通道模式", "门锁"])
    b = await CachedEmbedder(inner, path).embed(["通道模式", "门锁"])  # 新对象 = 重启后
    assert inner.calls == [["门锁", "通道模式"]], "重复文本只算一次，重启后直接读缓存"
    assert b == [a[1], a[0]]


async def test_query_embedding_is_not_cached(tmp_path):
    cached = CachedEmbedder(HashEmbedder(), tmp_path / "c.json")
    await cached.embed_query(["用户的原话"])
    assert not (tmp_path / "c.json").exists(), "用户问题不落盘"


def test_prod_must_not_send_queries_to_openai():
    with pytest.raises(RuntimeError):
        build_embedder(Settings(env="prod", embed_provider="openai", llm_api_key="k"))
    assert isinstance(build_embedder(Settings(env="prod", embed_provider="hash")), HashEmbedder)
