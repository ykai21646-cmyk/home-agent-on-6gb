"""T1：时间表述交给代码。"""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from app.timefmt import format_time, resolve_tz
from tests.d3_support import run_tool
from tests.d4_support import world

pytestmark = pytest.mark.anyio

SH = ZoneInfo("Asia/Shanghai")
BERLIN = ZoneInfo("Europe/Berlin")


def ts(*args, tz=SH) -> float:
    return datetime(*args, tzinfo=tz).timestamp()


NOW = ts(2027, 1, 15, 16, 0)


@pytest.mark.parametrize(
    "then, zh, en",
    [
        (NOW - 5, "刚刚", "just now"),
        (NOW + 30, "刚刚", "just now"),  # 设备时钟比服务器快：不能出现“-1 分钟前”
        (NOW - 59, "刚刚", "just now"),
        (NOW - 60, "1 分钟前", "1 min ago"),
        (NOW - 59 * 60, "59 分钟前", "59 min ago"),
        (ts(2027, 1, 15, 9, 5), "今天 09:05", "today 09:05"),
        (ts(2027, 1, 14, 23, 50), "昨天 23:50", "yesterday 23:50"),
        (ts(2027, 1, 3, 8, 0), "1月3日 08:00", "Jan 3, 08:00"),
        (ts(2026, 12, 31, 22, 15), "2026年12月31日 22:15", "Dec 31, 2026, 22:15"),
    ],
)
def test_format_rules(then, zh, en):
    assert format_time(then, NOW, "zh", SH) == zh
    assert format_time(then, NOW, "en", SH) == en


def test_calendar_day_is_in_users_timezone():
    # 同一个时刻：上海已经是 1 月 15 日 07:30，柏林还是 1 月 15 日 00:30 → 两边都是“今天”
    # 但上报时间 1 月 14 日 23:00（上海）= 1 月 14 日 16:00（柏林）
    then = ts(2027, 1, 14, 23, 0)
    now = ts(2027, 1, 15, 7, 30)
    assert format_time(then, now, "zh", SH) == "昨天 23:00"
    assert format_time(then, now, "en", BERLIN) == "yesterday 16:00"


def test_dst_handled_by_zoneinfo():
    # 柏林 2027-03-28 02:00 进入夏令时。夏令时后的 10:00 必须显示 10:00，不是 09:00
    then = ts(2027, 3, 28, 10, 0, tz=BERLIN)
    now = ts(2027, 3, 28, 18, 0, tz=BERLIN)
    assert format_time(then, now, "en", BERLIN) == "today 10:00"


def test_resolve_tz_never_raises():
    assert resolve_tz("Europe/Berlin", "cn") == BERLIN
    assert resolve_tz(None, "cn") == SH
    assert resolve_tz("Mars/Olympus", "cn") == SH
    assert resolve_tz("../../etc/passwd", "overseas") == ZoneInfo("UTC")
    assert resolve_tz("", "overseas") == ZoneInfo("UTC")


async def test_device_status_carries_reported_at_text():
    w = world()
    w.clock.t += 3 * 3600  # 设备的数据是 3 小时前上报的
    r = await run_tool(w.reg, w.ctx(), "get_device_status", device_id="lock_study", properties=["battery"])
    battery = r.data["values"]["battery"]
    assert battery["reported_at_text"] == "今天 16:00"  # 上海时间；Clock 起点 = 2027-01-15 16:00
    assert battery["reported_at"].endswith("+00:00"), "机器可读的绝对时间保留，给日志和历史用"


async def test_device_status_uses_client_timezone_and_language():
    w = world()
    w.clock.t += 3 * 3600
    ctx = w.ctx(app_id="imou_life", tz="Europe/Berlin")
    r = await run_tool(w.reg, ctx, "get_device_status", device_id="lock_study", properties=["battery"])
    assert r.data["values"]["battery"]["reported_at_text"] == "today 09:00"
