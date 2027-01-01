"""参数类型转换：只修“写法不同、含义相同”，不替用户猜。"""

from __future__ import annotations

import pytest

from app.agent import run_turn
from app.devices.catalog import get_property
from app.llm.scripted import ScriptedGateway, call
from app.schemas import CardFrame, ChatRequest
from app.session import InMemorySessionStore
from app.tools.device_tools import coerce_value
from scripts.eval_suite import check, shown_reasons
from tests.conftest import collect
from tests.d4_support import USER, world

pytestmark = pytest.mark.anyio


@pytest.mark.parametrize(
    ("category", "name", "raw", "expected"),
    [
        ("ipc", "privacy_mode", "true", True),
        ("ipc", "privacy_mode", " False ", False),
        ("ipc", "motion_sensitivity", "3", 3),
        ("smart_lock", "loitering_stay_seconds", "30", 30),
        ("ipc", "night_vision", "full_color", "full_color"),
        # 下面这些有歧义或不合法，必须原样留给后面的校验
        ("ipc", "privacy_mode", "1", "1"),
        ("ipc", "privacy_mode", "开", "开"),
        ("ipc", "motion_sensitivity", "3.5", "3.5"),
        ("ipc", "motion_sensitivity", "大一点", "大一点"),
        ("ipc", "privacy_mode", True, True),
    ],
)
def test_coerce(category, name, raw, expected):
    got = coerce_value(get_property(category, name), raw)
    assert got == expected and type(got) is type(expected)


async def run_set(**args):
    w = world()
    llm = ScriptedGateway([[call("set_device_property", **args)], "请确认。"])
    req = ChatRequest.model_validate({"text": "改设置", "client": {"app_id": "lechange"}})
    frames = await collect(run_turn(req, USER, llm, InMemorySessionStore(), tools=w.reg, deps=w.deps))
    return [f.card for f in frames if isinstance(f, CardFrame)], llm


async def test_string_true_creates_card_with_real_bool():
    cards, _ = await run_set(device_id="cam_living", property="privacy_mode", value="true")
    assert len(cards) == 1 and cards[0].changes[0].to_value is True


async def test_out_of_range_string_is_still_rejected():
    cards, _ = await run_set(device_id="cam_living", property="motion_sensitivity", value="10")
    assert cards == []


async def test_value_differing_from_user_words_is_still_rejected():
    cards, _ = await run_set(
        device_id="cam_living", property="motion_sensitivity", value="5", user_said_value="10"
    )
    assert cards == []


def test_eval_scores_the_effective_value():
    final = {
        "tools": [
            {
                "name": "set_device_property",
                "arguments": {"device_id": "cam_door", "property": "human_detect", "value": "false"},
            }
        ],
        "cards": [{"type": "confirm_action"}],
        "text": "请确认",
        "finish_reason": "stop",
    }
    expect = {"set_args": {"device_id": "cam_door", "value": False}, "card": "confirm_action"}
    assert check(expect, final) == []


def test_holdout_reasons_are_hidden():
    r = {"split": "new", "pass": False, "failures": ["say_any not matched"]}
    assert "say_any" not in shown_reasons(r)
    assert "say_any" in shown_reasons({**r, "split": "regression"})


@pytest.mark.parametrize(("locale", "word"), [("zh-CN", "→ 开"), ("en-US", "→ on")])
async def test_user_sees_on_off_not_python_booleans(locale, word):
    w = world()
    llm = ScriptedGateway(
        [[call("set_device_property", device_id="cam_living", property="privacy_mode", value=True)], "ok"]
    )
    client = {"app_id": "lechange", "locale": locale}
    req = ChatRequest.model_validate({"text": "x", "client": client})
    w.deps.direct_reply = True
    frames = await collect(run_turn(req, USER, llm, InMemorySessionStore(), tools=w.reg, deps=w.deps))
    said = "".join(getattr(f, "text", "") for f in frames)
    card = next(f.card for f in frames if isinstance(f, CardFrame))
    assert word in said and word in card.fallback_text
    assert "True" not in said + card.fallback_text
