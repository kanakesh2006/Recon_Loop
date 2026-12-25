"""Supabase audit client.

Appends every pipeline run, MatchRecord and human resolution to the recon_runs /
audit_log / resolution_log tables (docs/schema.sql). Graceful offline mode: missing
credentials, client initialization failures, or insert failures log a warning and
report what was not written — the audit logger must never crash the pipeline.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import time

import httpx
from dotenv import load_dotenv
from supabase import Client, create_client

from backend.matching.match_record import MatchRecord

logger = logging.getLogger(__name__)

_INSERT_CHUNK = 500
_WRITE_RETRY_DELAYS = (0.5, 1, 2, 4, 8)
_NOT_CONFIGURED = "Supabase not configured: set SUPABASE_URL and SUPABASE_KEY in .env."
_PUBLIC_KEY = (
    "SUPABASE_KEY is a public key, which cannot open the audit log. Use the secret key "
    "from Supabase > Settings > API Keys."
)


def execute(query, delays=_WRITE_RETRY_DELAYS, retry_on=(httpx.ConnectError,)):
    """Run a query, waiting out short network outages such as a failed DNS lookup.

    By default only failures to connect are retried: nothing reached the server, so even
    an insert is safe to repeat.
    """
    for delay in delays:
        try:
            return query.execute()
        except retry_on as exc:
            logger.info("Supabase not reachable (%s); retrying in %ss", exc, delay)
            time.sleep(delay)
    return query.execute()


def is_public_key(key: str) -> bool:
    """True for keys that row level security shuts out: publishable, or legacy anon."""
    if key.startswith("sb_publishable_"):
        return True
    try:
        payload = key.split(".")[1]
        claims = json.loads(
            base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        )
        return claims.get("role") == "anon"
    except (IndexError, ValueError, AttributeError):
        return False


class AuditLogger:
    def __init__(self, url: str | None = None, key: str | None = None):
        load_dotenv()
        resolved_url = (url or os.getenv("SUPABASE_URL", "") or "").strip()
        resolved_key = (key or os.getenv("SUPABASE_KEY", "") or "").strip()
        self.client: Client | None = None
        self.problem = ""
        if not resolved_url or not resolved_key:
            self.problem = _NOT_CONFIGURED
        elif is_public_key(resolved_key):
            # Reads would come back empty instead of failing, which looks like lost data.
            self.problem = _PUBLIC_KEY
        if self.problem:
            logger.warning("%s The audit log is offline.", self.problem)
            return
        try:
            self.client = create_client(resolved_url, resolved_key)
        except Exception as exc:
            self.problem = "Supabase rejected SUPABASE_URL or SUPABASE_KEY; check .env."
            logger.warning("%s The audit log is offline: %s", self.problem, exc)

    @property
    def is_connected(self) -> bool:
        """Credentials were accepted locally; the server may still be unreachable."""
        return self.client is not None

    def create_run(self, stats: dict, seed: int | None = None) -> str | None:
        """Insert a recon_runs row; returns the generated run_id or None."""
        if not self.client:
            return None
        row = {
            "seed": seed,
            "total_events": int(stats.get("total_events", 0) or 0),
            "auto_matched_count": int(stats.get("auto_matched_count", 0) or 0),
            "review_count": int(stats.get("review_count", 0) or 0),
            "exception_count": int(stats.get("exception_count", 0) or 0),
            "match_rate": float(stats.get("match_rate", 0.0) or 0.0),
            "processing_time_ms": float(stats.get("processing_time_ms", 0.0) or 0.0),
        }
        try:
            response = execute(self.client.table("recon_runs").insert(row))
            data = getattr(response, "data", None)
            return data[0].get("run_id") if isinstance(data, list) and data else None
        except Exception as exc:
            logger.warning("Failed to insert recon_runs row: %s", exc)
            return None

    def write_batch(self, records: list[MatchRecord], run_id: str | None = None) -> int:
        """Append MatchRecords to audit_log in chunks; returns how many were written."""
        if not self.client:
            return 0
        written = 0
        for start in range(0, len(records), _INSERT_CHUNK):
            rows = [
                self.to_row(record, run_id)
                for record in records[start : start + _INSERT_CHUNK]
            ]
            try:
                execute(self.client.table("audit_log").insert(rows))
            except Exception as exc:
                logger.warning(
                    "audit_log insert failed after %d of %d records: %s",
                    written,
                    len(records),
                    exc,
                )
                break
            written += len(rows)
        return written

    def write_resolution(self, resolution: dict) -> bool:
        if not self.client:
            return False
        try:
            execute(self.client.table("resolution_log").insert(resolution))
            return True
        except Exception as exc:
            logger.warning("Failed to insert resolution_log row: %s", exc)
            return False

    @staticmethod
    def to_row(record: MatchRecord, run_id: str | None) -> dict:
        details = dict(record.details)
        if record.explanation_confidence is not None:
            details["explanation_confidence"] = record.explanation_confidence
        return {
            "match_id": record.match_id,
            "run_id": run_id,
            "txn_ids": list(record.txn_ids),
            "match_stage": record.match_stage,
            "confidence_score": round(float(record.confidence_score), 3),
            "status": record.status,
            "rule_or_model": record.rule_or_model,
            "matched_at": record.timestamp.isoformat(),
            "explanation": record.explanation,
            # A real JSON object: a pre-serialized string would land in the JSONB
            # column as a string scalar and be unusable from SQL or the dashboard.
            "details": json.loads(json.dumps(details, default=str)),
        }
