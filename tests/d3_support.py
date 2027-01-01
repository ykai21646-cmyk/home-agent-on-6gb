"""测试共用的构造函数。"""

from __future__ import annotations

from app.brand import get_brand
from app.devices.mock_cloud import MockDeviceCloud, seed_demo
from app.llm.base import ToolCall
from app.operations import OperationStore
from app.tools.device_tools import ToolDeps, build_device_tools
from app.tools.registry import ToolContext

USER = "u_dev"


class Clock:
    def __init__(self, t: float = 1_800_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


def setup(app_id: str = "lechange", locale: str | None = None, clock: Clock | None = None):
    clock = clock or Clock()
    cloud = seed_demo(MockDeviceCloud(clock=clock), USER)
    ops = OperationStore(ttl_s=300, clock=clock)
    deps = ToolDeps(cloud=cloud, operations=ops)
    brand = get_brand(app_id)
    ctx = ToolContext(user_id=USER, brand=brand, locale=locale or brand.default_locale, deps=deps)
    return build_device_tools(), ctx, cloud, ops, clock


async def run_tool(reg, ctx, name: str, **args):
    import json

    return await reg.execute(ToolCall("t1", name, json.dumps(args, ensure_ascii=False)), ctx)


def count_ops(ops) -> int:
    """操作存在数据库里，按表计数（原来看 ops._ops 这个内存字典）。"""
    return ops.repo.conn.execute("SELECT COUNT(*) FROM operations").fetchone()[0]
