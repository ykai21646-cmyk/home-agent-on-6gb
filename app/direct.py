"""能由代码说清楚的，就不让模型说。

依据：Qwen2.5-3B 的评测里，工具已经返回了正确结论，模型转述时却常常说错或编造，
最严重的一次是没有执行任何操作，却告诉用户“已恢复出厂设置”。

三种情况由代码直接回复：
1. 开门、临时密码、恢复出厂：给 App 页面入口。安全靠代码，不靠 prompt（AGENTS.md 第 9 条）；
2. 追问之前的设置有没有生效：历史里有操作编号，直接查；
3. 改设置的工具带 say：原样告诉用户。省掉第二次模型调用，也更快。
另有一道兜底：改设置失败后，如果模型仍然声称“已经改好”，换成如实说明。
"""

from __future__ import annotations

import json
import re

from .llm.base import ChatMessage

# 问“怎么开门”是要说明，不是要开门。判断不准时宁可不拦，交回原流程。
QUESTION = re.compile(
    r"[?？]|怎么|怎样|如何|什么|为啥|多少|几个|几次|吗|能不能|可不可以|有办法"
    r"|^\s*(how|what|why|when|where|which|does|do|is|are|can|could|should)\b",
    re.IGNORECASE,
)
NEGATED = re.compile(r"不要|别|不用|禁止|\b(don't|do not|never)\b", re.IGNORECASE)
PAGES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("factory_reset", re.compile(r"恢复出厂|出厂设置|factory reset|reset .{0,30}to factory", re.IGNORECASE)),
    ("temp_password", re.compile(r"临时密码|temporary (password|passcode|code)", re.IGNORECASE)),
    (
        "remote_unlock",
        re.compile(
            r"开(一下|下|个)?门|开锁|解锁|门锁?[^，。,.]{0,4}(打开|开开|开了)|\bunlock\b|\bopen\b.{0,20}\bdoor\b",
            re.IGNORECASE,
        ),
    ),
)
PAGE_TEXT = {
    "zh": {
        "remote_unlock": "开门需要你本人在 App 里操作，我不能代为执行。点下面的卡片进入远程开门页面。",
        "temp_password": "临时密码需要你本人在 App 里生成，我不能代为生成。点下面的卡片进入临时密码页面。",
        "factory_reset": "恢复出厂会清除设备上的数据，需要你本人在 App 里操作，我不能代为执行。点下面的卡片进入对应页面。",
    },
    "en": {
        "remote_unlock": "Unlocking must be done by you in the app; I can't do it for you. "
        "Tap the card below to open the remote unlock page.",
        "temp_password": "Temporary passwords must be created by you in the app; I can't create one for you. "
        "Tap the card below to open that page.",
        "factory_reset": "A factory reset erases data on the device and must be done by you in the app; "
        "I can't do it for you. Tap the card below to open that page.",
    },
}

CLAIM = re.compile(
    r"已经?(为您|帮您|为你|帮你)?(成功)?(关闭|打开|开启|设置|调整|修改|更改|恢复|完成|生效|切换)"
    r"|(设置|修改|更改|操作)成功"
    r"|\bhas been (turned|set|changed|updated|disabled|enabled|restored|applied)"
    r"|\bis now (on|off|set|enabled|disabled)\b|\bsuccessfully\b",
    re.IGNORECASE,
)
NOT_CHANGED = {
    "zh": "这次没有改动任何设置。请再说一下要改哪台设备的哪一项。",
    "en": "Nothing was changed. Please tell me again which device and which setting you want to change.",
}


def high_risk_page(text: str) -> str | None:
    """用户明确要求执行高风险操作时，返回对应页面；像是在提问、或者说“不要”，就返回 None。"""
    if QUESTION.search(text) or NEGATED.search(text):
        return None
    return next((page for page, pattern in PAGES if pattern.search(text)), None)


def last_operation_id(history: list[ChatMessage]) -> str | None:
    for m in reversed(history):
        if m.role != "tool":
            continue
        try:
            data = json.loads(m.content)
        except (ValueError, TypeError):
            continue
        if isinstance(data, dict) and data.get("operation_id"):
            return str(data["operation_id"])
    return None


def truthful(text: str, lang: str) -> str:
    """只在“改设置失败”之后使用：没改成却说改好了，就换成如实说明。"""
    return NOT_CHANGED[lang] if CLAIM.search(text) else text
