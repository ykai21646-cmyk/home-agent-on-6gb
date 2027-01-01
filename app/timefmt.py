"""把时间戳变成用户看得懂的说法：“3 分钟前”“昨天 14:05”。
为什么在代码里做而不是让模型做：
- 模型做时区换算和“几分钟前”的减法经常出错，而且每次都要在 prompt 里教一遍；
- 代码做是确定性的，可以写测试；模型只需要原样转述 reported_at_text。

时区：优先用客户端传的 client.tz（IANA 名，如 Asia/Shanghai、Europe/Berlin），
没传或不合法时用品牌区域的默认时区。夏令时由 zoneinfo 处理，不要自己加减固定小时数。

⚠️ Windows 没有系统时区库，ZoneInfo("Asia/Shanghai") 会直接报 ZoneInfoNotFoundError。
需要在 pyproject.toml 的依赖里加 `tzdata; sys_platform == "win32"`。
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DEFAULT_TZ = {"cn": "Asia/Shanghai", "overseas": "UTC"}
MONTHS_EN = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def resolve_tz(name: str | None, region: str = "cn") -> ZoneInfo:
    """返回可用的时区；name 为空或不合法时退回 DEFAULT_TZ[region]（找不到 region 用 UTC），绝不抛异常。

    提示：不合法的名字可能抛 ZoneInfoNotFoundError，也可能抛 ValueError（比如带 ../ 的路径）。
    """
    if name:
        try:
            return ZoneInfo(name)
        except (ZoneInfoNotFoundError, ValueError):
            pass
    return ZoneInfo(DEFAULT_TZ.get(region, "UTC"))


def format_time(ts: float, now: float, lang: str, tz: ZoneInfo) -> str:
    """规则（lang 为 zh / en）：
    - 不到 60 秒（含时钟偏差导致的未来时间）：刚刚 / just now
    - 不到 60 分钟：N 分钟前 / N min ago
    - 同一天（按用户时区的日历日）：今天 14:05 / today 14:05
    - 前一天：昨天 14:05 / yesterday 14:05
    - 同一年：10月5日 14:05 / Oct 5, 14:05
    - 更早：2025年10月5日 14:05 / Oct 5, 2025, 14:05
    月份英文缩写用 MONTHS_EN，不要用 strftime("%b")——它跟着系统 locale 走，中文 Windows 上会出“10月”。
    """
    elapsed = max(0, now - ts)
    if elapsed < 60:
        return "刚刚" if lang == "zh" else "just now"
    if elapsed < 3600:
        minutes = int(elapsed // 60)
        return f"{minutes} 分钟前" if lang == "zh" else f"{minutes} min ago"
    then, today = datetime.fromtimestamp(ts, tz), datetime.fromtimestamp(now, tz)
    hm = then.strftime("%H:%M")
    if then.date() == today.date():
        return f"今天 {hm}" if lang == "zh" else f"today {hm}"
    if then.date() == today.date() - timedelta(days=1):
        return f"昨天 {hm}" if lang == "zh" else f"yesterday {hm}"
    if lang == "zh":
        prefix = f"{then.year}年" if then.year != today.year else ""
        return f"{prefix}{then.month}月{then.day}日 {hm}"
    year = f", {then.year}" if then.year != today.year else ""
    return f"{MONTHS_EN[then.month - 1]} {then.day}{year}, {hm}"
