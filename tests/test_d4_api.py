"""T3/T2：HTTP 层端到端（需要 fastapi）。pending_wake → 唤醒 → 收件箱里有通知；重启后状态还在。"""

import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.devices.mock_cloud import MockDeviceCloud, seed_demo  # noqa: E402
from app.llm.scripted import ScriptedGateway, call  # noqa: E402
from app.main import create_app  # noqa: E402

H = {"X-User-Id": "u_dev"}
SCRIPT = [
    [call("set_device_property", "c1", device_id="lock_study", property="prompt_volume", value=3)],
    "请确认，设备下次联网时生效。",
]


def frames(text):
    out = []
    for block in text.strip().split("\n\n"):
        if block.startswith(":"):
            continue
        ev, data = block.split("\n", 1)
        out.append((ev[len("event: ") :], json.loads(data[len("data: ") :])))
    return out


def make(db_path=":memory:", cloud=None, script=SCRIPT):
    cloud = cloud or seed_demo(MockDeviceCloud(), "u_dev")
    app = create_app(
        Settings(env="dev", llm_provider="fake", db_path=db_path),
        gateway=ScriptedGateway(list(script)),
        cloud=cloud,
    )
    return TestClient(app), cloud


def confirm_pending(client):
    fs = frames(client.post("/v1/agent/chat", json={"text": "书房门锁提示音调到3"}, headers=H).text)
    card = next(d["card"] for e, d in fs if e == "card")
    r = client.post(
        "/v1/agent/action",
        json={"card_id": card["card_id"], "action": "confirm", "idempotency_key": "key-00000001"},
        headers=H,
    )
    assert r.status_code == 200 and r.json()["status"] == "pending_wake"
    return r.json()["operation_id"]


def test_notifications_requires_user():
    client, _ = make()
    assert client.get("/v1/agent/notifications").status_code == 401


def test_wake_produces_notification_in_inbox():
    client, _ = make()
    op_id = confirm_pending(client)
    assert client.get("/v1/agent/notifications", headers=H).json() == {"items": [], "next_after": 0}
    assert client.post("/dev/devices/lock_study/wake").status_code == 200
    page = client.get("/v1/agent/notifications", headers=H).json()
    [item] = page["items"]
    assert item["operation_id"] == op_id and item["kind"] == "operation_verified"
    assert page["next_after"] == item["seq"]
    later = client.get(f"/v1/agent/notifications?after={page['next_after']}", headers=H).json()
    assert later["items"] == []
    other = client.get("/v1/agent/notifications", headers={"X-User-Id": "u_parent"}).json()
    assert other["items"] == []
    assert client.get(f"/v1/agent/operations/{op_id}", headers=H).json()["status"] == "verified"


def test_bad_cursor_is_422():
    client, _ = make()
    assert client.get("/v1/agent/notifications?after=-1", headers=H).status_code == 422


def test_state_survives_restart(tmp_path):
    path = str(tmp_path / "xiaole.db")
    client, cloud = make(path)
    op_id = confirm_pending(client)
    # 重启：新的 app、新的数据库连接；设备云是外部系统，不随我们重启
    client2, _ = make(path, cloud=cloud, script=["好的。"])
    assert client2.get(f"/v1/agent/operations/{op_id}", headers=H).json()["status"] == "pending_wake"
    client2.post("/dev/devices/lock_study/wake")
    assert client2.get(f"/v1/agent/operations/{op_id}", headers=H).json()["status"] == "verified"
    assert len(client2.get("/v1/agent/notifications", headers=H).json()["items"]) == 1


def test_chat_history_survives_restart(tmp_path):
    path = str(tmp_path / "xiaole.db")
    client, cloud = make(path, script=["你好，我是小乐。"])
    fs = frames(client.post("/v1/agent/chat", json={"text": "你好"}, headers=H).text)
    sid = fs[0][1]["session_id"]
    gateway = ScriptedGateway(["记得。"])
    app2 = create_app(Settings(env="dev", llm_provider="fake", db_path=path), gateway=gateway, cloud=cloud)
    TestClient(app2).post("/v1/agent/chat", json={"text": "还记得我吗", "session_id": sid}, headers=H)
    contents = [m.content for m in gateway.calls[0].messages]
    assert "你好" in contents and "你好，我是小乐。" in contents
