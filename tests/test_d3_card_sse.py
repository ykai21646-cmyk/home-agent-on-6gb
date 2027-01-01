"""卡片帧要能编码成 SSE：卡片里有 datetime，必须按 JSON 模式序列化。"""

import json
from datetime import UTC, datetime

from app.schemas import CardFrame, Change, ConfirmActionCard, DeeplinkCard
from app.sse import format_sse


def test_confirm_card_frame_encodes():
    card = ConfirmActionCard(
        card_id="c_1",
        title="修改客厅摄像头的隐私模式",
        device_id="cam_living",
        device_name="客厅摄像头",
        changes=[
            Change(
                property="privacy_mode",
                label="隐私模式",
                from_value=False,
                to_value=True,
            )
        ],
        risk="write",
        expires_at=datetime(2026, 10, 8, 8, 0, tzinfo=UTC),
        fallback_text="请在 App 中确认",
    )
    text = format_sse(CardFrame(message_id="m_1", card=card))
    ev, data = text.strip().split("\n")
    assert ev == "event: card"
    payload = json.loads(data[len("data: ") :])
    assert payload["card"]["type"] == "confirm_action"
    assert payload["card"]["expires_at"].startswith("2026-10-08T08:00:00")
    assert payload["card"]["changes"][0]["to_value"] is True


def test_deeplink_card_frame_encodes():
    card = DeeplinkCard(
        card_id="c_2",
        title="远程开门",
        url="imou://remote_unlock",
        fallback_text="请在 App 中打开",
    )
    payload = json.loads(format_sse(CardFrame(message_id="m_1", card=card)).split("data: ", 1)[1])
    assert payload["card"] == {
        "type": "deeplink",
        "card_id": "c_2",
        "title": "远程开门",
        "url": "imou://remote_unlock",
        "fallback_text": "请在 App 中打开",
    }
