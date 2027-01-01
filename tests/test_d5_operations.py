"""T1：超时先问平台撤销；状态变化和通知记录同一个事务。"""

import pytest

from app.notify import NotificationCenter
from app.operations import OperationStore
from app.store.db import connect
from tests.d3_support import run_tool
from tests.d4_support import USER, world

pytestmark = pytest.mark.anyio
TTL = 3600


async def pending(w, value=3):
    r = await run_tool(
        w.reg, w.ctx(), "set_device_property", device_id="lock_study", property="prompt_volume", value=value
    )
    resp = await w.ops.handle_action(r.data["card_id"], USER, "confirm", f"key-{value}-0000", w.cloud)
    assert resp.status == "pending_wake"
    return resp.operation_id


def kinds(w):
    return [n.kind for n in w.center.list_for_user(USER).items]


async def test_sweep_cancels_queued_command_and_says_it_will_not_apply():
    w = world(pending_ttl_s=TTL)
    op_id = await pending(w)
    w.clock.t += TTL + 1
    assert await w.ops.sweep(w.cloud) == 1
    resp = w.ops.status_of(op_id, USER, w.cloud)
    assert resp.status == "expired" and "不会生效" in resp.message
    assert kinds(w) == ["operation_expired"]
    w.cloud.wake("lock_study")
    assert w.cloud._devices["lock_study"].properties["108100"] == 1, "平台撤销了，设备联网也不会执行"


async def test_platform_says_applied_means_verified():
    w = world(pending_ttl_s=TTL)
    op_id = await pending(w)
    w.cloud._listeners.clear()  # 模拟上报消息丢了：我们没收到设备执行的上报
    w.cloud.wake("lock_study")
    await w.cloud.set_properties(USER, "lock_study", {"108100": 1})  # 之后又被改回去，上报里也看不出来
    w.clock.t += TTL + 1
    assert await w.ops.sweep(w.cloud) == 1
    assert w.ops.get_by_id(op_id, USER).status == "verified", "平台说执行过了，就是生效过"
    assert kinds(w) == ["operation_verified"]


async def test_platform_lost_the_command_means_unconfirmed():
    w = world(pending_ttl_s=TTL)
    op_id = await pending(w)
    w.cloud._devices["lock_study"].pending.clear()  # 例如设备复位，平台队列被清空
    w.clock.t += TTL + 1
    await w.ops.sweep(w.cloud)
    resp = w.ops.status_of(op_id, USER, w.cloud)
    assert resp.status == "expired" and "无法确认" in resp.message
    [n] = w.center.list_for_user(USER).items
    assert n.kind == "operation_unconfirmed" and "无法确认" in n.body


async def test_cancel_api_failure_keeps_waiting_and_says_nothing():
    w = world(pending_ttl_s=TTL)
    op_id = await pending(w)
    w.clock.t += TTL + 1
    w.cloud.fail_cancel = True
    assert await w.ops.sweep(w.cloud) == 0
    assert w.ops.get_by_id(op_id, USER).status == "pending_wake" and kinds(w) == []
    w.cloud.fail_cancel = False
    assert await w.ops.sweep(w.cloud) == 1
    assert kinds(w) == ["operation_expired"]


async def test_refresh_alone_never_expires():
    w = world(pending_ttl_s=TTL)
    op_id = await pending(w)
    w.clock.t += TTL * 10
    assert w.ops.status_of(op_id, USER, w.cloud).status == "pending_wake", "没问过平台，不能下结论"


async def test_state_and_notification_commit_together():
    w = world()
    op_id = await pending(w)
    original = w.center.record
    w.center.record = lambda op, kind: (_ for _ in ()).throw(RuntimeError("disk full"))
    w.cloud.wake("lock_study")  # watcher 核验时记通知失败
    assert w.ops.get_by_id(op_id, USER).status == "pending_wake", "通知没记上，状态也要回滚"
    assert kinds(w) == []
    w.center.record = original
    assert w.ops.status_of(op_id, USER, w.cloud).status == "verified", "下次核验时一起成功"
    assert kinds(w) == ["operation_verified"] and len(w.push.sent) == 1


async def test_delivery_happens_after_commit():
    w = world()
    await pending(w)
    seen = []
    w.center.deliver = lambda item: seen.append(w.conn.in_transaction)
    w.cloud.wake("lock_study")
    assert seen == [False], "推送在事务外做：不能让慢推送拖长写锁"


def test_notifier_must_share_the_connection():
    w = world()
    with pytest.raises(ValueError):
        OperationStore(repo=w.ops.repo, notifier=NotificationCenter(connect(":memory:")))


async def test_card_locks_are_released():
    w = world()
    await pending(w)
    assert w.ops._locks == {}, "离开 draft 后锁就没用了，不清理会一直涨"
