"""Environment-driven settings, read on demand so tests and .env edits take effect."""

from __future__ import annotations

import logging
import os
from decimal import Decimal, InvalidOperation

from dotenv import load_dotenv

logger = logging.getLogger(__name__)

DEFAULT_CORS_ORIGINS = "http://localhost:5173,http://127.0.0.1:5173"


def env_str(name: str, default: str = "") -> str:
    load_dotenv()
    return (os.getenv(name) or "").strip() or default


def env_int(name: str, default: int, minimum: int = 0) -> int:
    raw = env_str(name)
    if not raw:
        return default
    try:
        return max(minimum, int(raw))
    except ValueError:
        logger.warning("%s=%r is not an integer; using %d", name, raw, default)
        return default


def env_decimal(name: str, default: str) -> Decimal:
    raw = env_str(name)
    try:
        value = Decimal(raw or default)
    except InvalidOperation:
        value = Decimal("NaN")
    if not value.is_finite() or value < 0:
        logger.warning("%s=%r is not a valid amount; using %s", name, raw, default)
        return Decimal(default)
    return value


def env_bool(name: str, default: bool = False) -> bool:
    raw = env_str(name).lower()
    return raw in ("1", "true", "yes", "on") if raw else default


def cors_origins() -> list[str]:
    raw = env_str("CORS_ORIGINS", DEFAULT_CORS_ORIGINS)
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


def access_token() -> str:
    """Shared secret for the API; empty means open access."""
    return env_str("ACCESS_TOKEN")


def max_upload_bytes() -> int:
    return env_int("MAX_UPLOAD_MB", 10, minimum=1) * 1024 * 1024


def max_llm_explanations() -> int:
    """How many queue items per run may use the LLM; the rest stay rule-based."""
    return env_int("MAX_LLM_EXPLANATIONS", 8)
