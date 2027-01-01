"""知识库相关工具。

两类问题要分开：
- “门锁最多能录几个指纹”——规格，是结构化数据（能力表），用 get_model_capabilities 直接查，答案确定；
- “通道模式是什么”“临时密码能生成几个”——说明性知识，在文档里，用 kb_search 检索。
能结构化查到的就不要去检索：检索可能召回错的文档，结构化查询不会。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from pydantic import BaseModel, Field

from ..devices.mock_cloud import DeviceNotFound
from ..schemas import SourceItem, SourcesCard
from .registry import ToolContext, ToolRegistry, ToolResult

CAPABILITY_KEYS = (
    "key_capacity",
    "face_height_range",
    "storage",
    "power",
    "modes",
    "night_vision",
    "resolution",
)


class KbArgs(BaseModel):
    query: str = Field(min_length=2, max_length=200, description="检索语句。保留型号、数字、功能名等关键词")
    device_id: str | None = Field(
        default=None, description="问题针对用户的某台设备时传它的 device_id，结果会按该型号过滤"
    )


class CapabilityArgs(BaseModel):
    device_id: str = Field(description="用户设备清单里的 device_id，照抄")


def _zh(ctx: ToolContext) -> bool:
    return ctx.locale.lower().startswith("zh")


@dataclass
class KbFound:
    results: list[dict]
    card: SourcesCard | None = None
    source_lang: str | None = None


async def search_kb(
    ctx: ToolContext, query: str, category: str | None = None, model: str | None = None
) -> KbFound:
    """检索 + 阈值判断 + 来源卡片。kb_search 工具和每轮的预检索共用这一份，两边口径才一致。"""
    kb = ctx.deps.kb
    zh = _zh(ctx)
    hits = await kb.search(query, lang="zh" if zh else "en", category=category, model=model, top_k=3)
    relevant = bool(hits) and max(h.cosine for h in hits) >= kb.min_score
    fallback = False
    if not relevant and not zh:
        hits = await kb.search(query, category=category, model=model, top_k=3)
        relevant = bool(hits) and max(h.cosine for h in hits) >= kb.min_score
        fallback = relevant
    if not relevant:
        return KbFound([])
    results = [
        {
            "ref": ref,
            "doc_id": h.chunk.doc_id,
            "title": h.chunk.title,
            "section": h.chunk.section,
            "text": h.chunk.text,
        }
        for ref, h in enumerate(hits, 1)
    ]
    items = [
        SourceItem(**{key: row[key] for key in ("ref", "doc_id", "title", "section")}) for row in results
    ]
    card = SourcesCard(
        card_id=f"c_{uuid.uuid4().hex[:12]}",
        title="参考资料" if zh else "Sources",
        items=items,
        fallback_text="\n".join(f"[{item.ref}] {item.title}｜{item.section}" for item in items),
    )
    return KbFound(results, card, "zh" if fallback else None)


def register_kb_tools(reg: ToolRegistry) -> ToolRegistry:
    @reg.register(
        "kb_search",
        "查乐橙帮助中心知识库：功能说明、使用方法、报警含义、服务收费等。"
        "只能根据返回的 results 回答，句末用 [1] [2] 标注来源；results 为空就说没查到，不要凭印象回答。"
        "设备当前状态用 get_device_status，型号规格（能录几个指纹等）用 get_model_capabilities。",
        KbArgs,
    )
    async def kb_search(args: KbArgs, ctx: ToolContext) -> ToolResult:
        """1. ctx.deps.kb 为 None → error kb_unavailable；
        2. 给了 device_id：取设备（DeviceNotFound → error device_not_found），用它的 model、category 过滤；
        3. lang：中文 locale 用 "zh"，否则 "en"；kb.search(..., top_k=3)；
        4. “相关”= 有结果且最高 cosine ≥ kb.min_score。英文没查到相关结果时去掉 lang 再查一次，
           结果里加 "source_lang": "zh"（让模型知道资料是中文的）；
        5. 仍不相关 → {"results": [], "reason": "no_relevant_docs", "say": "..."}，不出卡片；
        6. 否则 results = [{"ref": 1.., "doc_id", "title", "section", "text"}]，
           再生成 SourcesCard（items 和 results 的 ref 一一对应，fallback_text 以 "[1]" 开头）。
        """
        if ctx.deps.kb is None:
            return ToolResult.error("kb_unavailable", "Knowledge base unavailable")
        model = category = None
        if args.device_id is not None:
            try:
                device = await ctx.deps.cloud.get_device(ctx.user_id, args.device_id)
            except DeviceNotFound:
                return ToolResult.error("device_not_found", "设备不存在或无权访问")
            model, category = device.model, device.category
        found = await search_kb(ctx, args.query, category=category, model=model)
        if not found.results:
            say = (
                "帮助中心没有查到相关资料，无法根据资料回答。"
                if _zh(ctx)
                else "I couldn't find relevant help-center documentation to answer this."
            )
            return ToolResult({"results": [], "reason": "no_relevant_docs", "say": say})
        data: dict = {"results": found.results}
        if found.source_lang:
            data["source_lang"] = found.source_lang
        return ToolResult(data, found.card)

    @reg.register(
        "get_model_capabilities",
        "查某台设备型号的规格：能录几个指纹/人脸/密码、人脸身高范围、存储方式、供电等。答案以这里为准。",
        CapabilityArgs,
    )
    async def get_model_capabilities(args: CapabilityArgs, ctx: ToolContext) -> ToolResult:
        """从 ctx.deps.cloud.capabilities[设备型号] 取结构化规格：
        device_id、model、category、online_model；CAPABILITY_KEYS 里存在的键原样带上；
        supported = features 里值恰好为 True 的键名（排序）。
        设备不存在/无权 → device_not_found；能力表里没有该型号 → unknown_model。
        """
        try:
            device = await ctx.deps.cloud.get_device(ctx.user_id, args.device_id)
        except DeviceNotFound:
            return ToolResult.error("device_not_found", "设备不存在或无权访问")
        capabilities = ctx.deps.cloud.capabilities.get(device.model)
        if capabilities is None:
            return ToolResult.error("unknown_model", "没有该型号的规格资料")
        data = {
            "device_id": device.device_id,
            "model": device.model,
            "category": device.category,
            "online_model": capabilities.get("online_model"),
            "supported": sorted(k for k, v in capabilities.get("features", {}).items() if v is True),
        }
        features = capabilities.get("features", {})
        data.update({key: features[key] for key in CAPABILITY_KEYS if key in features})
        return ToolResult(data)

    return reg
