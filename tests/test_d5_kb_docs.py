"""T3：知识库文档解析与切块。"""

import pytest

from app.kb.docs import chunk_doc, load_dir, parse_doc
from app.kb.factory import KB_DIR

DOC = """---
id: demo
title: 演示文档
category: smart_lock
models: LIGHT1-vip, V8i
lang: zh
---
## 第一节
第一段。

第二段。

## 第二节
只有一段。
"""


def test_parse_front_matter():
    meta, body = parse_doc(DOC)
    assert meta["id"] == "demo" and meta["models"] == "LIGHT1-vip, V8i"
    assert body.lstrip().startswith("## 第一节")


@pytest.mark.parametrize("raw", ["## 没有元数据\n正文", "---\ntitle: 缺 id\n---\n## a\nb\n"])
def test_bad_docs_are_rejected(raw):
    with pytest.raises(ValueError):
        parse_doc(raw)


def test_one_chunk_per_section_with_context():
    chunks = chunk_doc(DOC)
    assert [c.chunk_id for c in chunks] == ["demo#1", "demo#2"]
    assert chunks[0].section == "第一节" and "第二段" in chunks[0].text
    assert chunks[0].models == ("LIGHT1-vip", "V8i") and chunks[0].lang == "zh"
    assert chunks[1].search_text.startswith("演示文档｜第二节"), "检索文本要带上文档和小节标题"


def test_long_section_is_split_under_limit():
    para = "这是一句很长的说明。" * 30  # 300 字一段
    raw = DOC.replace("只有一段。", f"{para}\n\n{para}")
    chunks = chunk_doc(raw, max_chars=200)
    second = [c for c in chunks if c.section == "第二节"]
    assert len(second) >= 3 and all(len(c.text) <= 200 for c in second)
    assert "".join(c.text for c in second).replace("\n", "") == (para * 2), "切块不能丢字"


def test_empty_models_means_all():
    raw = DOC.replace("models: LIGHT1-vip, V8i", "models:")
    assert chunk_doc(raw)[0].models == ()


def test_repo_kb_loads_with_stable_ids():
    a, b = load_dir(KB_DIR), load_dir(KB_DIR)
    assert len(a) >= 50 and [c.chunk_id for c in a] == [c.chunk_id for c in b]
    assert len({c.chunk_id for c in a}) == len(a)
    assert {c.lang for c in a} == {"zh", "en"}
