"""运行配置。全部从环境变量读取，本地开发用 .env（uvicorn --env-file .env）。"""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    env: str = "dev"  # dev / test / prod
    llm_provider: str = "openai"  # openai / vllm / fake
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_timeout_s: float = 30.0  # 单次请求总超时
    llm_first_token_timeout_s: float = 10.0  # 首个 token 超时
    llm_max_retries: int = 2  # 仅在首个 token 之前重试
    llm_max_tokens: int = 512  # 单次回答的长度上限，防止模型停不下来；正常回答最长约 400
    llm_extra_body: str = ""  # JSON，并入请求体的额外采样参数，例如 vLLM 的 {"min_tokens": 1}
    history_max_turns: int = 10  # 送给模型的历史轮数（一问一答算一轮）
    device_context: int = 1  # 1=把设备清单放进上下文；0=让模型自己调 list_devices（做对比时用）
    kb_prefetch: int = 1  # 1=每轮先由代码检索帮助中心；0=让模型自己调 kb_search（做对比时用）
    intent_router: int = 1  # 1=先判断意图，操作设备时不给参考资料；0=每轮都给（做对比时用）
    direct_reply: int = 1  # 1=有确定说法时由代码直接回复；0=全部由模型转述（做对比时用）
    answer_check: int = 1  # 1=回答知识类问题前先判断资料里有没有答案，没有就由代码拒答；0=交给模型
    answer_min_score: float = -19.87  # 低于它就拒答；用 scripts/probe_refusal.py 在开发题上选
    session_ttl_s: int = 30 * 60  # 会话闲置过期时间

    kb_dir: str = ""
    embed_provider: str = "hash"
    embed_model: str = "text-embedding-3-small"
    embed_base_url: str = ""
    embed_api_key: str = ""
    kb_min_score: float = 0.2
    kb_cache_path: str = ""

    db_path: str = ":memory:"
    pending_ttl_s: int = 7 * 24 * 3600
    sweep_interval_s: float = 60.0

    @classmethod
    def from_env(cls) -> Settings:
        def get(name: str, default):
            raw = os.environ.get(name)
            if raw is None or raw == "":
                return default
            return type(default)(raw)

        d = cls()
        return cls(
            kb_dir=get("KB_DIR", d.kb_dir),
            embed_provider=get("EMBED_PROVIDER", d.embed_provider),
            embed_model=get("EMBED_MODEL", d.embed_model),
            embed_base_url=get("EMBED_BASE_URL", d.embed_base_url),
            embed_api_key=get("EMBED_API_KEY", d.embed_api_key),
            kb_min_score=get("KB_MIN_SCORE", d.kb_min_score),
            kb_cache_path=get("KB_CACHE_PATH", d.kb_cache_path),
            db_path=get("DB_PATH", d.db_path),
            pending_ttl_s=get("PENDING_TTL_S", d.pending_ttl_s),
            sweep_interval_s=get("SWEEP_INTERVAL_S", d.sweep_interval_s),
            env=get("APP_ENV", d.env),
            llm_provider=get("LLM_PROVIDER", d.llm_provider),
            llm_base_url=get("LLM_BASE_URL", d.llm_base_url),
            llm_api_key=get("LLM_API_KEY", d.llm_api_key),
            llm_model=get("LLM_MODEL", d.llm_model),
            llm_timeout_s=get("LLM_TIMEOUT_S", d.llm_timeout_s),
            llm_first_token_timeout_s=get("LLM_FIRST_TOKEN_TIMEOUT_S", d.llm_first_token_timeout_s),
            llm_max_retries=get("LLM_MAX_RETRIES", d.llm_max_retries),
            llm_max_tokens=get("LLM_MAX_TOKENS", d.llm_max_tokens),
            llm_extra_body=get("LLM_EXTRA_BODY", d.llm_extra_body),
            history_max_turns=get("HISTORY_MAX_TURNS", d.history_max_turns),
            device_context=get("DEVICE_CONTEXT", d.device_context),
            kb_prefetch=get("KB_PREFETCH", d.kb_prefetch),
            intent_router=get("INTENT_ROUTER", d.intent_router),
            direct_reply=get("DIRECT_REPLY", d.direct_reply),
            answer_check=get("ANSWER_CHECK", d.answer_check),
            answer_min_score=get("ANSWER_MIN_SCORE", d.answer_min_score),
            session_ttl_s=get("SESSION_TTL_S", d.session_ttl_s),
        )
