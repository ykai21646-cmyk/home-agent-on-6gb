"""HTTP 层（需要 fastapi）：推送接上了、limit 有上限、聊天里能出来源卡片。"""

import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.devices.mock_cloud import MockDeviceCloud, seed_demo  # noqa: E402
from app.llm.scripted import ScriptedGateway, call  # noqa: E402
from app.main import create_app  # noqa: E402
from app.notify import MockPush  # noqa: E402

H = {"X-User-Id": "u_dev"}


def frames(text):
    out = []
    for block in text.strip().split("\n\n"):
        if block.startswith(":"):
            continue
        ev, data = block.split("\n", 1)
        out.append((ev[len("event: ") :], json.loads(data[len("data: ") :])))
    return out


def make(script):
    app = create_app(
        Settings(env="dev", llm_provider="fake"),
        gateway=ScriptedGateway(script),
        cloud=seed_demo(MockDeviceCloud(), "u_dev"),
    )
    return TestClient(app), app


def test_limit_is_capped():
    client, _ = make([])
    assert client.get("/v1/agent/notifications?limit=100", headers=H).status_code == 200
    assert client.get("/v1/agent/notifications?limit=101", headers=H).status_code == 422


def test_background_push_is_wired():
    client, app = make(
        [
            [call("set_device_property", "c1", device_id="lock_study", property="prompt_volume", value=3)],
            "请确认。",
        ]
    )
    fs = frames(client.post("/v1/agent/chat", json={"text": "提示音调到3"}, headers=H).text)
    card = next(d["card"] for e, d in fs if e == "card")
    client.post(
        "/v1/agent/action",
        json={"card_id": card["card_id"], "action": "confirm", "idempotency_key": "key-00000001"},
        headers=H,
    )
    client.post("/dev/devices/lock_study/wake")
    push = app.state.notifications.push
    assert isinstance(push, MockPush) and len(push.sent) == 1


def test_chat_shows_sources_card():
    client, _ = make([[call("kb_search", "c1", query="通道模式是什么")], "通道模式是常开模式 [1]。"])
    fs = frames(client.post("/v1/agent/chat", json={"text": "通道模式是什么"}, headers=H).text)
    card = next(d["card"] for e, d in fs if e == "card")
    assert card["type"] == "sources" and card["items"][0]["doc_id"] == "lock-modes"
