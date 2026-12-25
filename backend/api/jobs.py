"""Background reconciliation jobs: storage, execution and progress reporting."""

from __future__ import annotations

import logging
import shutil
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from backend.agents.explainer import ExceptionExplainer
from backend.agents.tools import active_batch, restore_batch, set_active_result
from backend.audit.repository import RunRepository
from backend.ingestion.common import IngestionError
from backend.matching.pipeline import MatchingResult, run_matching_pipeline

logger = logging.getLogger(__name__)

SAMPLES_DIR = Path(__file__).resolve().parents[2] / "data" / "samples"
SOURCE_FILENAMES = {
    "ledger": "internal_ledger.csv",
    "settlement": "gateway_settlement.csv",
    "bank": "bank_statement.csv",
}
MAX_KEPT_JOBS = 50
MAX_ACTIVE_JOBS = 5

# The agent tools read one active batch, so jobs take turns.
_PIPELINE_LOCK = threading.Lock()


class TooManyJobs(RuntimeError):
    """The queue is full."""


@dataclass
class Job:
    id: str
    status: str = "pending"
    progress: int = 0
    message: str = "Waiting to start..."
    result: dict | None = None
    error: str | None = None

    @property
    def finished(self) -> bool:
        return self.status in ("completed", "failed")

    def to_dict(self) -> dict:
        return {
            "job_id": self.id,
            "status": self.status,
            "progress": self.progress,
            "message": self.message,
            "result": self.result,
            "error": self.error,
        }


class JobStore:
    """In-memory jobs, bounded so finished ones do not accumulate."""

    def __init__(self) -> None:
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = threading.Lock()

    def create(self) -> Job:
        with self._lock:
            if sum(not job.finished for job in self._jobs.values()) >= MAX_ACTIVE_JOBS:
                raise TooManyJobs
            job = Job(id=uuid4().hex)
            self._jobs[job.id] = job
            finished = [key for key, kept in self._jobs.items() if kept.finished]
            for key in finished[: max(0, len(self._jobs) - MAX_KEPT_JOBS)]:
                del self._jobs[key]
            return job

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)


def run_files(directory: Path) -> MatchingResult:
    return run_matching_pipeline(
        *(str(directory / filename) for filename in SOURCE_FILENAMES.values())
    )


def process_job(
    job: Job, directory: Path, repository: RunRepository, cleanup: bool = True
) -> None:
    """Reconcile the files in `directory`, updating `job` as it goes.

    Deliberately synchronous: Starlette runs it in a worker thread, so LLM waits never
    block the event loop that streams progress.
    """
    try:
        with _PIPELINE_LOCK:
            previous = active_batch()
            try:
                _reconcile(job, directory, repository)
            except Exception:
                restore_batch(previous)
                raise
    except IngestionError as exc:
        _fail(job, str(exc))
    except Exception:
        logger.exception("job %s failed", job.id)
        _fail(job, "Something went wrong while processing these files.")
    finally:
        if cleanup:
            shutil.rmtree(directory, ignore_errors=True)


def _fail(job: Job, reason: str) -> None:
    job.error = reason
    job.message = "Processing failed"
    job.status = "failed"  # last: readers treat it as "everything else is final"


def _reconcile(job: Job, directory: Path, repository: RunRepository) -> None:
    job.status = "processing"
    job.progress, job.message = 10, "Normalizing and matching transactions..."
    result = run_files(directory)
    if not result.stats["total_events"]:
        raise IngestionError(
            "No usable ledger rows were found. Check the amount and date columns."
        )

    set_active_result(result)
    job.progress, job.message = 40, "Explaining open items..."

    def on_explained(position: int, total: int) -> None:
        job.progress = 40 + int(45 * position / total)
        job.message = f"Explaining open item {position} of {total}..."

    explained_by_llm = ExceptionExplainer().explain_queue(
        result.queue, on_progress=on_explained
    )

    job.progress, job.message = 90, "Writing the audit trail..."
    audit = repository.save(result)
    set_active_result(result, audit["run_id"])

    job.result = {
        **result.stats,
        "explained_by_llm": explained_by_llm,
        "ingestion": result.ingestion,
        "audit": audit,
    }
    job.progress, job.message = 100, "Processing complete"
    job.status = "completed"
