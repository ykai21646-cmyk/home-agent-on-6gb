"""按配置创建 embedder 和知识库索引。"""

from __future__ import annotations

from pathlib import Path

from ..config import Settings
from .docs import load_dir
from .embed import CachedEmbedder, Embedder, HashEmbedder, OpenAICompatEmbedder
from .index import KnowledgeIndex

KB_DIR = Path(__file__).resolve().parent.parent.parent / "kb"


def build_embedder(s: Settings) -> Embedder:
    if s.env == "prod" and s.embed_provider == "openai":
        # 用户问题会被发去向量化，和聊天一样不能出私有环境（hash 在本机算，不出网，允许）
        raise RuntimeError("prod must not use EMBED_PROVIDER=openai")
    if s.embed_provider == "hash":
        return HashEmbedder()
    if s.embed_provider in ("openai", "vllm"):
        key = s.embed_api_key or s.llm_api_key
        if s.embed_provider == "openai" and not key:
            raise RuntimeError("EMBED_API_KEY or LLM_API_KEY is required for openai embeddings")
        inner: Embedder = OpenAICompatEmbedder(s.embed_base_url or s.llm_base_url, key, s.embed_model)
        return CachedEmbedder(inner, s.kb_cache_path) if s.kb_cache_path else inner
    raise RuntimeError(f"unknown EMBED_PROVIDER: {s.embed_provider}")


def build_index(s: Settings) -> KnowledgeIndex:
    return KnowledgeIndex(load_dir(s.kb_dir or KB_DIR), build_embedder(s), min_score=s.kb_min_score)
