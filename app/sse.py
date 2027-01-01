"""SSE 编码。规范：https://html.spec.whatwg.org/multipage/server-sent-events.html"""

from __future__ import annotations

import json

from pydantic import BaseModel


def format_sse(frame: BaseModel) -> str:
    """把一帧编码成 SSE 文本。

    输出形如：
        event: delta
        data: {"message_id":"m_1","text":"你好"}
        (空行)
    要求：
    - event 取自 frame.event；data 里不重复 event 字段
    - data 是单行 JSON，中文不转义（ensure_ascii=False），值为 None 的字段省略
    - 以两个换行结尾
    """
    data = frame.model_dump(mode="json", exclude={"event"}, exclude_none=True)
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    return f"event: {frame.event}\ndata: {payload}\n\n"


def format_ping() -> str:
    """SSE 注释行，用于长时间无输出时保持连接（网关/负载均衡会断开空闲连接）。"""
    return ": ping\n\n"
