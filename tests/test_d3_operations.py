"""T5：确认卡片 → 下发 → 核验的状态机。"""

import pytest

from app.operations import OperationNotFound
from tests.d3_support import USER, run_tool, setup

pytestmark = pytest.mark.anyio


async def make_card(device="cam_living", prop="privacy_mode", value=True, **kw):
    reg, ctx, cloud, ops, clock = setup(**kw)
    r = await run_tool(reg, ctx, "set_device_property", device_id=device, property=prop, value=value)
    return r.data["card_id"], cloud, ops, clock


async def test_confirm_online_device_is_verified():
    card_id, cloud, ops, _ = await make_card()
    resp = await ops.handle_action(card_id, USER, "confirm", "key-00000001", cloud)
    assert resp.status == "verified" and resp.operation_id and "已完成" in resp.message
    assert cloud._devices["cam_living"].properties["privacy_mode"] is True


async def test_same_idempotency_key_does_not_dispatch_twice():
    card_id, cloud, ops, _ = await make_card()
    r1 = await ops.handle_action(card_id, USER, "confirm", "key-00000001", cloud)
    n = cloud.latest_seq()
    r2 = await ops.handle_action(card_id, USER, "confirm", "key-00000001", cloud)
    assert r1 == r2 and cloud.latest_seq() == n


async def test_second_click_with_new_key_returns_state_without_redispatch():
    card_id, cloud, ops, _ = await make_card()
    await ops.handle_action(card_id, USER, "confirm", "key-00000001", cloud)
    n = cloud.latest_seq()
    r = await ops.handle_action(card_id, USER, "confirm", "key-00000002", cloud)
    assert r.status == "verified" and cloud.latest_seq() == n


async def test_other_user_cannot_use_card():
    card_id, cloud, ops, _ = await make_card()
    with pytest.raises(OperationNotFound):
        await ops.handle_action(card_id, "u_attacker", "confirm", "key-00000001", cloud)
    assert cloud._devices["cam_living"].properties["privacy_mode"] is False


async def test_cancel_changes_nothing():
    card_id, cloud, ops, _ = await make_card()
    r = await ops.handle_action(card_id, USER, "cancel", "key-00000001", cloud)
    assert r.status == "cancelled"
    assert cloud._devices["cam_living"].properties["privacy_mode"] is False
    r2 = await ops.handle_action(card_id, USER, "confirm", "key-00000002", cloud)
    assert r2.status == "cancelled", "取消后不能再确认"


async def test_expired_card():
    card_id, cloud, ops, clock = await make_card()
    clock.t += 301
    r = await ops.handle_action(card_id, USER, "confirm", "key-00000001", cloud)
    assert r.status == "expired"
    assert cloud._devices["cam_living"].properties["privacy_mode"] is False


async def test_sleeping_lock_goes_pending_then_verified_after_wake():
    card_id, cloud, ops, _ = await make_card("lock_study", "prompt_volume", 3)
    r = await ops.handle_action(card_id, USER, "confirm", "key-00000001", cloud)
    assert r.status == "pending_wake" and "下次联网" in r.message
    assert ops.status_of(r.operation_id, USER, cloud).status == "pending_wake"
    cloud.wake("lock_study")
    assert ops.status_of(r.operation_id, USER, cloud).status == "verified"


async def test_keepalive_lock_is_applied_immediately():
    card_id, cloud, ops, _ = await make_card("lock_front", "loitering_stay_seconds", 5)
    r = await ops.handle_action(card_id, USER, "confirm", "key-00000001", cloud)
    assert r.status == "verified"
    assert cloud._devices["lock_front"].properties["1002"] == 5


async def test_english_messages():
    card_id, cloud, ops, _ = await make_card(app_id="imou_life")
    r = await ops.handle_action(card_id, USER, "confirm", "key-00000001", cloud)
    assert r.message == "Done."


async def test_status_of_other_users_operation_hidden():
    card_id, cloud, ops, _ = await make_card()
    r = await ops.handle_action(card_id, USER, "confirm", "key-00000001", cloud)
    with pytest.raises(OperationNotFound):
        ops.status_of(r.operation_id, "u_attacker", cloud)
