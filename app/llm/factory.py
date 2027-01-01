from __future__ import annotations

import json

from ..config import Settings
from .base import LLMGateway
from .fake import FakeGateway
from .openai_compat import OpenAICompatGateway


def build_gateway(s: Settings) -> LLMGateway:
    if s.env == "prod" and s.llm_provider != "vllm":
        # 生产只允许私有部署模型，防止误把线上用户数据发到外部 API
        raise RuntimeError("prod must use LLM_PROVIDER=vllm")
    if s.llm_provider == "fake":
        return FakeGateway()
    if s.llm_provider in ("openai", "vllm"):
        if s.llm_provider == "openai" and not s.llm_api_key:
            raise RuntimeError("LLM_API_KEY is required for openai")
        try:
            extra = json.loads(s.llm_extra_body) if s.llm_extra_body else {}
        except ValueError as error:
            raise RuntimeError("LLM_EXTRA_BODY must be a JSON object") from error
        if not isinstance(extra, dict):
            raise RuntimeError("LLM_EXTRA_BODY must be a JSON object")
        return OpenAICompatGateway(
            base_url=s.llm_base_url,
            api_key=s.llm_api_key,
            model=s.llm_model,
            timeout_s=s.llm_timeout_s,
            first_token_timeout_s=s.llm_first_token_timeout_s,
            max_retries=s.llm_max_retries,
            # 压测抓到过一条停不下来的回答：2134 token、37 秒，直到上下文装满，还占着并发名额
            extra_body={"max_tokens": s.llm_max_tokens, **extra},
        )
    raise RuntimeError(f"unknown LLM_PROVIDER: {s.llm_provider}")
