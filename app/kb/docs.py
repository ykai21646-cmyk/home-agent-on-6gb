"""知识库文档的读取与切块。

文档格式（kb/*.md）：开头一段 --- 包起来的元数据（简单的 key: value，不需要 yaml 库），
正文按 “## 小标题” 分节。

切块规则：
- 一节一块；一节超过 max_chars 时按空行分段，尽量把几段拼成不超过 max_chars 的块；
  单段仍超长就按句号硬切。
- 每块检索用的文本前面带上“文档标题｜小节标题”。只看一段“等待 90 秒后自动解除”的话，
  检索器不知道它在说门锁锁定；带上标题，块就有了上下文。
- chunk_id = 文档 id + "#" + 序号（从 1 开始），引用和评测都靠它。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    title: str
    section: str
    text: str  # 正文（给模型和用户看的）
    category: str
    models: tuple[str, ...]  # 适用型号；空表示该品类通用
    lang: str

    @property
    def search_text(self) -> str:
        return f"{self.title}｜{self.section}\n{self.text}"


def parse_doc(raw: str) -> tuple[dict[str, str], str]:
    """拆出元数据和正文：开头必须是 "---\n"，到下一个 "\n---\n" 结束；中间每行 "key: value"。
    没有元数据块、或者没有 id，都抛 ValueError。返回 (meta, 正文)。
    """
    if not raw.startswith("---\n"):
        raise ValueError("Missing front matter")
    end = raw.find("\n---\n", 4)
    if end < 0:
        raise ValueError("Unterminated front matter")
    meta = {}
    for line in raw[4:end].splitlines():
        key, sep, value = line.partition(":")
        if not sep:
            raise ValueError("Invalid metadata")
        meta[key.strip()] = value.strip()
    if not meta.get("id"):
        raise ValueError("Missing document id")
    return meta, raw[end + 5 :]


def _split_long(text: str, max_chars: int) -> list[str]:
    """把一节正文切成若干段，每段不超过 max_chars：
    1) 按空行分段，去掉首尾空白和空段；
    2) 单段超长：在 max_chars 以内最后一个“。”之后切（找不到句号就硬切在 max_chars），循环直到不超长；
    3) 相邻的小段用换行拼起来，只要拼完不超过 max_chars。
    不能丢字（测试会把切出来的块拼回去比对）。
    """
    if max_chars < 1:
        raise ValueError("max_chars must be positive")
    pieces = []
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = paragraph.strip()
        while len(paragraph) > max_chars:
            boundary = paragraph.rfind("。", 0, max_chars) + 1
            boundary = boundary or max_chars
            pieces.append(paragraph[:boundary])
            paragraph = paragraph[boundary:]
        if paragraph:
            pieces.append(paragraph)
    out = []
    for piece in pieces:
        if out and len(out[-1]) + 1 + len(piece) <= max_chars:
            out[-1] += "\n" + piece
        else:
            out.append(piece)
    return out


def chunk_doc(raw: str, max_chars: int = 400) -> list[Chunk]:
    """parse_doc → 按 "\n## " 分节（每节第一行是小标题）→ 每节 _split_long → 生成 Chunk。
    chunk_id = f"{id}#{序号}"，序号在整篇文档里从 1 连续编号；
    models 按逗号拆开、去空白、去空串，转成 tuple；category、lang、title 取元数据（lang 默认 zh）。
    """
    meta, body = parse_doc(raw)
    out = []
    sections = re.split(r"(?m)^## ", body)
    for section in sections[1:]:
        heading, _, text = section.partition("\n")
        for piece in _split_long(text, max_chars):
            out.append(
                Chunk(
                    f"{meta['id']}#{len(out) + 1}",
                    meta["id"],
                    meta.get("title", ""),
                    heading.strip(),
                    piece,
                    meta.get("category", ""),
                    tuple(x.strip() for x in meta.get("models", "").split(",") if x.strip()),
                    meta.get("lang", "zh"),
                )
            )
    return out


def load_dir(path: str | Path, max_chars: int = 400) -> list[Chunk]:
    """读目录下全部 .md，按文件名排序，保证每次切出来的 chunk_id 一样。"""
    out: list[Chunk] = []
    for file in sorted(Path(path).glob("*.md")):
        out.extend(chunk_doc(file.read_text(encoding="utf-8"), max_chars))
    return out
