"""保留安全诊断字段，禁止把上游 message 混入异常或日志。"""

from __future__ import annotations

import json

import httpx
import pytest

from app.llm.base import ChatMessage, LLMError
from app.llm.openai_compat import OpenAICompatGateway, _status_to_error
from tests.conftest import collect


@pytest.mark.anyio
@pytest.mark.parametrize("code", ["context_length_exceeded", "model_not_found", "invalid_parameter"])
async def test_http_error_exposes_only_code_and_type(code: str, caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": {"code": code, "type": "invalid_request_error", "message": "private user text"}},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        gateway = OpenAICompatGateway("http://llm/v1", "", "test", client=client)
        with pytest.raises(LLMError) as caught:
            await collect(gateway.stream_chat([ChatMessage("user", "mock question")]))
    error = caught.value
    assert error.code == "bad_request" and not error.retryable
    assert code in error.detail and "invalid_request_error" in error.detail
    assert code in caplog.text and "invalid_request_error" in caplog.text
    assert "private user text" not in str(error) + caplog.text
    assert error.detail.count("400") == 1


@pytest.mark.parametrize(
    "body",
    ["private non-JSON text", "[]", "null", '{"error":"private text"}', '{"error":{"code":null,"type":{}}}'],
)
def test_unstructured_body_falls_back_to_status(body: str, caplog: pytest.LogCaptureFixture) -> None:
    error = _status_to_error(400, body)
    assert error.detail == "HTTP 400"
    assert "private" not in caplog.text


@pytest.mark.parametrize(
    ("status", "code", "retryable"),
    [(401, "auth", False), (403, "auth", False), (429, "rate_limited", True), (503, "upstream", True)],
)
def test_status_classification_is_preserved(status: int, code: str, retryable: bool) -> None:
    error = _status_to_error(status, json.dumps({"error": {"code": "diagnostic_code"}}))
    assert error.code == code and error.retryable is retryable
    assert "diagnostic_code" in error.detail
