"""Process-wide singletons, injected so tests can override them."""

from __future__ import annotations

import logging
import threading
from typing import Annotated

from fastapi import Depends

from backend.agents import tools
from backend.agents.copilot import CopilotSession
from backend.api.jobs import JobStore
from backend.audit.repository import NotFound, RunRepository, StoreUnavailable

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
            tools.set_decision_source(
                _repository.past_decisions, _repository.run_decisions
            )
        return _repository


def get_copilot(
    repository: Annotated[RunRepository, Depends(get_repository)],
) -> CopilotSession:
    """The copilot, answering from the same run the dashboard shows."""
    global _copilot
    follow_dashboard(repository)
    with _lock:
        if _copilot is None:
            _copilot = CopilotSession()
        return _copilot


def follow_dashboard(repository: RunRepository) -> None:
    """Load the dashboard's run into the copilot's tools if they hold another one."""
    if tools.run_in_progress():
        return
    try:
        run = repository.latest_run()
        if run["run_id"] != tools.active_run_id():
            tools.set_stored_run(run, repository.records(run["run_id"]))
    except NotFound:
        tools.restore_batch(None)
    except StoreUnavailable as exc:
        logger.warning("Copilot could not check for a newer run: %s", exc)


def get_jobs() -> JobStore:
    return _jobs
