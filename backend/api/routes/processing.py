"""File preview, job submission and progress streaming."""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    HTTPException,
    UploadFile,
)
from fastapi.responses import StreamingResponse

from backend.api.dependencies import get_jobs, get_repository
from backend.api.jobs import (
    SAMPLES_DIR,
    SOURCE_FILENAMES,
    Job,
    JobStore,
    TooManyJobs,
    process_job,
)
from backend.api.schemas import (
    FilePreview,
    JobResponse,
    JobStatusResponse,
    PreviewResponse,
)
from backend.audit.repository import RunRepository
from backend.config import max_upload_bytes
from backend.ingestion.common import (
    SOURCES,
    IngestionError,
    check_columns,
    detect_source,
    missing_columns,
    parse_csv,
)

router = APIRouter(prefix="/api", tags=["processing"])
Jobs = Annotated[JobStore, Depends(get_jobs)]
Repository = Annotated[RunRepository, Depends(get_repository)]

_POLL_SECONDS = 0.3
_HEARTBEAT_SECONDS = 15.0


def _read_upload(file: UploadFile) -> bytes:
    limit = max_upload_bytes()
    content = file.file.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(
            status_code=413,
            detail=f"{file.filename} is larger than {limit // (1024 * 1024)} MB",
        )
    return content


def _submit(jobs: JobStore) -> Job:
    try:
        return jobs.create()
    except TooManyJobs:
        raise HTTPException(
            status_code=429, detail="Too many jobs are running. Try again shortly."
        ) from None


def _accepted(job: Job) -> JobResponse:
    return JobResponse(
        job_id=job.id, status="pending", message="Job queued for processing"
    )


@router.post("/upload/preview", response_model=PreviewResponse)
def preview_upload(files: Annotated[list[UploadFile], File(max_length=10)]):
    """Detect what each file is and which columns are missing, without processing it."""
    previews = []
    for file in files:
        content = _read_upload(file)
        headers, rows, error = [], [], None
        try:
            headers, rows = parse_csv(content)
        except IngestionError as exc:
            error = str(exc)
        previews.append(
            FilePreview(
                filename=file.filename or "unnamed.csv",
                detected_type=detect_source(headers),
                missing_columns={s: missing_columns(s, headers) for s in SOURCES},
                headers=headers,
                row_count=len(rows),
                size=len(content),
                error=error,
            )
        )
    return PreviewResponse(files=previews)


@router.post("/process/start", response_model=JobResponse, status_code=202)
def start_processing(
    background_tasks: BackgroundTasks,
    jobs: Jobs,
    repository: Repository,
    ledger_file: Annotated[UploadFile | None, File()] = None,
    settlement_file: Annotated[UploadFile | None, File()] = None,
    bank_file: Annotated[UploadFile | None, File()] = None,
):
    """Validate the three source files, then reconcile them in the background."""
    uploads = {"ledger": ledger_file, "settlement": settlement_file, "bank": bank_file}
    absent = [source for source, file in uploads.items() if file is None]
    if absent:
        raise HTTPException(
            status_code=422, detail=f"Missing required file(s): {', '.join(absent)}"
        )

    contents = {source: _read_upload(file) for source, file in uploads.items()}
    try:
        for source, content in contents.items():
            check_columns(source, parse_csv(content)[0])
    except IngestionError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    job = _submit(jobs)
    directory = Path(tempfile.mkdtemp(prefix="reconloop-"))
    try:
        for source, content in contents.items():
            (directory / SOURCE_FILENAMES[source]).write_bytes(content)
    except OSError:
        shutil.rmtree(directory, ignore_errors=True)
        job.status, job.error = "failed", "The upload could not be stored."
        raise
    background_tasks.add_task(process_job, job, directory, repository)
    return _accepted(job)


@router.post("/process/sample", response_model=JobResponse, status_code=202)
def process_sample(
    background_tasks: BackgroundTasks, jobs: Jobs, repository: Repository
):
    """Reconcile the bundled synthetic batch, so the app can be tried without files."""
    job = _submit(jobs)
    background_tasks.add_task(process_job, job, SAMPLES_DIR, repository, cleanup=False)
    return _accepted(job)


def _get_job(job_id: str, jobs: Jobs) -> Job:
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.get("/jobs/{job_id}", response_model=JobStatusResponse)
def get_job_status(job: Annotated[Job, Depends(_get_job)]):
    return job.to_dict()


@router.get("/jobs/{job_id}/stream")
async def stream_job_progress(job: Annotated[Job, Depends(_get_job)]):
    """Server-Sent Events: one message per change, until the job finishes."""
    return StreamingResponse(
        _job_events(job),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


async def _job_events(job: Job) -> AsyncIterator[str]:
    previous, idle = None, 0.0
    while True:
        finished = job.finished  # read first, so the final state is always sent
        payload = json.dumps(job.to_dict())
        if payload != previous:
            yield f"data: {payload}\n\n"
            previous, idle = payload, 0.0
        elif idle >= _HEARTBEAT_SECONDS:
            yield ": keep-alive\n\n"
            idle = 0.0
        if finished:
            return
        await asyncio.sleep(_POLL_SECONDS)
        idle += _POLL_SECONDS
