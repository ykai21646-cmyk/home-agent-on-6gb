"""工具注册表：用 Pydantic 模型定义参数，自动生成给模型看的 JSON Schema，并负责安全执行。

设计要点：
1. 模型生成的参数一律不可信：JSON 可能是坏的、字段可能缺、取值可能越界。全部用 Pydantic 校验。
2. 工具执行永远不抛异常给编排层：任何错误都变成 ToolResult(data={"error": ...})，
   交回给模型，让模型用自然语言告诉用户（或者换个参数重试）。
3. 风险等级写在注册处，不写在 prompt 里：forbidden 的能力根本不注册成可执行的操作。
"""

from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from ..brand import Brand
from ..llm.base import ToolCall, ToolSpec
from ..schemas import Card

log = logging.getLogger("xiaole.tools")

Risk = Literal["read", "write", "high"]


@dataclass
class ToolContext:
    user_id: str
    brand: Brand
    locale: str
    deps: Any  # ToolDeps：cloud、operations 等，由编排层注入
    tz: str | None = None


@dataclass
class ToolResult:
    data: dict  # 交给模型的结果（会被 json.dumps 成 tool 消息）
    card: Card | None = None  # 需要展示给用户的卡片

    @classmethod
    def error(cls, code: str, message: str, **extra: Any) -> ToolResult:
        return cls({"error": code, "message": message, **extra})


Handler = Callable[[BaseModel, ToolContext], Awaitable[ToolResult]]


@dataclass
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    risk: Risk
    handler: Handler


def _clean_schema(schema: Any) -> Any:
    """去掉 Pydantic 生成的 title 等噪音，省 token，也避免部分模型被 title 干扰。"""
    if isinstance(schema, dict):
        return {k: _clean_schema(v) for k, v in schema.items() if k != "title"}
    if isinstance(schema, list):
        return [_clean_schema(v) for v in schema]
    return schema


@dataclass
class ToolRegistry:
    tools: dict[str, Tool] = field(default_factory=dict)

    def register(
        self,
        name: str,
        description: str,
        args_model: type[BaseModel],
        risk: Risk = "read",
    ) -> Callable[[Handler], Handler]:
        def deco(fn: Handler) -> Handler:
            if name in self.tools:
                raise ValueError(f"duplicate tool: {name}")
            self.tools[name] = Tool(name, description, args_model, risk, fn)
            return fn

        return deco

    def specs(self) -> list[ToolSpec]:
        return [
            ToolSpec(t.name, t.description, _clean_schema(t.args_model.model_json_schema()))
            for t in self.tools.values()
        ]

    async def execute(self, call: ToolCall, ctx: ToolContext) -> ToolResult:
        try:
            tool = self.tools.get(call.name)
            if tool is None:
                return ToolResult.error("unknown_tool", "未知工具", available=list(self.tools))
            try:
                arguments = json.loads(call.arguments)
            except (ValueError, TypeError):
                return ToolResult.error("invalid_arguments", "参数必须是合法 JSON 对象")
            if not isinstance(arguments, dict):
                return ToolResult.error("invalid_arguments", "参数必须是 JSON 对象")
            try:
                args = tool.args_model.model_validate(arguments)
            except ValidationError as error:
                return ToolResult.error(
                    "invalid_arguments",
                    "参数校验失败",
                    problems=[
                        {"field": ".".join(map(str, e["loc"])), "reason": e["msg"]}
                        for e in error.errors(include_input=False)
                    ],
                )
            return await tool.handler(args, ctx)
        except Exception:
            log.exception("工具执行失败：tool=%s", call.name)
            return ToolResult.error("tool_failed", "工具执行出错，请稍后再试")
