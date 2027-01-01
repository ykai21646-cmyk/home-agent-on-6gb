"""T2：工具注册表与能力闸门。"""

import json

import pytest
from pydantic import BaseModel, Field

from app.brand import get_brand
from app.devices.catalog import get_property
from app.devices.mock_cloud import load_capabilities
from app.llm.base import ToolCall
from app.tools.capability import check_capability
from app.tools.registry import ToolContext, ToolRegistry, ToolResult

pytestmark = pytest.mark.anyio


class EchoArgs(BaseModel):
    text: str = Field(description="要回显的内容")
    times: int = Field(default=1, ge=1, le=3)


def make_registry():
    reg = ToolRegistry()

    @reg.register("echo", "回显", EchoArgs)
    async def echo(args: EchoArgs, ctx):
        return ToolResult({"echo": args.text * args.times})

    @reg.register("boom", "总是崩", EchoArgs, risk="write")
    async def boom(args, ctx):
        raise RuntimeError("secret internal detail")

    return reg


CTX = ToolContext(user_id="u1", brand=get_brand("lechange"), locale="zh-CN", deps=None)


def test_specs_are_clean_json_schema():
    [spec] = [s for s in make_registry().specs() if s.name == "echo"]
    assert spec.description == "回显"
    schema = spec.parameters
    assert schema["type"] == "object"
    assert schema["required"] == ["text"]
    assert schema["properties"]["text"]["description"] == "要回显的内容"
    assert "title" not in json.dumps(schema), "去掉 title，省 token"


def test_duplicate_tool_rejected():
    reg = make_registry()
    with pytest.raises(ValueError):
        reg.register("echo", "again", EchoArgs)(lambda a, c: None)


async def test_execute_ok():
    r = await make_registry().execute(ToolCall("1", "echo", '{"text":"ab","times":2}'), CTX)
    assert r.data == {"echo": "abab"} and r.card is None


@pytest.mark.parametrize(
    ("call", "code"),
    [
        (ToolCall("1", "nope", "{}"), "unknown_tool"),
        (ToolCall("1", "echo", "{not json"), "invalid_arguments"),
        (ToolCall("1", "echo", "[1,2]"), "invalid_arguments"),
        (ToolCall("1", "echo", '{"times": 9}'), "invalid_arguments"),
        (ToolCall("1", "boom", '{"text":"x"}'), "tool_failed"),
    ],
)
async def test_execute_never_raises(call, code):
    r = await make_registry().execute(call, CTX)
    assert r.data["error"] == code
    assert "secret internal detail" not in json.dumps(r.data, ensure_ascii=False)


async def test_validation_errors_list_fields():
    r = await make_registry().execute(ToolCall("1", "echo", '{"times": 9}'), CTX)
    fields = {p["field"] for p in r.data["problems"]}
    assert {"text", "times"} <= fields


CAPS = load_capabilities()


def prop(cat, name):
    return get_property(cat, name)


def test_capability_supported():
    assert check_capability("LIGHT1-vip", prop("smart_lock", "electronic_deadlock"), CAPS) is None
    assert check_capability("LIGHT1-vip", prop("smart_lock", "prompt_volume"), CAPS) is None
    assert check_capability("TP7s", prop("ipc", "privacy_mode"), CAPS) is None


def test_capability_not_supported_names_feature():
    reason = check_capability("国内K1-W", prop("smart_lock", "electronic_deadlock"), CAPS)
    assert reason and "电子反锁" in reason


def test_capability_offline_models():
    assert "不联网" in check_capability("K1", prop("smart_lock", "prompt_volume"), CAPS)


def test_capability_unknown_model_passes():
    assert check_capability("X99-Future", prop("smart_lock", "electronic_deadlock"), CAPS) is None


def test_capability_property_without_feature_passes():
    assert check_capability("Cruiser 2", prop("ipc", "night_vision"), CAPS) is None
