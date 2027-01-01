"""测试共用：在 d4_support 的 world 上接好知识库（HashEmbedder，离线、确定）。"""

from __future__ import annotations

from app.kb.docs import load_dir
from app.kb.embed import HashEmbedder
from app.kb.factory import KB_DIR
from app.kb.index import KnowledgeIndex
from app.tools.kb_tools import register_kb_tools
from tests.d4_support import USER, World, world

__all__ = ["USER", "kb_index", "world5"]


def kb_index(min_score: float = 0.2) -> KnowledgeIndex:
    return KnowledgeIndex(load_dir(KB_DIR), HashEmbedder(), min_score=min_score)


def world5(**kw) -> World:
    w = world(**kw)
    w.deps.kb = kb_index()
    register_kb_tools(w.reg)
    return w
