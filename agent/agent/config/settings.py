import os
from typing import Optional

from pathlib import Path
from dotenv import load_dotenv
from pydantic import BaseModel, Field

# Load environment variables from agent/.env and root .env
_configured_env = os.getenv("ENV_FILE", "")
_agent_env = Path(_configured_env) if _configured_env else Path(__file__).resolve().parent.parent.parent / ".env"
if _agent_env.exists():
    load_dotenv(_agent_env)
_root_env = Path(__file__).resolve().parent.parent.parent.parent / ".env"
if _root_env.exists():
    load_dotenv(_root_env)
load_dotenv()



def _env_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    value = os.getenv(name)
    if value is None:
        return default
    return int(value)


def _env_float(name: str, default: float) -> float:
    value = os.getenv(name)
    if value is None:
        return default
    return float(value)


class Settings(BaseModel):
    """Global settings for Agent Layer."""

    APP_NAME: str = os.getenv("APP_NAME", "Agent Layer")
    DEBUG: bool = _env_bool("DEBUG", True)
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = _env_int("PORT", 8000)
    AUTH_MODE: str = os.getenv("AUTH_MODE", "development")
    JWT_SECRET: str = os.getenv("JWT_SECRET", "")
    JWT_ISSUER: str = os.getenv("JWT_ISSUER", "")
    JWT_AUDIENCE: str = os.getenv("JWT_AUDIENCE", "")
    DATABASE_URL: str = os.getenv("DATABASE_URL", "")
    REDIS_URL: str = os.getenv("REDIS_URL", "")
    WEB_SEARCH_API_KEY: str = os.getenv("WEB_SEARCH_API_KEY", "")
    RESEARCH_STORE_BACKEND: str = os.getenv("RESEARCH_STORE_BACKEND", "")
    RESEARCH_DATABASE_URL: str = os.getenv("RESEARCH_DATABASE_URL", "")
    RESEARCH_DB_PATH: str = os.getenv("RESEARCH_DB_PATH", "")
    RESEARCH_EXECUTION_MODE: str = os.getenv("RESEARCH_EXECUTION_MODE", "local")
    RESEARCH_LEASE_SECONDS: int = Field(default_factory=lambda: _env_int("RESEARCH_LEASE_SECONDS", 120), ge=30)
    RESEARCH_APPROVAL_SCAN_SECONDS: int = Field(default_factory=lambda: _env_int("RESEARCH_APPROVAL_SCAN_SECONDS", 15), ge=5)

    DEFAULT_TOP_K: int = Field(default_factory=lambda: _env_int("DEFAULT_TOP_K", 5), ge=1, le=20)
    MIN_RETRIEVAL_SCORE: float = Field(
        default_factory=lambda: _env_float("MIN_RETRIEVAL_SCORE", 0.0),
        ge=0.0,
        le=1.0,
    )
    DEFAULT_RETRIEVAL_MODE: str = os.getenv("DEFAULT_RETRIEVAL_MODE", "hybrid")
    QUERY_UNDERSTANDING_ENABLED: bool = _env_bool(
        "QUERY_UNDERSTANDING_ENABLED",
        True,
    )
    UNIFIED_QUERY_UNDERSTANDING_ENABLED: bool = _env_bool(
        "UNIFIED_QUERY_UNDERSTANDING_ENABLED",
        False,
    )
    CASCADED_QUERY_UNDERSTANDING_ENABLED: bool = _env_bool(
        "CASCADED_QUERY_UNDERSTANDING_ENABLED",
        False,
    )
    HYBRID_INTENT_ROUTER_ENABLED: bool = _env_bool(
        "HYBRID_INTENT_ROUTER_ENABLED",
        False,
    )
    INTENT_EMBEDDING_MODEL_PATH: str = os.getenv(
        "INTENT_EMBEDDING_MODEL_PATH",
        "",
    )
    INTENT_EMBEDDING_THRESHOLD: float = Field(
        default_factory=lambda: _env_float("INTENT_EMBEDDING_THRESHOLD", 0.72),
        ge=-1.0,
        le=1.0,
    )
    INTENT_EMBEDDING_MARGIN: float = Field(
        default_factory=lambda: _env_float("INTENT_EMBEDDING_MARGIN", 0.08),
        ge=0.0,
        le=2.0,
    )
    QUERY_REWRITE_ENABLED: bool = _env_bool("QUERY_REWRITE_ENABLED", True)
    CLARIFICATION_ENABLED: bool = _env_bool("CLARIFICATION_ENABLED", True)
    TOOL_TIMEOUT_MS: int = Field(
        default_factory=lambda: _env_int("TOOL_TIMEOUT_MS", 60000),
        gt=0,
    )


    MEMORY_ENABLED: bool = _env_bool("MEMORY_ENABLED", True)
    MAX_MEMORY_MESSAGES: int = Field(
        default_factory=lambda: _env_int("MAX_MEMORY_MESSAGES", 10),
        ge=1,
    )
    LONG_TERM_MEMORY_ENABLED: bool = _env_bool("LONG_TERM_MEMORY_ENABLED", True)
    MEMORY_SUMMARY_TRIGGER_MESSAGES: int = Field(
        default_factory=lambda: _env_int("MEMORY_SUMMARY_TRIGGER_MESSAGES", 8), ge=4
    )
    MEMORY_SUMMARY_KEEP_MESSAGES: int = Field(
        default_factory=lambda: _env_int("MEMORY_SUMMARY_KEEP_MESSAGES", 4), ge=2
    )
    MEMORY_RECALL_TOP_K: int = Field(
        default_factory=lambda: _env_int("MEMORY_RECALL_TOP_K", 5), ge=1, le=20
    )

    MAX_AGENT_ITERATIONS: int = Field(
        default_factory=lambda: _env_int("MAX_AGENT_ITERATIONS", 5),
        ge=1,
    )
    MAX_REPEATED_TOOL_CALLS: int = Field(
        default_factory=lambda: _env_int("MAX_REPEATED_TOOL_CALLS", 2),
        ge=1,
    )

    LLM_API_KEY: str = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY", "")
    LLM_API_BASE: str = os.getenv(
        "LLM_API_BASE",
        os.getenv("OPENAI_API_BASE", "http://127.0.0.1:11434/v1"),
    )
    LLM_MODEL: str = os.getenv("LLM_MODEL", "llama3.1")
    LLM_ENABLE_THINKING: Optional[bool] = (
        None if not os.getenv("LLM_ENABLE_THINKING", "").strip()
        else _env_bool("LLM_ENABLE_THINKING", False)
    )
    QUERY_PREPARATION_MODEL: str = os.getenv("QUERY_PREPARATION_MODEL", "").strip()
    ANSWER_COMPLETENESS_MODEL: str = os.getenv("ANSWER_COMPLETENESS_MODEL", "").strip()
    ANSWER_COMPLETENESS_MODEL_THINKING: bool = _env_bool(
        "ANSWER_COMPLETENESS_MODEL_THINKING",
        False,
    )
    ANSWER_FAST_MODEL: str = os.getenv("ANSWER_FAST_MODEL", "").strip()
    ANSWER_FAST_MODEL_THINKING: bool = _env_bool(
        "ANSWER_FAST_MODEL_THINKING",
        False,
    )
    LLM_TEMPERATURE: float = _env_float("LLM_TEMPERATURE", 0.1)
    LLM_MAX_TOKENS: int = _env_int("LLM_MAX_TOKENS", 2000)
    LLM_TIMEOUT: int = _env_int("LLM_TIMEOUT", 60)
    LLM_MAX_RETRIES: int = Field(default_factory=lambda: _env_int("LLM_MAX_RETRIES", 2), ge=0, le=5)
    LLM_MAX_CONCURRENCY: int = Field(default_factory=lambda: _env_int("LLM_MAX_CONCURRENCY", 8), ge=1, le=128)
    LLM_QUEUE_TIMEOUT: int = Field(default_factory=lambda: _env_int("LLM_QUEUE_TIMEOUT", 120), ge=1)
    LLM_SINGLEFLIGHT_ENABLED: bool = _env_bool("LLM_SINGLEFLIGHT_ENABLED", True)
    LLM_CIRCUIT_BREAKER_ENABLED: bool = _env_bool("LLM_CIRCUIT_BREAKER_ENABLED", True)
    LLM_CIRCUIT_FAILURE_THRESHOLD: int = Field(default_factory=lambda: _env_int("LLM_CIRCUIT_FAILURE_THRESHOLD", 5), ge=1)
    LLM_CIRCUIT_RECOVERY_SECONDS: int = Field(default_factory=lambda: _env_int("LLM_CIRCUIT_RECOVERY_SECONDS", 30), ge=1)
    TRAFFIC_GOVERNANCE_ENABLED: bool = _env_bool("TRAFFIC_GOVERNANCE_ENABLED", False)
    USER_REQUESTS_PER_MINUTE: int = Field(default_factory=lambda: _env_int("USER_REQUESTS_PER_MINUTE", 30), ge=1)
    TENANT_REQUESTS_PER_MINUTE: int = Field(default_factory=lambda: _env_int("TENANT_REQUESTS_PER_MINUTE", 300), ge=1)
    USER_MAX_CONCURRENT_REQUESTS: int = Field(default_factory=lambda: _env_int("USER_MAX_CONCURRENT_REQUESTS", 3), ge=1)
    REQUEST_LEASE_TTL_SECONDS: int = Field(default_factory=lambda: _env_int("REQUEST_LEASE_TTL_SECONDS", 300), ge=30)
    TRAFFIC_LOCAL_FALLBACK: bool = _env_bool("TRAFFIC_LOCAL_FALLBACK", True)
    TRAFFIC_REDIS_PREFIX: str = os.getenv("TRAFFIC_REDIS_PREFIX", "bank-agent:traffic")
    METRICS_TOKEN: str = os.getenv("METRICS_TOKEN", "")
    DEPENDENCY_HEALTH_TIMEOUT_SECONDS: float = Field(default_factory=lambda: _env_float("DEPENDENCY_HEALTH_TIMEOUT_SECONDS", 2.0), ge=.2, le=10)

    LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
    LOG_FILE: Optional[str] = os.getenv("LOG_FILE")


settings = Settings()
