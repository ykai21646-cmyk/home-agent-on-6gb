"""T3：设备工具。设备来自 seed_demo：
cam_living 客厅摄像头 TP7s 在线 | cam_door 门口摄像头 Cruiser 2 在线
lock_front 入户门锁 LIGHT1-vip 休眠保活 | lock_study 书房门锁 国内K1-W 休眠不保活
cam_parents 爸妈家摄像头（别人分享给 u_dev，只有 video_view 权限）
"""

import pytest

from app.schemas import ConfirmActionCard, DeeplinkCard
from tests.d3_support import count_ops, run_tool, setup

pytestmark = pytest.mark.anyio


async def test_list_devices_marks_shared_and_hides_others():
    reg, ctx, cloud, *_ = setup()
    r = await run_tool(reg, ctx, "list_devices")
    ids = {d["device_id"]: d for d in r.data["devices"]}
    assert set(ids) == {
        "cam_living",
        "cam_door",
        "lock_front",
        "lock_study",
        "cam_parents",
    }
    assert ids["cam_parents"]["shared_to_me"] is True and ids["cam_living"]["shared_to_me"] is False
    assert ids["lock_study"]["online_state"] == "sleep_no_keepalive"


async def test_status_battery_is_readable_and_has_report_time():
    reg, ctx, *_ = setup()
    r = await run_tool(
        reg,
        ctx,
        "get_device_status",
        device_id="lock_front",
        properties=["battery", "door_state"],
    )
    v = r.data["values"]
    # 带标签的列表，模型逐条念，不会漏掉其中一块电池
    assert v["battery"]["value"] == [
        {"label": "摄像机电池", "percent": 62, "charging": False},
        {"label": "门锁电池", "percent": 85, "charging": False},
    ]
    assert v["door_state"]["value"] == "locked"
    assert v["battery"]["reported_at"].startswith("20")
    assert r.data["online_state"] == "sleep_keepalive" and r.data["freshness"]


async def test_status_skips_unsupported_properties():
    reg, ctx, *_ = setup()
    r = await run_tool(reg, ctx, "get_device_status", device_id="lock_study")
    assert "electronic_deadlock" not in r.data["values"] and "battery" in r.data["values"]


async def test_status_unknown_property():
    reg, ctx, *_ = setup()
    r = await run_tool(reg, ctx, "get_device_status", device_id="cam_living", properties=["laser"])
    assert r.data["error"] == "unknown_property" and "privacy_mode" in r.data["available"]


async def test_status_of_someone_elses_device_is_not_found():
    reg, ctx, cloud, *_ = setup()
    from app.devices.mock_cloud import Device, OnlineState

    cloud.add_device(
        Device(
            "cam_x",
            "邻居摄像头",
            "?",
            "TP7s",
            "ipc",
            "u_other",
            OnlineState.ONLINE,
            {"privacy_mode": False},
        )
    )
    r = await run_tool(reg, ctx, "get_device_status", device_id="cam_x")
    assert r.data["error"] == "device_not_found"


async def test_set_creates_card_but_does_not_touch_device():
    reg, ctx, cloud, ops, _ = setup()
    r = await run_tool(
        reg,
        ctx,
        "set_device_property",
        device_id="cam_living",
        property="privacy_mode",
        value=True,
    )
    assert r.data["status"] == "awaiting_confirmation"
    card = r.card
    assert isinstance(card, ConfirmActionCard)
    assert card.card_id == r.data["card_id"] and card.device_name == "客厅摄像头" and card.risk == "write"
    assert card.changes[0].property == "privacy_mode"
    assert (card.changes[0].from_value, card.changes[0].to_value) == (False, True)
    assert card.fallback_text
    assert cloud._devices["cam_living"].properties["privacy_mode"] is False, "确认前不能下发"
    op = ops.get_for_user(card.card_id, "u_dev")
    assert op.props == {"privacy_mode": True} and op.status == "draft"


async def test_set_translates_semantic_value_to_ref():
    reg, ctx, cloud, ops, _ = setup()
    r = await run_tool(
        reg,
        ctx,
        "set_device_property",
        device_id="lock_front",
        property="power_mode",
        value="power_saving",
    )
    op = ops.get_for_user(r.data["card_id"], "u_dev")
    assert op.props == {"106400": 2}
    assert r.card.changes[0].from_value == "auto" and r.card.changes[0].to_value == "power_saving"


async def test_set_no_change():
    reg, ctx, *_ = setup()
    r = await run_tool(
        reg,
        ctx,
        "set_device_property",
        device_id="lock_front",
        property="loitering_alarm",
        value=True,
    )
    assert r.data["status"] == "no_change" and r.card is None


@pytest.mark.parametrize(
    ("device", "prop", "value", "code"),
    [
        ("lock_front", "loitering_stay_seconds", 10, "invalid_value"),
        ("lock_front", "battery", 50, "read_only"),
        ("lock_study", "electronic_deadlock", True, "not_supported"),
        ("cam_parents", "privacy_mode", False, "permission_denied"),
        ("cam_living", "loitering_alarm", True, "unknown_property"),
        ("cam_nope", "privacy_mode", True, "device_not_found"),
    ],
)
async def test_set_rejections(device, prop, value, code):
    reg, ctx, _, ops, _ = setup()
    r = await run_tool(reg, ctx, "set_device_property", device_id=device, property=prop, value=value)
    assert r.data["error"] == code
    assert r.card is None and count_ops(ops) == 0, "被拒绝时不能生成卡片"


async def test_high_risk_and_sleeping_device_notes():
    reg, ctx, *_ = setup()
    r = await run_tool(
        reg,
        ctx,
        "set_device_property",
        device_id="lock_front",
        property="electronic_deadlock",
        value=True,
    )
    assert r.card.risk == "high"
    r2 = await run_tool(
        reg,
        ctx,
        "set_device_property",
        device_id="lock_study",
        property="prompt_volume",
        value=3,
    )
    assert "下次联网" in r2.data["note"]


async def test_english_card_for_imou_life():
    reg, ctx, *_ = setup(app_id="imou_life")
    r = await run_tool(
        reg,
        ctx,
        "set_device_property",
        device_id="cam_living",
        property="privacy_mode",
        value=True,
    )
    assert r.card.changes[0].label == "Privacy mode" and "Privacy mode" in r.card.title


@pytest.mark.parametrize(("app_id", "scheme"), [("lechange", "imou://"), ("imou_life", "imoulife://")])
async def test_native_page_link(app_id, scheme):
    reg, ctx, *_ = setup(app_id=app_id)
    r = await run_tool(reg, ctx, "open_native_page", page="remote_unlock", device_id="lock_front")
    assert isinstance(r.card, DeeplinkCard)
    assert r.card.url == f"{scheme}remote_unlock?device_id=lock_front"


async def test_native_page_rejects_unknown_page():
    reg, ctx, *_ = setup()
    r = await run_tool(reg, ctx, "open_native_page", page="unlock_now")
    assert r.data["error"] == "invalid_arguments"
