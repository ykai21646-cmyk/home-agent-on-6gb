import json

from app.schemas import DeltaFrame, DoneFrame, StatusFrame
from app.sse import format_ping, format_sse


def parse(text: str):
    assert text.endswith("\n\n")
    lines = text.strip("\n").split("\n")
    assert lines[0].startswith("event: ") and lines[1].startswith("data: ")
    assert len(lines) == 2, "data 必须是单行"
    return lines[0][7:], json.loads(lines[1][6:])


def test_delta_frame_keeps_chinese_unescaped():
    out = format_sse(DeltaFrame(message_id="m_1", text="你好\n小乐"))
    event, data = parse(out)
    assert event == "delta"
    assert data == {"message_id": "m_1", "text": "你好\n小乐"}
    assert "你好" in out  # 不转成 \\u4f60


def test_none_fields_omitted_and_event_not_in_data():
    event, data = parse(format_sse(DoneFrame(message_id="m_1", finish_reason="stop")))
    assert event == "done"
    assert "usage" not in data and "event" not in data


def test_status_frame():
    event, data = parse(format_sse(StatusFrame(message_id="m_1", session_id="s_1")))
    assert event == "status" and data["stage"] == "thinking" and data["session_id"] == "s_1"


def test_ping_is_comment():
    assert format_ping().startswith(":") and format_ping().endswith("\n\n")
