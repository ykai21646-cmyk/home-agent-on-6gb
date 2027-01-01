"""前端设备模拟器用的开发接口（需要 fastapi）。"""

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.devices.mock_cloud import MockDeviceCloud, seed_demo  # noqa: E402
from app.llm.scripted import ScriptedGateway  # noqa: E402
from app.main import create_app  # noqa: E402

H = {"X-User-Id": "u_dev"}


def make(env="dev"):
    cloud = seed_demo(MockDeviceCloud(), "u_dev")
    return TestClient(
        create_app(Settings(env=env, llm_provider="fake"), gateway=ScriptedGateway([]), cloud=cloud)
    ), cloud


def test_list_devices_readable():
    client, _ = make()
    data = client.get("/dev/devices").json()
    by_id = {d["device_id"]: d for d in data["devices"]}
    assert set(by_id) == {"cam_living", "cam_door", "lock_front", "lock_study", "cam_parents"}
    assert by_id["lock_front"]["properties"]["battery"]["value"] == {"camera": 62, "lock": 85}
    assert by_id["lock_study"]["online_state"] == "sleep_no_keepalive"


def test_online_state_and_battery_report():
    client, cloud = make()
    r = client.post("/dev/devices/lock_study/online", json={"state": "offline"})
    assert r.json()["online_state"] == "offline"
    seq = cloud.latest_seq()
    r = client.post("/dev/devices/lock_front/battery", json={"camera": 12})
    assert r.json()["properties"]["battery"]["value"] == {"camera": 12, "lock": 85}
    assert cloud.latest_seq() > seq, "电量变化要作为设备上报进入事件流"
    assert client.post("/dev/devices/lock_front/battery", json={"camera": 101}).status_code == 422
    assert client.post("/dev/devices/cam_living/battery", json={"camera": 5}).status_code == 400
    assert client.post("/dev/devices/nope/online", json={"state": "online"}).status_code == 404


def test_reset_restores_demo_home():
    client, cloud = make()
    client.post("/dev/devices/lock_study/online", json={"state": "online"})
    client.post("/dev/reset")
    assert cloud._devices["lock_study"].online_state == "sleep_no_keepalive"


def test_dev_routes_absent_in_prod():
    client, _ = make(env="prod")
    assert client.get("/dev/devices").status_code == 404
