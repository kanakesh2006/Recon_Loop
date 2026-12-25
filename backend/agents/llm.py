"""Shared LLM plumbing for ReconLoop agents: model fallback, rate limiting, retries.

Free-tier discipline: primary/fallback Groq models, a minimum interval between
calls, and backoff bounded by both attempts and wall-clock time. Failures surface
as LLMUnavailableError so each agent can degrade in its own words.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time

from dotenv import load_dotenv
from langchain_core.callbacks import BaseCallbackHandler

from backend.config import env_bool

logger = logging.getLogger(__name__)

# Traces contain transaction data, so sending them to LangSmith is an explicit choice.
os.environ["LANGCHAIN_TRACING_V2"] = (
    "true" if env_bool("RECONLOOP_TRACING") else "false"
)

PRIMARY_LLM_MODEL = "openai/gpt-oss-120b"
FALLBACK_LLM_MODEL = "openai/gpt-oss-20b"
DEFAULT_MIN_INTERVAL_SECONDS = 2.5
REQUEST_TIMEOUT_SECONDS = 30
_PERMANENT_STATUS = {400, 401, 403, 404, 413, 422}
_RETRY_AFTER = re.compile(r"try again in (?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", re.I)

_CITATION_TOKEN = re.compile(r"\s*【(?!\s*CONFIDENCE)([^】]*)】", re.I)
_CITED_SOURCE = re.compile(r"[\w-]+\.md|(?:led|stl|bnk)_[\w/-]+")


class LLMUnavailableError(RuntimeError):
    """The model could not produce an answer within the retry budget."""


class RateLimiter:
    """Enforces a minimum interval between successive LLM calls, across threads."""

    def __init__(self, min_interval_seconds: float = DEFAULT_MIN_INTERVAL_SECONDS):
        self.min_interval = min_interval_seconds
        self._last_call = 0.0
        self._lock = threading.Lock()

    def wait(self) -> None:
        with self._lock:
            remaining = self.min_interval - (time.monotonic() - self._last_call)
            if remaining > 0:
                time.sleep(remaining)
            self._last_call = time.monotonic()


# The explainer and copilot spend the same Groq quota, so they share one limiter.
SHARED_LIMITER = RateLimiter()


# When each model may be called again. If every model fails, LangChain raises only the
# first error, so a spent daily quota on the primary would hide that the fallback is a
# few seconds away.
_ready_at: dict[str, float] = {}


class _WaitTracker(BaseCallbackHandler):
    def __init__(self, model: str):
        self.model = model

    def on_llm_error(self, error: BaseException, **kwargs) -> None:
        wait = _retry_delay(error, 1) if _is_retryable(error) else float("inf")
        _ready_at[self.model] = time.monotonic() + wait


def groq_api_key() -> str:
    load_dotenv()
    return (os.getenv("GROQ_API_KEY") or "").strip()


def build_llm():
    """ChatGroq with model fallback, or None when unavailable."""
    if not groq_api_key():
        logger.warning("GROQ_API_KEY not configured - LLM agents degraded")
        return None
    try:
        from langchain_groq import ChatGroq

        primary, fallback = (
            ChatGroq(
                model=model,
                temperature=0,
                max_retries=0,
                timeout=REQUEST_TIMEOUT_SECONDS,
                callbacks=[_WaitTracker(model)],
            )
            for model in (PRIMARY_LLM_MODEL, FALLBACK_LLM_MODEL)
        )
        return primary.with_fallbacks([fallback])
    except Exception as exc:
        logger.warning("LLM initialization failed (%s) - agents degraded", exc)
        return None


def readable_citations(text: str) -> str:
    """gpt-oss cites as 【{"doc":"x.md"}】; show "(x.md)", or nothing if it names no source."""

    def replace(token: re.Match) -> str:
        sources = dict.fromkeys(_CITED_SOURCE.findall(token.group(1)))
        return f" ({', '.join(sources)})" if sources else ""

    return _CITATION_TOKEN.sub(replace, text)


def _is_retryable(exc: BaseException) -> bool:
    if type(exc).__name__ == "GraphRecursionError":
        return False
    if "tool_use_failed" in str(exc):  # a malformed tool call is worth another try
        return True
    return getattr(exc, "status_code", None) not in _PERMANENT_STATUS


def _next_try(exc: Exception, attempt: int) -> float:
    """Seconds until the first model is free again."""
    delay = _retry_delay(exc, attempt)
    if getattr(exc, "status_code", None) == 429 and _ready_at:
        delay = min(delay, max(0.0, min(_ready_at.values()) - time.monotonic()))
    return delay


def _retry_delay(exc: BaseException, attempt: int) -> float:
    """Honor the wait Groq asks for, else back off exponentially."""
    match = _RETRY_AFTER.search(str(exc))
    if match and any(match.groups()):
        return int(match.group(1) or 0) * 60 + float(match.group(2) or 0) + 1.0
    return 2.0**attempt


def invoke_with_retry(
    agent,
    payload: dict,
    config: dict | None = None,
    max_attempts: int = 4,
    budget_seconds: float = 60.0,
) -> str:
    """Invoke a LangGraph agent and return the text of its final message.

    Raises LLMUnavailableError on permanent errors, or once another attempt would
    not fit in the budget.
    """
    deadline = time.monotonic() + budget_seconds
    for attempt in range(1, max_attempts + 1):
        try:
            result = (
                agent.invoke(payload, config=config)
                if config is not None
                else agent.invoke(payload)
            )
            messages = result.get("messages") or []
            content = messages[-1].content if messages else ""
            text = content if isinstance(content, str) else str(content)
            if text.strip():
                return readable_citations(text).strip()
            raise LLMUnavailableError("model returned an empty answer")
        except LLMUnavailableError:
            raise
        except Exception as exc:
            delay = _next_try(exc, attempt)
            if (
                not _is_retryable(exc)
                or attempt == max_attempts
                or time.monotonic() + delay > deadline
            ):
                logger.warning("LLM call failed after %d attempt(s): %s", attempt, exc)
                raise LLMUnavailableError(type(exc).__name__) from exc
            logger.info("LLM call failed (%s); retrying in %.1fs", exc, delay)
            time.sleep(delay)
    raise LLMUnavailableError("no attempts allowed")
