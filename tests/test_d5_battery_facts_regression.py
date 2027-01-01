"""防止模型只转述门锁电池，遗漏同一设备的摄像机电池。"""

from __future__ import annotations

import pytest

from tests.d3_support import run_tool
from tests.d5_support import world5


@pytest.mark.anyio
async def test_battery_sentence_keeps_every_component() -> None:
    world = world5()
    result = await run_tool(
        world.reg, world.ctx(), "get_device_status", device_id="lock_front", properties=["battery"]
    )
    for component in result.data["values"]["battery"]["value"]:
        assert component["label"] in result.data["say"]
        assert f"{component['percent']}%" in result.data["say"]
