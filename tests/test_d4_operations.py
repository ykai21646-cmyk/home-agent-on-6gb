"""T2：写操作持久化 + 多实例下只下发一次 + pending_wake 超时。"""

import asyncio

import pytest

from app.devices.mock_cloud import SetResult
from tests.d3_support import run_tool
from tests.d4_support import USER, world

pytestmark = pytest.mark.anyio


async def card(w, device="lock_study", prop="prompt_volume", value=3, app_id="lechange"):
    r = await run_tool(
        w.reg, w.ctx(app_id), "set_device_property", device_id=device, property=prop, value=value
    )
    assert r.data["status"] == "awaiting_confirmation", r.data
    return r.data


async def test_set_result_has_operation_id_and_summary():
    w = world()
    data = await card(w)
    op = w.ops.get_by_id(data["operation_id"], USER)
    assert op.card_id == data["card_id"]
    assert op.app_id == "lechange"
    assert "书房门锁" in op.summary and "3" in op.summary


async def test_pending_operation_survives_restart(tmp_path):
    path = str(tmp_path / "x.db")
    w = world(path)
    data = await card(w)
    r = await w.ops.handle_action(data["card_id"], USER, "confirm", "key-00000001", w.cloud)
    assert r.status == "pending_wake"

    after_restart = w.replica(path)
    assert after_restart.status_of(r.operation_id, USER, w.cloud).status == "pending_wake"
    w.cloud.wake("lock_study")
    assert after_restart.status_of(r.operation_id, USER, w.cloud).status == "verified"


async def test_idempotency_record_survives_restart(tmp_path):
    path = str(tmp_path / "x.db")
    w = world(path)
    data = await card(w, device="cam_living", prop="privacy_mode", value=True)
    r1 = await w.ops.handle_action(data["card_id"], USER, "confirm", "key-00000001", w.cloud)
    n = w.cloud.latest_seq()
    r2 = await w.replica(path).handle_action(data["card_id"], USER, "confirm", "key-00000001", w.cloud)
    assert r1 == r2 and w.cloud.latest_seq() == n


async def test_two_replicas_dispatch_once(tmp_path, monkeypatch):
    """两台实例共用一个库：A 正在下发时，B 收到同一张卡的确认（换了 key）。"""
    path = str(tmp_path / "x.db")
    w = world(path)
    a, b = w.ops, w.replica(path)
    data = await card(w, device="cam_living", prop="privacy_mode", value=True)
    started, release = asyncio.Event(), asyncio.Event()
    original, count = w.cloud.set_properties, 0

    async def slow(user, device, props) -> SetResult:
        nonlocal count
        count += 1
        started.set()
        await release.wait()
        return await original(user, device, props)

    monkeypatch.setattr(w.cloud, "set_properties", slow)
    first = asyncio.create_task(a.handle_action(data["card_id"], USER, "confirm", "key-a-000001", w.cloud))
    await started.wait()
    rb = await b.handle_action(data["card_id"], USER, "confirm", "key-b-000001", w.cloud)
    assert rb.status == "processing", "B 抢不到 draft → dispatched，只报告进度，不能下发"
    release.set()
    ra = await first
    assert count == 1 and ra.status == "verified"
    again = await b.handle_action(data["card_id"], USER, "confirm", "key-b-000001", w.cloud)
    assert again.status == "verified", "processing 不是这次请求的结果，不能被当成幂等结果缓存"


async def test_other_user_still_404_after_restart(tmp_path):
    from app.operations import OperationNotFound

    path = str(tmp_path / "x.db")
    w = world(path)
    data = await card(w)
    with pytest.raises(OperationNotFound):
        await w.replica(path).handle_action(data["card_id"], "u_attacker", "confirm", "key-00000001", w.cloud)


async def test_pending_wake_expires_after_ttl_and_never_applies_late():
    w = world(pending_ttl_s=3600)
    data = await card(w)
    r = await w.ops.handle_action(data["card_id"], USER, "confirm", "key-00000001", w.cloud)
    w.clock.t += 3599
    assert await w.ops.sweep(w.cloud) == 0
    w.clock.t += 2
    assert await w.ops.sweep(w.cloud) == 1
    resp = w.ops.status_of(r.operation_id, USER, w.cloud)
    assert resp.status == "expired" and "不会生效" in resp.message  # 平台确认撤销后才这么说


async def test_verified_wins_if_device_reported_before_sweep():
    w = world(pending_ttl_s=3600)
    data = await card(w)
    r = await w.ops.handle_action(data["card_id"], USER, "confirm", "key-00000001", w.cloud)
    w.clock.t += 3000
    w.cloud.wake("lock_study")
    w.clock.t += 3000
    await w.ops.sweep(w.cloud)
    assert w.ops.status_of(r.operation_id, USER, w.cloud).status == "verified"


async def test_transitions_are_compare_and_set():
    w = world()
    data = await card(w)
    op_id = data["operation_id"]
    assert w.ops.repo.transition(op_id, ["draft"], "cancelled", w.clock())
    assert not w.ops.repo.transition(op_id, ["draft"], "dispatched", w.clock()), "已经不是 draft 了"
    assert w.ops.repo.get(op_id).status == "cancelled"
