"""Process-wide singletons, injected so tests can override them."""

from __future__ import annotations

import logging
import threading

from backend.agents.copilot import CopilotSession
from backend.agents.tools import (
    has_active_batch,
    set_active_result,
    set_decision_source,
)
from backend.api.jobs import SAMPLES_DIR, JobStore, run_files
from backend.audit.repository import RunRepository

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_repository: RunRepository | None = None
_copilot: CopilotSession | None = None
_jobs = JobStore()


def get_repository() -> RunRepository:
    global _repository
    with _lock:
        if _repository is None:
            _repository = RunRepository()
            set_decision_source(_repository.past_decisions)
        return _repository


def get_copilot() -> CopilotSession:
    """The copilot, grounded in the sample batch until something is uploaded."""
    global _copilot
    with _lock:
        if not has_active_batch():
            try:
                set_active_result(run_files(SAMPLES_DIR))
            except (OSError, ValueError) as exc:
                logger.warning("Sample batch could not be loaded: %s", exc)
        if _copilot is None:
            _copilot = CopilotSession()
        return _copilot


def get_jobs() -> JobStore:
    return _jobs
