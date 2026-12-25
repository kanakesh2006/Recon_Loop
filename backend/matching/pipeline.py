"""Matching pipeline orchestrator (LS = ledger to settlement, SB = settlement to bank).

Sequence: ingest -> LS exact -> SB exact -> bundled payouts -> SB fuzzy -> UTR breaks ->
LS fuzzy -> assemble -> reconcile amounts -> attach chargebacks -> route -> diagnose ->
stats. Assembly runs once, after all settlement-side matching, so each event chain
becomes exactly one record.
"""

from __future__ import annotations

from collections import Counter
from time import perf_counter

from pydantic import BaseModel, Field

from backend.ingestion.bank_mapper import ingest_bank
from backend.ingestion.canonical import CanonicalTransaction
from backend.ingestion.common import IngestionReport
from backend.ingestion.ledger_mapper import ingest_ledger
from backend.ingestion.settlement_mapper import ingest_settlement

from .amounts import reconcile_amounts
from .confidence import route_matches
from .diagnosis import Diagnoser
from .events import best_status_by_order
from .exact_matcher import exact_match_ledger_settlement, exact_match_settlement_bank
from .fuzzy_matcher import (
    fuzzy_match_ledger_settlement,
    fuzzy_match_residuals,
    match_bundled_payouts,
    match_utr_breaks,
)
from .match_record import MatchRecord
from .three_way import assemble_three_way_matches, attach_reversals


class MatchingResult(BaseModel):
    auto_matched: list[MatchRecord] = Field(default_factory=list)
    needs_review: list[MatchRecord] = Field(default_factory=list)
    exceptions: list[MatchRecord] = Field(default_factory=list)
    stats: dict = Field(default_factory=dict)
    transactions: list[CanonicalTransaction] = Field(default_factory=list)
    ingestion: list[dict] = Field(default_factory=list)

    @property
    def records(self) -> list[MatchRecord]:
        return self.auto_matched + self.needs_review + self.exceptions

    @property
    def queue(self) -> list[MatchRecord]:
        """Records a human still has to look at: exceptions, then largest amounts."""
        return self.exceptions + self.needs_review


def run_matching_pipeline(
    ledger_path: str,
    settlement_path: str,
    bank_path: str,
) -> MatchingResult:
    started = perf_counter()

    reports = [IngestionReport(name) for name in ("ledger", "settlement", "bank")]
    ledger = ingest_ledger(ledger_path, reports[0])
    settlements = ingest_settlement(settlement_path, reports[1])
    bank_txns = ingest_bank(bank_path, reports[2])
    transactions = ledger + settlements + bank_txns

    ls_matches, open_ledger, ls_open_settlements = exact_match_ledger_settlement(
        ledger, settlements
    )
    sb_exact, open_settlements, open_bank = exact_match_settlement_bank(
        settlements, bank_txns
    )
    bundled, open_settlements, open_bank = match_bundled_payouts(
        open_settlements, open_bank
    )
    sb_fuzzy, open_settlements, open_bank = fuzzy_match_residuals(
        open_settlements, open_bank
    )
    sb_breaks, _, _ = match_utr_breaks(open_settlements, open_bank)
    ls_fuzzy, open_ledger, _ = fuzzy_match_ledger_settlement(
        open_ledger, ls_open_settlements
    )

    assembled = assemble_three_way_matches(
        ls_matches + ls_fuzzy, sb_exact + bundled + sb_fuzzy + sb_breaks
    )
    by_id = {txn.txn_id: txn for txn in transactions}
    reconcile_amounts(assembled, by_id)
    open_ledger, assembled = attach_reversals(open_ledger, assembled, by_id)

    claimed = {txn_id for record in assembled for txn_id in record.txn_ids}
    auto_matched, needs_review, exceptions = route_matches(
        assembled,
        open_ledger,
        [s for s in settlements if s.txn_id not in claimed],
        [b for b in bank_txns if b.txn_id not in claimed],
        linked_orders={t.reference for t in ledger if t.txn_id in claimed},
    )
    diagnoser = Diagnoser(transactions)
    for bucket in (needs_review, exceptions):
        for record in bucket:
            diagnoser.annotate(record)
        bucket.sort(key=lambda r: (-r.details["exposure_paise"], r.txn_ids))

    result = MatchingResult(
        auto_matched=auto_matched,
        needs_review=needs_review,
        exceptions=exceptions,
        transactions=transactions,
        ingestion=[report.to_dict() for report in reports],
    )
    result.stats = _event_stats(result, (perf_counter() - started) * 1000)
    return result


def _event_stats(result: MatchingResult, elapsed_ms: float) -> dict:
    """Counts per ledger order, so the three buckets always sum to total_events."""
    references = {
        t.txn_id: t.reference for t in result.transactions if t.source == "ledger"
    }
    statuses = Counter(best_status_by_order(result.records, references).values())
    total = sum(statuses.values())
    return {
        "total_events": total,
        "auto_matched_count": statuses["auto_matched"],
        "review_count": statuses["needs_review"],
        "exception_count": statuses["exception"],
        "match_rate": round(statuses["auto_matched"] / total, 4) if total else 0.0,
        "total_records": len(result.records),
        "queue_records": len(result.queue),
        "exception_items": len(result.exceptions),
        "review_items": len(result.needs_review),
        "causes": {
            status: dict(Counter(r.details["root_cause"] for r in records))
            for status, records in (
                ("exception", result.exceptions),
                ("needs_review", result.needs_review),
            )
        },
        "exposure_paise": sum(
            record.details.get("exposure_paise", 0) for record in result.exceptions
        ),
        "processing_time_ms": round(elapsed_ms, 2),
    }
