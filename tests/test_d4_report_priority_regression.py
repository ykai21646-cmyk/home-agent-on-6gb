"""设备事实应优先于pending超时推断，覆盖扫描尚未发生的窗口。"""

from __future__ import annotations

import pytest

from app.watcher import OperationWatcher
from tests.d3_support import run_tool
from tests.d4_support import USER, world

pytestmark = pytest.mark.anyio


async def test_wake_after_pending_ttl_before_sweep_verifies_and_notifies_once() -> None:
    w = world(pending_ttl_s=3600)
    result = await run_tool(
        w.reg, w.ctx(), "set_device_property", device_id="lock_study", property="prompt_volume", value=3
    )
    response = await w.ops.handle_action(result.data["card_id"], USER, "confirm", "key-ttl-window", w.cloud)
    assert response.status == "pending_wake"
    assert w.center.list_for_user(USER).items == []

    w.clock.t += w.ops.pending_ttl_s + 1
    # 不先sweep或主动查询：联网时同步上报，watcher必须优先接受设备生效事实。
    reports = w.cloud.wake("lock_study")
    readings = await w.cloud.get_properties(USER, "lock_study", ["108100"])
    assert readings["108100"][0] == 3
    assert w.ops.get_by_id(response.operation_id, USER).status == "verified"
    [notification] = w.center.list_for_user(USER).items
    assert notification.kind == "operation_verified"
    assert notification.operation_id == response.operation_id

    # 重复投递及随后扫描仍不能制造过期通知或重复推送。
    OperationWatcher(w.ops, w.cloud).on_reports(reports)
    assert await w.ops.sweep(w.cloud) == 0
    assert w.center.list_for_user(USER).items == [notification]
    assert w.push.sent == [(USER, notification)]
