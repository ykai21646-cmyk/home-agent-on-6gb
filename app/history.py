"""把本轮的工具结果压缩后放进会话历史。
如果只存“用户原话 + 最终文本”，代价是下一轮模型不知道上一轮查到了什么：
用户说“那门口那台呢”“刚才那个生效了吗”，模型只能重新 list_devices，或者干脆猜。
全量存工具结果又太贵（list_devices 一次就几百 token，10 轮历史就上万）。

折中：只留下一轮可能用到的“指针”和结论——设备 id 和名字、card_id / operation_id、错误码。
注意相对时间（“3 分钟前”）不能进历史，下一轮它就是错的；要留就留绝对时间 reported_at。
"""

from __future__ import annotations

import json
from typing import Any

MAX_TOOL_CHARS = 800  # 单条工具结果压缩后的上限（json.dumps 后的字符数）


def compact_tool_result(name: str, data: dict[str, Any]) -> dict[str, Any]:
    """规则：
    - 有 "error"：只留 error、message
    - list_devices：devices 里每台只留 device_id、name、room、category、online_state、can_manage
    - get_device_status：留 device_id、name、online_state；values 里每项只留 value、reported_at
    - set_device_property：留 status、card_id、operation_id
    - open_native_page：留 status、page
    - get_operation_status：留 operation_id、status
    - kb_search：仅保留 ref、doc_id、section 和可选 reason；下轮需要原文时重新检索
    - 其他工具：原样
    最后：json.dumps(结果, ensure_ascii=False) 超过 MAX_TOOL_CHARS 时，整条换成
    {"omitted": True, "hint": "结果过长未保存，需要时请重新调用工具"}
    原始 data 里没有的键不要凭空补出来。
    """

    def pick(source: dict[str, Any], keys: tuple[str, ...]) -> dict[str, Any]:
        return {k: source[k] for k in keys if k in source}

    if "error" in data:
        compact = pick(data, ("error", "message"))
    elif name == "list_devices":
        compact = (
            {
                "devices": [
                    pick(d, ("device_id", "name", "room", "category", "online_state", "can_manage"))
                    for d in data["devices"]
                ]
            }
            if "devices" in data
            else {}
        )
    elif name == "get_device_status":
        compact = pick(data, ("device_id", "name", "online_state"))
        if "values" in data:
            compact["values"] = {k: pick(v, ("value", "reported_at")) for k, v in data["values"].items()}
    elif name == "set_device_property":
        compact = pick(data, ("status", "card_id", "operation_id"))
    elif name == "open_native_page":
        compact = pick(data, ("status", "page"))
    elif name == "kb_search":
        compact = pick(data, ("reason",))
        if "results" in data:
            compact["results"] = [pick(row, ("ref", "doc_id", "section")) for row in data["results"]]
    elif name == "get_operation_status":
        compact = pick(data, ("operation_id", "status"))
    else:
        compact = dict(data)
    if len(json.dumps(compact, ensure_ascii=False)) > MAX_TOOL_CHARS:
        return {"omitted": True, "hint": "结果过长未保存，需要时请重新调用工具"}
    return compact
