"""T5：HTTP 层端到端（需要 fastapi）。聊天产出确认卡片 → 调 /v1/agent/action 确认 → 设备生效。"""

import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.devices.mock_cloud import MockDeviceCloud, seed_demo  # noqa: E402
from app.llm.scripted import ScriptedGateway, call  # noqa: E402
from app.main import create_app  # noqa: E402
from app.operations import OperationStore  # noqa: E402

H = {"X-User-Id": "u_dev"}


def frames(text):
    out = []
    for block in text.strip().split("\n\n"):
        if block.startswith(":"):
            continue
        ev, data = block.split("\n", 1)
        out.append((ev[len("event: ") :], json.loads(data[len("data: ") :])))
    return out


def make(script, env="dev"):
    cloud = seed_demo(MockDeviceCloud(), "u_dev")
    app = create_app(
        Settings(env=env, llm_provider="fake"),
        gateway=ScriptedGateway(script),
        cloud=cloud,
        operations=OperationStore(),
    )
    return TestClient(app), cloud


def test_chat_card_then_confirm():
    client, cloud = make(
        [
            [
                call(
                    "set_device_property",
                    "c1",
                    device_id="cam_living",
                    property="privacy_mode",
                    value=True,
                )
            ],
            "请确认。",
        ]
    )
    fs = frames(client.post("/v1/agent/chat", json={"text": "打开客厅隐私模式"}, headers=H).text)
    card = next(d["card"] for e, d in fs if e == "card")
    assert card["type"] == "confirm_action" and card["changes"][0]["to_value"] is True
    r = client.post(
        "/v1/agent/action",
        json={
            "card_id": card["card_id"],
            "action": "confirm",
            "idempotency_key": "k-12345678",
        },
        headers=H,
    )
    assert r.status_code == 200 and r.json()["status"] == "verified"
    assert cloud._devices["cam_living"].properties["privacy_mode"] is True


def test_action_requires_user_and_valid_card():
    client, _ = make([])
    body = {"card_id": "c_nope", "action": "confirm", "idempotency_key": "k-12345678"}
    assert client.post("/v1/agent/action", json=body).status_code == 401
    assert client.post("/v1/agent/action", json=body, headers=H).status_code == 404
    assert (
        client.post("/v1/agent/action", json={**body, "idempotency_key": "x"}, headers=H).status_code == 422
    )


def test_pending_wake_flow_over_http():
    client, cloud = make(
        [
            [
                call(
                    "set_device_property",
                    "c1",
                    device_id="lock_study",
                    property="prompt_volume",
                    value=3,
                )
            ],
            "请确认，门锁下次联网时生效。",
        ]
    )
    fs = frames(client.post("/v1/agent/chat", json={"text": "书房门锁音量调到最大"}, headers=H).text)
    card_id = next(d["card"]["card_id"] for e, d in fs if e == "card")
    r = client.post(
        "/v1/agent/action",
        json={"card_id": card_id, "action": "confirm", "idempotency_key": "k-12345678"},
        headers=H,
    ).json()
    assert r["status"] == "pending_wake"
    assert (
        client.get(f"/v1/agent/operations/{r['operation_id']}", headers=H).json()["status"] == "pending_wake"
    )
    assert client.post("/dev/devices/lock_study/wake").status_code == 200
    assert client.get(f"/v1/agent/operations/{r['operation_id']}", headers=H).json()["status"] == "verified"


def test_dev_endpoint_absent_in_prod(monkeypatch):
    # prod 环境禁止 openai，这里用 vllm 配置但不会真的发请求
    cloud = seed_demo(MockDeviceCloud(), "u_dev")
    app = create_app(
        Settings(env="prod", llm_provider="vllm", llm_base_url="http://127.0.0.1:9/v1"),
        gateway=ScriptedGateway([]),
        cloud=cloud,
    )
    assert TestClient(app).post("/dev/devices/lock_study/wake").status_code == 404
