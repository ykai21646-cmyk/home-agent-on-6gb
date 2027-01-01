"""一轮对话的工具循环编排，确认后的设备下发由 action 接口处理。"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from typing import Any

from .answerable import KNOWLEDGE_INTENTS, REFUSAL, is_follow_up, unanswerable
from .brand import get_brand
from .device_context import device_context
from .direct import PAGE_TEXT, high_risk_page, last_operation_id, truthful
from .history import compact_tool_result
from .intent import DEVICE_INTENTS, route
from .kb_context import kb_context
from .llm.base import ChatMessage, LLMError, LLMGateway, ToolCall
from .schemas import CardFrame, ChatRequest, DeltaFrame, DoneFrame, ErrorFrame, Frame, StatusFrame, Usage
from .session import InMemorySessionStore
from .store.sessions import SqliteSessionStore
from .tools.registry import ToolContext, ToolRegistry

MAX_TOOL_STEPS = 4

log = logging.getLogger("xiaole.agent")

ERROR_TEXT = {
    "zh": {
        "rate_limited": "现在找我的人有点多，请稍后再试。",
        "timeout": "我想得有点久，请再问我一次。",
        "default": "我暂时出了点问题，请稍后再试。",
    },
    "en": {
        "rate_limited": "I'm a bit busy right now. Please try again shortly.",
        "timeout": "That took too long. Please ask me again.",
        "default": "Something went wrong on my side. Please try again later.",
    },
}


def _lang(locale: str) -> str:
    return "zh" if locale.lower().startswith("zh") else "en"


def new_message_id() -> str:
    return f"m_{uuid.uuid4().hex[:12]}"


async def run_turn(
    req: ChatRequest,
    user_id: str,
    gateway: LLMGateway,
    store: InMemorySessionStore | SqliteSessionStore,
    tools: ToolRegistry | None = None,
    deps: Any = None,
) -> AsyncIterator[Frame]:
    """产出一轮回复的全部帧：status → (delta | calling_tool | card)* → [error] → done。

    约定：
    - 任何异常都不能让流中断在半路，必须以 done 帧结束（finish_reason=error）。
    - 只有成功的轮次写入会话历史。
    """
    message_id = new_message_id()
    lang = _lang(req.client.locale or "zh")
    try:
        brand = get_brand(req.client.app_id)
        locale = req.client.locale or brand.default_locale
        lang = _lang(locale)
        session = store.get_or_create(req.session_id, user_id, req.client.app_id)
        yield StatusFrame(message_id=message_id, session_id=session.id)
        ctx = ToolContext(user_id, brand, locale, deps, tz=req.client.tz)
        devices = (
            await device_context(ctx)
            if tools is not None and getattr(deps, "device_context", False)
            else None
        )
        history = store.history(session)
        knowledge, intent, no_answer = None, None, False
        direct = tools is not None and getattr(deps, "direct_reply", False)
        if tools is not None and getattr(deps, "kb_prefetch", False):
            previous = next((m.content for m in reversed(history) if m.role == "user"), None)
            # 两件事互不依赖，同时做，只等较慢的那个
            knowledge, intent = await asyncio.gather(
                kb_context(ctx, req.text),
                route(getattr(deps, "router", None), req.text, previous),
            )
            if intent in DEVICE_INTENTS:
                knowledge = None  # 不给资料，但 kb_search 工具会留着，判断错了模型还能自己查
            elif knowledge and intent in KNOWLEDGE_INTENTS and not is_follow_up(req.text, bool(history)):
                no_answer = await unanswerable(
                    getattr(deps, "checker", None), ctx, req.text, knowledge.references
                )
        if direct:
            planned = None
            if intent == "high_risk" and (page := high_risk_page(req.text)):
                planned = ("open_native_page", {"page": page})
            elif intent == "progress" and (operation_id := last_operation_id(history)):
                planned = ("get_operation_status", {"operation_id": operation_id})
            if planned:
                name, arguments = planned
                call = ToolCall(f"code_{uuid.uuid4().hex[:12]}", name, json.dumps(arguments))
                result = await tools.execute(call, ctx)
                if "error" not in result.data:  # 出错就当没有这条捷径，交给模型走原流程
                    if result.card is not None:
                        yield CardFrame(message_id=message_id, card=result.card)
                        text = PAGE_TEXT[lang][arguments["page"]]
                    else:
                        text = f"{result.data['summary']}{'：' if lang == 'zh' else ': '}{result.data['message']}"
                    yield DeltaFrame(message_id=message_id, text=text)
                    done = DoneFrame(message_id=message_id, finish_reason="stop")
                    trace = [
                        ChatMessage("assistant", "", tool_calls=[call]),
                        ChatMessage.tool_result(call.id, compact_tool_result(name, result.data)),
                    ]
                    store.append_turn(session, req.text, text, trace=trace)
                    yield done
                    return
        messages = [
            ChatMessage("system", brand.system_prompt(locale=locale, tz=req.client.tz)),
            *([devices] if devices else []),
            *history,
            *([knowledge.message] if knowledge else []),
            ChatMessage("user", req.text),
        ]
        trace: list[ChatMessage] = []
        finish_reason = "stop"
        usage = None
        specs = tools.specs() if tools is not None else None
        if knowledge and specs is not None:
            # 已经查过了：不再提供 kb_search，省 token，也避免两套 [1] 编号对不上
            # 资料和规格里都没有答案时，规格工具也收起来：查了也没有，只会诱导模型编
            hidden = {"kb_search", "get_model_capabilities"} if no_answer else {"kb_search"}
            specs = [s for s in specs if s.name not in hidden]
        write_failed = False  # 改设置失败过：之后的话先攒着，检查完再发
        for step in range(MAX_TOOL_STEPS + 1):
            pieces: list[str] = []
            calls: list[ToolCall] = []
            round_usage = None
            offered = specs if step < MAX_TOOL_STEPS else None
            stream = (
                gateway.stream_chat(messages, tools=offered)
                if tools is not None
                else gateway.stream_chat(messages)
            )
            async for chunk in stream:
                if chunk.delta and no_answer and step == 0:
                    # 模型选择开口回答，而资料里没有答案：停掉它，换成固定说法。
                    # 如果它是去调工具（意图判断错了，其实要操作设备），则不受影响。
                    await stream.aclose()
                    pieces, finish_reason = [REFUSAL[lang]], "stop"
                    yield DeltaFrame(message_id=message_id, text=pieces[0])
                    break
                if chunk.delta:
                    pieces.append(chunk.delta)
                    if not write_failed:
                        yield DeltaFrame(message_id=message_id, text=chunk.delta)
                if chunk.tool_calls:
                    calls.extend(chunk.tool_calls)
                if chunk.finish_reason is not None:
                    if chunk.finish_reason not in ("stop", "length", "tool_calls"):
                        log.warning(
                            "Unsupported finish reason: message_id=%s finish_reason=%s; using stop",
                            message_id,
                            chunk.finish_reason,
                        )
                        finish_reason = "stop"
                    else:
                        finish_reason = chunk.finish_reason if chunk.finish_reason != "tool_calls" else "stop"
                    if chunk.finish_reason == "tool_calls" and tools is None:
                        log.warning(
                            "Unsupported finish reason: message_id=%s finish_reason=tool_calls; using stop",
                            message_id,
                        )
                if chunk.usage is not None:
                    round_usage = Usage.model_validate(chunk.usage)
            if round_usage is not None:
                if usage is None:
                    usage = Usage()
                usage.prompt_tokens += round_usage.prompt_tokens
                usage.completion_tokens += round_usage.completion_tokens
            if not calls or tools is None:
                if write_failed:
                    pieces = [truthful("".join(pieces), lang)]
                    yield DeltaFrame(message_id=message_id, text=pieces[0])
                break
            if offered is None:
                raise LLMError("upstream", "Tool step limit exceeded")
            assistant = ChatMessage("assistant", "".join(pieces), tool_calls=calls)
            messages.append(assistant)
            trace.append(assistant)
            yield StatusFrame(message_id=message_id, session_id=session.id, stage="calling_tool")
            says: list[str] = []
            for call in calls:
                result = await tools.execute(call, ctx)
                if direct and call.name == "set_device_property":
                    if result.data.get("say"):
                        says.append(result.data["say"])
                    elif "error" in result.data:
                        write_failed = True
                if result.card is not None:
                    yield CardFrame(message_id=message_id, card=result.card)
                messages.append(ChatMessage.tool_result(call.id, result.data))
                trace.append(ChatMessage.tool_result(call.id, compact_tool_result(call.name, result.data)))
            if says and len(says) == len(calls):
                # 每个调用都有现成的准确说法：直接用，不再让模型转述一遍
                said = "\n".join(dict.fromkeys(says))
                lead = "\n" if pieces and not write_failed else ""
                yield DeltaFrame(message_id=message_id, text=lead + said)
                pieces = [said] if write_failed else [*pieces, lead + said]
                break
        if knowledge and (card := knowledge.cited_card("".join(pieces))) is not None:
            yield CardFrame(message_id=message_id, card=card)
        done = DoneFrame(message_id=message_id, finish_reason=finish_reason, usage=usage)
        store.append_turn(session, req.text, "".join(pieces), trace=trace)
    except Exception as error:
        code = error.code if isinstance(error, LLMError) else "internal"
        if isinstance(error, LLMError):
            # 上游异常正文可能带有用户输入，仅保留稳定错误码。
            log.warning("Turn failed: message_id=%s code=%s", message_id, code)
        else:
            # 内部代码异常需要堆栈，以便定位实际失败的位置。
            log.exception("Turn failed: message_id=%s code=%s", message_id, code)
        texts = ERROR_TEXT[lang]
        yield ErrorFrame(message_id=message_id, code=code, message=texts.get(code, texts["default"]))
        yield DoneFrame(message_id=message_id, finish_reason="error")
        return
    yield done
