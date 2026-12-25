"""Read/write access to reconciliation runs, with an in-memory fallback.

Supabase is the system of record. The most recent run is also held in memory so the
dashboard keeps working when Supabase is unconfigured or unreachable. Every read says
which of the two it came from; the fallback is never presented as audited data.
"""

from __future__ import annotations

import json
import logging
import threading
from collections import Counter, deque
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

import httpx

from backend.audit.supabase_client import AuditLogger, execute
from backend.matching.match_record import MatchRecord
from backend.matching.pipeline import MatchingResult

logger = logging.getLogger(__name__)

OPEN_STATUSES = ("exception", "needs_review")
_MAX_PAST_DECISIONS = 200
_READ_RETRY_DELAYS = (0.5, 1, 2)
_PAGE = 1000  # the most rows Supabase returns at once
_UNREACHABLE = "The audit database could not be reached."
ResolutionAction = Literal["approved", "corrected", "written_off", "escalated"]


class StoreUnavailable(RuntimeError):
    """Supabase could not be read and there is no in-memory run to fall back on."""


class NotFound(LookupError):
    """The requested run or record does not exist."""


class RunRepository:
    def __init__(self, audit: AuditLogger | None = None):
        self.audit = audit or AuditLogger()
        self._lock = threading.Lock()
        self._run: dict | None = None
        self._rows: list[dict] = []
        self._run_is_audited = False
        self._resolutions: dict[str, dict] = {}
        self._unsaved_decisions: deque[dict] = deque(maxlen=_MAX_PAST_DECISIONS)

    # ------------------------------------------------------------------ writes

    def save(self, result: MatchingResult, seed: int | None = None) -> dict:
        """Persist a run; returns {"run_id", "persisted", "records_written"}."""
        run_id = self.audit.create_run(result.stats, seed=seed)
        written = self.audit.write_batch(result.records, run_id) if run_id else 0
        persisted = run_id is not None and written == len(result.records)
        local_id = run_id or f"local-{uuid4()}"
        with self._lock:
            self._run = {
                **result.stats,
                "run_id": local_id,
                "seed": seed,
                "started_at": datetime.now(timezone.utc).isoformat(),
            }
            self._rows = [AuditLogger.to_row(r, local_id) for r in result.queue]
            self._run_is_audited = persisted
            self._resolutions = {}
        return {
            "run_id": local_id,
            "persisted": persisted,
            "records_written": written,
            "problem": "" if persisted else self.audit.problem or _UNREACHABLE,
        }

    def resolve(
        self, match_id: str, action: ResolutionAction, note: str, resolved_by: str
    ) -> dict:
        """Append a human decision. The match record itself is never modified."""
        row, source = self._find_open(match_id)
        resolution = {
            "match_id": match_id,
            "run_id": row.get("run_id"),
            "root_cause": _details(row).get("root_cause", ""),
            "action": action,
            "note": note,
            "resolved_by": resolved_by,
            "resolved_at": datetime.now(timezone.utc).isoformat(),
        }
        persisted = source == "supabase" and self.audit.write_resolution(resolution)
        if not persisted and self._local_row(match_id) is None:
            raise StoreUnavailable(
                "The decision could not be written to the audit log."
            )
        resolution = {**resolution, "persisted": persisted}
        with self._lock:
            self._resolutions[match_id] = resolution
            if not persisted:
                self._unsaved_decisions.append(resolution)
        return resolution

    # ------------------------------------------------------------------- reads

    def latest_run(self) -> dict:
        """The latest run, whether it is safely stored, and why not if it is not."""
        run, source = self._latest()
        saved = source == "supabase" or self._run_is_audited
        notice = "" if source == "supabase" else self.audit.problem or _UNREACHABLE
        return {**run, "source": source, "saved": saved, "notice": notice}

    def records(self, run_id: str) -> list[MatchRecord]:
        """Every match record of a stored run, open items in queue order."""
        rows: list[dict] = []
        while True:
            page = self._query(
                lambda c: _in_queue_order(
                    c.table("audit_log").select("*").eq("run_id", run_id)
                ).range(len(rows), len(rows) + _PAGE - 1)
            ).data
            rows += page or []
            if len(page or []) < _PAGE:
                return [_to_record(row) for row in rows]

    def queue(self, limit: int, offset: int = 0) -> dict:
        """Open items of the latest run, exceptions first, with their resolutions."""
        run, source = self._latest()
        with self._lock:
            local_rows, resolutions = self._rows, dict(self._resolutions)
        if source == "memory":
            rows, total = local_rows[offset : offset + limit], len(local_rows)
            exceptions = sum(row["status"] == "exception" for row in local_rows)
        else:
            rows, total = self._remote_queue(run["run_id"], limit, offset)
            exceptions = self._count_exceptions(run["run_id"])
            resolutions |= self._remote_resolutions([row["match_id"] for row in rows])
        items = [_present(row, resolutions) for row in rows]
        causes = {item["details"].get("root_cause") for item in items} - {None, ""}
        return {
            "exceptions": items,
            "precedents": _summarize(self.past_decisions(causes)),
            "total": total,
            "exception_items": exceptions,
            "review_items": total - exceptions,
            "run_id": run["run_id"],
            "source": source,
        }

    def past_decisions(self, root_causes: Iterable[str]) -> list[dict]:
        """Newest decision for each item with one of these causes, across all runs."""
        causes = set(root_causes)
        with self._lock:
            found = [d for d in self._unsaved_decisions if d["root_cause"] in causes]
        if causes and self.audit.client:
            try:
                response = self._query(
                    lambda c: c.table("resolution_log")
                    .select("*")
                    .in_("root_cause", sorted(causes))
                    .order("resolved_at", desc=True)
                    .limit(_MAX_PAST_DECISIONS)
                )
                found += response.data or []
            except StoreUnavailable:
                pass  # precedents are a convenience; the queue works without them
        found.sort(key=lambda decision: str(decision["resolved_at"]), reverse=True)
        newest: dict[str, dict] = {}
        for decision in found:
            newest.setdefault(decision["match_id"], decision)
        return list(newest.values())

    def run_decisions(self, run_id: str) -> dict[str, dict]:
        """The latest decision on each item of a run, by match_id."""
        with self._lock:
            found = {
                match_id: decision
                for match_id, decision in self._resolutions.items()
                if decision["run_id"] == run_id
            }
        if self.audit.client:
            try:
                response = self._query(
                    lambda c: c.table("resolution_log")
                    .select("*")
                    .eq("run_id", run_id)
                    .order("resolved_at", desc=True)
                    .limit(_PAGE)
                )
                found |= {row["match_id"]: row for row in reversed(response.data or [])}
            except StoreUnavailable:
                pass  # decisions made on this server are still known
        return found

    def _latest(self) -> tuple[dict, str]:
        """Latest run and its source. An unaudited local run outranks older remote ones."""
        with self._lock:
            local, audited = self._run, self._run_is_audited
        if local is not None and not audited:
            return local, "memory"
        try:
            remote = self._remote_latest()
        except StoreUnavailable:
            if local is not None:
                return local, "memory"
            raise
        if remote is None:
            raise NotFound("No reconciliation runs found.")
        return remote, "supabase"

    def _client(self):
        if not self.audit.client:
            raise StoreUnavailable(self.audit.problem)
        return self.audit.client

    def _query(self, build):
        client = self._client()
        try:
            return execute(build(client), _READ_RETRY_DELAYS, (httpx.TransportError,))
        except Exception as exc:
            logger.warning("Supabase query failed: %s", exc)
            raise StoreUnavailable(_UNREACHABLE) from exc

    def _remote_latest(self) -> dict | None:
        response = self._query(
            lambda c: c.table("recon_runs")
            .select("*")
            .order("created_at", desc=True)
            .limit(1)
        )
        return response.data[0] if response.data else None

    def _remote_queue(
        self, run_id: str, limit: int, offset: int
    ) -> tuple[list[dict], int]:
        response = self._query(
            lambda c: _in_queue_order(
                c.table("audit_log")
                .select("*", count="exact")
                .eq("run_id", run_id)
                .in_("status", list(OPEN_STATUSES))
            ).range(offset, offset + limit - 1)
        )
        rows = response.data or []
        return rows, response.count if response.count is not None else len(rows)

    def _count_exceptions(self, run_id: str) -> int:
        response = self._query(
            lambda c: c.table("audit_log")
            .select("match_id", count="exact")
            .eq("run_id", run_id)
            .eq("status", "exception")
            .limit(1)
        )
        return response.count or 0

    def _remote_resolutions(self, match_ids: list[str]) -> dict[str, dict]:
        if not match_ids:
            return {}
        try:
            response = self._query(
                lambda c: c.table("resolution_log")
                .select("*")
                .in_("match_id", match_ids)
                .order("resolved_at")
            )
        except StoreUnavailable:
            # Databases created before resolution_log existed still show their queue.
            return {}
        return {row["match_id"]: row for row in response.data or []}

    def _local_row(self, match_id: str) -> dict | None:
        return next((r for r in self._rows if r["match_id"] == match_id), None)

    def _find_open(self, match_id: str) -> tuple[dict, str]:
        local = self._local_row(match_id)
        if local is not None:
            return local, "supabase" if self._run_is_audited else "memory"
        response = self._query(
            lambda c: c.table("audit_log")
            .select("match_id,run_id,status,details")
            .eq("match_id", match_id)
            .in_("status", list(OPEN_STATUSES))
            .limit(1)
        )
        if not response.data:
            raise NotFound("No open item with that match_id.")
        return response.data[0], "supabase"


def _in_queue_order(query):
    """The order of MatchingResult.queue: exceptions first, then the largest amounts."""
    return (
        query.order("status")  # "exception" sorts before "needs_review"
        .order("details->exposure_paise", desc=True, nullsfirst=False)
        .order("txn_ids")
        .order("match_id")
    )


def _to_record(row: dict) -> MatchRecord:
    return MatchRecord(
        **{k: row[k] for k in ("match_id", "txn_ids", "match_stage", "status")},
        confidence_score=row["confidence_score"],
        rule_or_model=row["rule_or_model"],
        timestamp=row["matched_at"],
        explanation=row.get("explanation") or "",
        details=_details(row),
    )


def _details(row: dict) -> dict:
    """Older versions stored details as a JSON string inside the JSONB column."""
    details = row.get("details") or {}
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except json.JSONDecodeError:
            details = {}
    return details


def _summarize(decisions: list[dict]) -> dict[str, dict]:
    """Per root cause: the most common action, how common, and its latest note."""
    by_cause: dict[str, list[dict]] = {}
    for decision in decisions:
        by_cause.setdefault(decision["root_cause"], []).append(decision)
    precedents = {}
    for cause, made in by_cause.items():
        action, count = Counter(d["action"] for d in made).most_common(1)[0]
        notes = (d["note"] for d in made if d["action"] == action and d["note"])
        precedents[cause] = {
            "action": action,
            "count": count,
            "total": len(made),
            "note": next(notes, ""),
        }
    return precedents


def _present(row: dict, resolutions: dict[str, dict]) -> dict:
    details = _details(row)
    return {
        **row,
        "details": details,
        "explanation_confidence": details.get("explanation_confidence"),
        "resolution": resolutions.get(row["match_id"]),
    }
