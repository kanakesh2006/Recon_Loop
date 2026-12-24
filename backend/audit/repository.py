"""Read/write access to reconciliation runs, with an in-memory fallback.

Supabase is the system of record. The most recent run is also held in memory so the
dashboard keeps working when Supabase is unconfigured or unreachable. Every read says
which of the two it came from; the fallback is never presented as audited data.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from backend.audit.supabase_client import AuditLogger
from backend.matching.pipeline import MatchingResult

logger = logging.getLogger(__name__)

OPEN_STATUSES = ("exception", "needs_review")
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
        }

    def resolve(
        self, match_id: str, action: ResolutionAction, note: str, resolved_by: str
    ) -> dict:
        """Append a human decision. The match record itself is never modified."""
        row, source = self._find_open(match_id)
        resolution = {
            "match_id": match_id,
            "run_id": row.get("run_id"),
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
        with self._lock:
            self._resolutions[match_id] = resolution
        return {**resolution, "persisted": persisted}

    # ------------------------------------------------------------------- reads

    def latest_run(self) -> dict:
        run, source = self._latest()
        return {**run, "source": source}

    def queue(self, limit: int, offset: int = 0) -> dict:
        """Open items of the latest run, exceptions first, with their resolutions."""
        run, source = self._latest()
        with self._lock:
            local_rows, resolutions = self._rows, dict(self._resolutions)
        if source == "memory":
            rows, total = local_rows[offset : offset + limit], len(local_rows)
        else:
            rows, total = self._remote_queue(run["run_id"], limit, offset)
            resolutions |= self._remote_resolutions([row["match_id"] for row in rows])
        return {
            "exceptions": [_present(row, resolutions) for row in rows],
            "total": total,
            "run_id": run["run_id"],
            "source": source,
        }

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
            raise StoreUnavailable(
                "Supabase not configured: set SUPABASE_URL and SUPABASE_KEY in .env"
            )
        return self.audit.client

    def _query(self, build):
        client = self._client()
        try:
            return build(client).execute()
        except Exception as exc:
            logger.warning("Supabase query failed: %s", exc)
            raise StoreUnavailable("The audit database could not be reached.") from exc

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
            lambda c: c.table("audit_log")
            .select("*", count="exact")
            .eq("run_id", run_id)
            .in_("status", list(OPEN_STATUSES))
            .order("status")  # "exception" sorts before "needs_review"
            .order("match_id")
            .range(offset, offset + limit - 1)
        )
        rows = response.data or []
        return rows, response.count if response.count is not None else len(rows)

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
            .select("match_id,run_id,status")
            .eq("match_id", match_id)
            .in_("status", list(OPEN_STATUSES))
            .limit(1)
        )
        if not response.data:
            raise NotFound("No open item with that match_id.")
        return response.data[0], "supabase"


def _present(row: dict, resolutions: dict[str, dict]) -> dict:
    """Shape a stored row for the API, tolerating rows written by older versions."""
    details = row.get("details") or {}
    if isinstance(details, str):
        try:
            details = json.loads(details)
        except json.JSONDecodeError:
            details = {}
    return {
        **row,
        "details": details,
        "explanation_confidence": details.get("explanation_confidence"),
        "resolution": resolutions.get(row["match_id"]),
    }
