"""Request and response models for the HTTP API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from backend.audit.repository import ResolutionAction

DataSource = Literal["supabase", "memory"]
# Open items per root cause, for each of the two open statuses.
Causes = dict[Literal["exception", "needs_review"], dict[str, int]]


class HealthResponse(BaseModel):
    status: str
    version: str
    timestamp: str
    audit_configured: bool
    llm_configured: bool


class StatsResponse(BaseModel):
    run_id: str
    started_at: str | None = None
    seed: int | None = None
    total_events: int
    auto_matched_count: int
    review_count: int
    exception_count: int
    match_rate: float
    processing_time_ms: float
    source: DataSource
    saved: bool
    notice: str = ""


class Resolution(BaseModel):
    action: ResolutionAction
    note: str = ""
    resolved_by: str = ""
    resolved_at: str
    persisted: bool = True  # rows read back from the database are


class QueueItem(BaseModel):
    match_id: str
    txn_ids: list[str]
    match_stage: str
    confidence_score: float
    status: Literal["exception", "needs_review"]
    rule_or_model: str
    explanation: str | None = ""
    explanation_confidence: float | None = None
    details: dict = Field(default_factory=dict)
    resolution: Resolution | None = None


class Precedent(BaseModel):
    """What reviewers usually decided for a root cause."""

    action: ResolutionAction
    count: int
    total: int
    note: str


class QueueResponse(BaseModel):
    exceptions: list[QueueItem]
    precedents: dict[str, Precedent]
    total: int
    exception_items: int
    review_items: int
    causes: Causes
    run_id: str
    source: DataSource


class Match(BaseModel):
    match_id: str
    txn_ids: list[str]
    match_stage: str
    confidence_score: float
    rule_or_model: str


class MatchesResponse(BaseModel):
    matches: list[Match]
    total: int
    run_id: str
    source: DataSource


class ResolveRequest(BaseModel):
    action: ResolutionAction
    note: str = Field(default="", max_length=1000)
    resolved_by: str = Field(default="", max_length=100)


class ResolveResponse(Resolution):
    match_id: str


class ChatRequest(BaseModel):
    message: str = Field(max_length=2000)
    session_id: str | None = Field(
        default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$"
    )


class ChatResponse(BaseModel):
    reply: str


class FilePreview(BaseModel):
    filename: str
    detected_type: Literal["ledger", "settlement", "bank"] | None
    missing_columns: dict[str, list[str]]
    headers: list[str]
    row_count: int
    size: int
    error: str | None = None


class PreviewResponse(BaseModel):
    files: list[FilePreview]


class JobResponse(BaseModel):
    job_id: str
    status: str
    message: str


class SkippedRow(BaseModel):
    line: int
    reason: str


class SourceReport(BaseModel):
    source: Literal["ledger", "settlement", "bank"]
    rows_read: int
    rows_ingested: int
    rows_skipped: int
    issues: list[SkippedRow]


class AuditOutcome(BaseModel):
    run_id: str
    persisted: bool
    records_written: int
    problem: str = ""


class JobResult(BaseModel):
    total_events: int
    auto_matched_count: int
    review_count: int
    exception_count: int
    match_rate: float
    total_records: int
    queue_records: int
    exception_items: int
    review_items: int
    causes: Causes
    exposure_paise: int
    processing_time_ms: float
    explained_by_llm: int
    ingestion: list[SourceReport]
    audit: AuditOutcome


class JobStatusResponse(BaseModel):
    job_id: str
    status: Literal["pending", "processing", "completed", "failed"]
    progress: int
    message: str
    result: JobResult | None = None
    error: str | None = None
