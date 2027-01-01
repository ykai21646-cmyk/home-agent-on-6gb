"""HTTP 层测试，需要安装 fastapi。"""

import json

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.llm.fake import FakeGateway  # noqa: E402
from app.main import create_app  # noqa: E402


def parse_stream(text: str):
    frames = []
    for block in text.strip().split("\n\n"):
        if block.startswith(":"):
            continue
        ev, data = block.split("\n", 1)
        frames.append((ev[len("event: ") :], json.loads(data[len("data: ") :])))
    return frames


@pytest.fixture
def client():
    app = create_app(Settings(llm_provider="fake"), gateway=FakeGateway(reply="你好，我是小乐"))
    return TestClient(app)


def test_healthz(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_chat_streams_sse(client):
    r = client.post("/v1/agent/chat", json={"text": "你好"}, headers={"X-User-Id": "u1"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    frames = parse_stream(r.text)
    assert frames[0][0] == "status" and frames[-1][0] == "done"
    assert "".join(d["text"] for e, d in frames if e == "delta") == "你好，我是小乐"


def test_chat_requires_user(client):
    assert client.post("/v1/agent/chat", json={"text": "你好"}).status_code == 401


def test_chat_validates_body(client):
    h = {"X-User-Id": "u1"}
    assert client.post("/v1/agent/chat", json={"text": ""}, headers=h).status_code == 422
    assert (
        client.post("/v1/agent/chat", json={"text": "hi", "client": {"app_id": "x"}}, headers=h).status_code
        == 422
    )


def test_session_continues_over_http(client):
    h = {"X-User-Id": "u1"}
    f1 = parse_stream(client.post("/v1/agent/chat", json={"text": "第一句"}, headers=h).text)
    sid = f1[0][1]["session_id"]
    f2 = parse_stream(
        client.post("/v1/agent/chat", json={"text": "第二句", "session_id": sid}, headers=h).text
    )
    assert f2[0][1]["session_id"] == sid


def test_prod_refuses_openai():
    with pytest.raises(RuntimeError):
        create_app(Settings(env="prod", llm_provider="openai", llm_api_key="k"))
