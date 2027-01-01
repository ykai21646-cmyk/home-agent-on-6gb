"""T3：pending_wake 生效 / 超时后主动通知用户。"""

import asyncio

import pytest

from tests.d3_support import run_tool
from tests.d4_support import USER, world

pytestmark = pytest.mark.anyio


async def confirm(w, device="lock_study", prop="prompt_volume", value=3, app_id="lechange"):
    r = await run_tool(
        w.reg, w.ctx(app_id), "set_device_property", device_id=device, property=prop, value=value
    )
    return await w.ops.handle_action(r.data["card_id"], USER, "confirm", "key-00000001", w.cloud)


def items(w, user=USER, after=0):
    return w.center.list_for_user(user, after=after).items


async def test_wake_triggers_exactly_one_notification():
    w = world()
    r = await confirm(w)
    assert r.status == "pending_wake" and items(w) == []
    w.cloud.wake("lock_study")  # 设备联网 → 上报 → watcher → 状态机 → 通知
    [n] = items(w)
    assert n.kind == "operation_verified" and n.operation_id == r.operation_id
    assert n.app_id == "lechange" and n.device_id == "lock_study"
    assert "书房门锁" in n.body
    assert [item for _, item in w.push.sent] == [n]
    # 不用任何人查询，状态已经推进了
    assert w.ops.get_by_id(r.operation_id, USER).status == "verified"


async def test_duplicate_report_delivery_and_polling_do_not_duplicate():
    w = world()
    r = await confirm(w)
    reports = w.cloud.wake("lock_study")
    from app.watcher import OperationWatcher

    OperationWatcher(w.ops, w.cloud).on_reports(reports)  # MQ 至少一次投递：同一批再来一次
    w.ops.status_of(r.operation_id, USER, w.cloud)  # 用户同时在轮询
    assert len(items(w)) == 1 and len(w.push.sent) == 1


async def test_online_device_needs_no_notification():
    w = world()
    r = await confirm(w, device="cam_living", prop="privacy_mode", value=True)
    assert r.status == "verified"
    assert items(w) == [] and w.push.sent == [], "用户当场就看到结果了，不要再推一条"


async def test_expired_pending_notifies_once():
    # 超时后先请平台撤销，撤销成功才说“不会生效”，之后设备联网也不会再执行
    w = world(pending_ttl_s=3600)
    await confirm(w)
    w.clock.t += 3601
    await w.ops.sweep(w.cloud)
    await w.ops.sweep(w.cloud)
    [n] = items(w)
    assert n.kind == "operation_expired" and "不会生效" in n.body
    w.cloud.wake("lock_study")
    assert w.cloud._devices["lock_study"].properties["108100"] == 1, "撤销后的指令不能再执行"
    assert len(items(w)) == 1, "终态不再改变，也不再通知"


async def test_overseas_notification_in_english():
    w = world()
    await confirm(w, app_id="imou_life")
    w.cloud.wake("lock_study")
    [n] = items(w)
    assert n.app_id == "imou_life"
    assert n.title == "Setting applied" and "Prompt volume" in n.body


async def test_inbox_cursor_and_isolation():
    w = world()
    await confirm(w)
    w.cloud.wake("lock_study")
    page = w.center.list_for_user(USER, after=0)
    assert len(page.items) == 1 and page.next_after == page.items[0].seq
    empty = w.center.list_for_user(USER, after=page.next_after)
    assert empty.items == [] and empty.next_after == page.next_after
    assert w.center.list_for_user("u_parent").items == [], "别人的通知看不到"


async def test_live_subscriber_gets_item():
    w = world()
    q = w.center.subscribe(USER)
    other = w.center.subscribe("u_parent")
    await confirm(w)
    w.cloud.wake("lock_study")
    item = await asyncio.wait_for(q.get(), 1)
    assert item == items(w)[0]
    assert other.empty(), "只推给本人"
    w.center.unsubscribe(USER, q)
    w.center.unsubscribe("u_parent", other)
    assert not w.center._subscribers, "断开后要清理，不然连接越积越多"


async def test_slow_subscriber_does_not_block_others():
    w = world()
    w.center._queue_size = 1
    slow = w.center.subscribe(USER)
    slow.put_nowait("占满")  # 这个前台连接卡住了，没在消费
    await confirm(w)
    w.cloud.wake("lock_study")  # 不能抛 QueueFull
    assert len(items(w)) == 1 and len(w.push.sent) == 1, "收件箱和系统推送照常"


async def test_push_failure_does_not_break_state_machine():
    # 通知“记录”和状态同一个事务；“推送”失败只影响推送，状态和收件箱照常
    w = world()

    class BrokenPush:
        def send(self, user_id, item):
            raise RuntimeError("push provider down")

    w.center.push = BrokenPush()
    r = await confirm(w)
    w.cloud.wake("lock_study")
    assert w.ops.status_of(r.operation_id, USER, w.cloud).status == "verified"
    assert len(items(w)) == 1
