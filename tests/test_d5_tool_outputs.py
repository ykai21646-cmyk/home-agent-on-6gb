"""工具结果自带“怎么说”，以及用户原话数值校验。"""

import pytest

from tests.d3_support import run_tool
from tests.d4_support import world

pytestmark = pytest.mark.anyio


async def setp(w, ctx=None, **kw):
    return (await run_tool(w.reg, ctx or w.ctx(), "set_device_property", **kw)).data


async def test_set_returns_sentence_to_relay():
    w = world()
    online = await setp(w, device_id="cam_living", property="privacy_mode", value=True)
    assert "确认" in online["say"] and "联网" not in online["say"]
    asleep = await setp(w, device_id="lock_study", property="prompt_volume", value=3)
    assert "下次联网" in asleep["say"] and "3" in asleep["say"]
    for bad in ("已设置", "已完成", "已修改"):
        assert bad not in asleep["say"]
    en = await setp(w, w.ctx(app_id="imou_life"), device_id="lock_study", property="prompt_volume", value=3)
    assert "confirm" in en["say"].lower() and "next connects" in en["say"]


async def test_not_supported_says_there_is_no_alternative():
    w = world()
    r = await setp(w, device_id="lock_study", property="electronic_deadlock", value=True)
    assert r["error"] == "not_supported" and r["alternatives"] == []
    assert "不支持" in r["say"] and "国内K1-W" in r["say"]


async def test_permission_denied_says_who_can_change_it():
    w = world()
    r = await setp(w, device_id="cam_parents", property="privacy_mode", value=False)
    assert r["error"] == "permission_denied" and "主人" in r["say"]


async def test_invalid_value_offers_readable_choices():
    w = world()
    r = await setp(w, device_id="cam_living", property="motion_sensitivity", value=8)
    assert r["error"] == "invalid_value" and r["allowed_range"] == [1, 5] and "1–5" in r["say"]
    r2 = await setp(w, device_id="lock_front", property="loitering_stay_seconds", value=10)
    assert r2["allowed_values"] == [0, 5, 15, 30, 60] and "15" in r2["say"]


async def test_model_cannot_silently_change_users_number():
    w = world()
    r = await setp(w, device_id="cam_living", property="motion_sensitivity", value=5, user_said_value="10")
    assert r["error"] == "value_mismatch" and r["user_said"] == "10" and "10" in r["say"]
    ok = await setp(w, device_id="cam_living", property="motion_sensitivity", value=5, user_said_value="5")
    assert ok["status"] == "awaiting_confirmation"
    words = await setp(w, device_id="cam_door", property="privacy_mode", value=True, user_said_value="打开")
    assert words["status"] == "awaiting_confirmation", "不是数字就不比"
