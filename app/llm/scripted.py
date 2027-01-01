"""按剧本回复的假模型，专门测试工具调用循环。

每次 stream_chat 消耗剧本里的一步：
- str：作为文本回复，finish_reason="stop"
- list[ToolCall]：作为工具调用，finish_reason="tool_calls"
- callable(messages, tools) -> str | list[ToolCall]：根据上下文动态决定
所有调用记录在 self.calls 里，方便断言模型看到了什么。
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass

from .base import ChatMessage, LLMChunk, LLMError, ToolCall, ToolSpec

Step = str | list[ToolCall] | Callable[[list[ChatMessage], list[ToolSpec] | None], "str | list[ToolCall]"]


def call(name: str, call_id: str = "", **arguments) -> ToolCall:
    """测试里快速构造工具调用：call("list_devices")、call("set_device_property", device_id="d1", ...)"""
    return ToolCall(
        id=call_id or f"call_{name}",
        name=name,
        arguments=json.dumps(arguments, ensure_ascii=False),
    )


@dataclass
class Recorded:
    messages: list[ChatMessage]
    tools: list[ToolSpec] | None


class ScriptedGateway:
    model = "scripted"

    def __init__(self, script: list[Step]):
        self.script = list(script)
        self.calls: list[Recorded] = []

    async def stream_chat(
        self, messages: list[ChatMessage], tools: list[ToolSpec] | None = None
    ) -> AsyncIterator[LLMChunk]:
        self.calls.append(Recorded(list(messages), list(tools) if tools else None))
        if not self.script:
            raise LLMError("upstream", "script exhausted")
        step = self.script.pop(0)
        if callable(step):
            step = step(messages, tools)
        if isinstance(step, str):
            for i in range(0, len(step), 4):
                yield LLMChunk(delta=step[i : i + 4])
            yield LLMChunk(
                finish_reason="stop",
                usage={"prompt_tokens": 10, "completion_tokens": len(step)},
            )
        else:
            yield LLMChunk(finish_reason="tool_calls", tool_calls=list(step))
