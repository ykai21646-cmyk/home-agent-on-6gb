"""测试共用的构造函数：数据库 + 操作 + 通知 + 上报订阅，全部接好。

OperationStore 的 on_settled 换成 notifier（record + deliver）。
"""

from __future__ import annotations

from dataclasses import dataclass

from app.brand import get_brand
from app.devices.mock_cloud import MockDeviceCloud, seed_demo
from app.notify import MockPush, NotificationCenter
from app.operations import OperationStore
from app.store.db import connect
from app.store.operations import SqliteOperationRepo
from app.tools.device_tools import ToolDeps, build_device_tools
from app.tools.registry import ToolContext, ToolRegistry
from app.watcher import OperationWatcher
from tests.d3_support import USER, Clock

__all__ = ["USER", "Clock", "World", "world"]


@dataclass
class World:
    clock: Clock
    cloud: MockDeviceCloud
    conn: object
    ops: OperationStore
    center: NotificationCenter
    push: MockPush
    reg: ToolRegistry
    deps: ToolDeps

    def ctx(self, app_id: str = "lechange", user_id: str = USER, tz: str | None = None) -> ToolContext:
        brand = get_brand(app_id)
        return ToolContext(user_id=user_id, brand=brand, locale=brand.default_locale, deps=self.deps, tz=tz)

    def replica(self, path: str) -> OperationStore:
        """同一个数据库文件上的另一台实例（或重启后的同一台）：自己的连接、自己的通知中心。"""
        conn = connect(path)
        return OperationStore(
            ttl_s=300,
            clock=self.clock,
            repo=SqliteOperationRepo(conn),
            pending_ttl_s=self.ops.pending_ttl_s,
            notifier=NotificationCenter(conn, push=self.push, clock=self.clock),
        )


def world(db_path: str = ":memory:", pending_ttl_s: int = 7 * 24 * 3600, clock: Clock | None = None) -> World:
    clock = clock or Clock()
    cloud = seed_demo(MockDeviceCloud(clock=clock), USER)
    conn = connect(db_path)
    push = MockPush()
    center = NotificationCenter(conn, push=push, clock=clock)
    ops = OperationStore(
        ttl_s=300,
        clock=clock,
        repo=SqliteOperationRepo(conn),
        pending_ttl_s=pending_ttl_s,
        notifier=center,
    )
    OperationWatcher(ops, cloud).start()
    deps = ToolDeps(cloud=cloud, operations=ops, clock=clock)
    return World(clock, cloud, conn, ops, center, push, build_device_tools(), deps)
