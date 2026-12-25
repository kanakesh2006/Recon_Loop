"""Run statistics, matches, the review queue, and human resolutions."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query

from backend.api.dependencies import get_repository
from backend.api.schemas import (
    MatchesResponse,
    QueueResponse,
    ResolveRequest,
    ResolveResponse,
    StatsResponse,
)
from backend.audit.repository import RunRepository

router = APIRouter(prefix="/api", tags=["dashboard"])
Repository = Annotated[RunRepository, Depends(get_repository)]


@router.get("/stats", response_model=StatsResponse)
def read_stats(repository: Repository):
    return repository.latest_run()


@router.get("/exceptions", response_model=QueueResponse)
def read_exceptions(
    repository: Repository,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Open items of the latest run only, exceptions before reviews."""
    return repository.queue(limit, offset)


@router.get("/matches", response_model=MatchesResponse)
def read_matches(
    repository: Repository,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    """Orders of the latest run that matched, with the rows and rule behind each."""
    return repository.matches(limit, offset)


@router.post("/exceptions/{match_id}/resolve", response_model=ResolveResponse)
def resolve_exception(match_id: UUID, body: ResolveRequest, repository: Repository):
    """Record a human decision. `resolved_by` is self-declared: the API has no login."""
    return repository.resolve(
        str(match_id), body.action, body.note.strip(), body.resolved_by.strip()
    )
