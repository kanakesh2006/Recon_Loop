"""Three-way match assembler.

Merges ledger<->settlement matches with settlement-side matches (exact SB,
bundled, or fuzzy SB) that share a settlement txn_id. Fully linked chains
become one record; chains missing one side become 2-way records routed to
needs_review. Works for any SB-stage records, so the pipeline can assemble
once after all settlement-side matching has run.
"""

from __future__ import annotations

from backend.ingestion.canonical import CanonicalTransaction
from backend.matching.fuzzy_matcher import BUNDLED_RULE
from backend.matching.match_record import MatchRecord, build_match_record

TWO_WAY_CONFIDENCE = 0.8
REVERSAL_RULE = "chargeback_reversal"
REVERSAL_CONFIDENCE = 0.4  # certain link, but the money went back: an exception


def _ordered_txn_ids(txn_ids: list[str]) -> list[str]:
    ordered: list[str] = []
    for prefix in ("led_", "stl_", "bnk_"):
        for txn_id in txn_ids:
            if txn_id.startswith(prefix) and txn_id not in ordered:
                ordered.append(txn_id)
    return ordered + [t for t in txn_ids if t not in ordered]


def assemble_three_way_matches(
    ls_matches: list[MatchRecord],
    sb_matches: list[MatchRecord],
) -> list[MatchRecord]:
    sb_by_settlement: dict[str, MatchRecord] = {}
    for sb in sb_matches:
        for txn_id in sb.txn_ids:
            if txn_id.startswith("stl_"):
                sb_by_settlement[txn_id] = sb

    grouped: dict[str, list[MatchRecord]] = {}
    unpaired_ls: list[MatchRecord] = []
    for ls in ls_matches:
        settlement_ids = [t for t in ls.txn_ids if t.startswith("stl_")]
        sb = sb_by_settlement.get(settlement_ids[0]) if settlement_ids else None
        if sb is not None:
            grouped.setdefault(sb.match_id, []).append(ls)
        else:
            unpaired_ls.append(ls)

    records: list[MatchRecord] = []
    for sb in sb_matches:
        group = grouped.get(sb.match_id, [])
        if not group:
            records.append(
                build_match_record(
                    txn_ids=_ordered_txn_ids(sb.txn_ids),
                    match_stage=sb.match_stage,
                    confidence_score=min(TWO_WAY_CONFIDENCE, sb.confidence_score),
                    rule_or_model=sb.rule_or_model,
                    status="needs_review",
                    details=dict(sb.details),
                )
            )
            continue

        linked = {txn_id for ls in group for txn_id in ls.txn_ids}
        unlinked = [t for t in sb.txn_ids if t.startswith("stl_") and t not in linked]
        if unlinked and sb.rule_or_model == BUNDLED_RULE:
            # The payout covers money that no order explains: report it on its own
            # instead of letting the rest of the bundle carry it through.
            bank_ids = [t for t in sb.txn_ids if t.startswith("bnk_")]
            sb = sb.model_copy(
                update={"txn_ids": [t for t in sb.txn_ids if t not in unlinked]}
            )
            records += [
                build_match_record(
                    txn_ids=[settlement_id],
                    match_stage=sb.match_stage,
                    confidence_score=TWO_WAY_CONFIDENCE,
                    rule_or_model=sb.rule_or_model,
                    status="needs_review",
                    details={"utr": sb.details.get("utr"), "paid_within": bank_ids},
                )
                for settlement_id in unlinked
            ]

        components = [*group, sb]
        txn_ids: list[str] = []
        for record in components:
            txn_ids.extend(record.txn_ids)
        confidence = min(record.confidence_score for record in components)
        stage = (
            "fuzzy" if any(r.match_stage == "fuzzy" for r in components) else "exact"
        )
        rule = "+".join(dict.fromkeys(r.rule_or_model for r in components))
        details: dict = {}
        for record in components:
            for key, value in record.details.items():
                details.setdefault(key, value)
        records.append(
            build_match_record(
                txn_ids=_ordered_txn_ids(txn_ids),
                match_stage=stage,
                confidence_score=confidence,
                rule_or_model=rule,
                details=details,
            )
        )

    for ls in unpaired_ls:
        records.append(
            build_match_record(
                txn_ids=_ordered_txn_ids(ls.txn_ids),
                match_stage=ls.match_stage,
                confidence_score=min(TWO_WAY_CONFIDENCE, ls.confidence_score),
                rule_or_model=ls.rule_or_model,
                status="needs_review",
                details=dict(ls.details),
            )
        )
    return records


def attach_reversals(
    open_ledger: list[CanonicalTransaction],
    records: list[MatchRecord],
    transactions: dict[str, CanonicalTransaction],
) -> tuple[list[CanonicalTransaction], list[MatchRecord]]:
    """Join an order that was charged back to its reversal, so one case is one item.

    Returns the ledger rows still open and the updated records.
    """
    claimed = {txn_id for record in records for txn_id in record.txn_ids}
    reversals: dict[str, list[list[str]]] = {}
    for record in records:
        settlements = [transactions[t] for t in record.txn_ids if t[:4] == "stl_"]
        has_order = any(t.startswith("led_") for t in record.txn_ids)
        if len(settlements) == 1 and not has_order:
            if settlements[0].txn_type == "chargeback":
                reversals.setdefault(settlements[0].reference, []).append(
                    record.txn_ids
                )
    for txn in transactions.values():
        if txn.txn_type == "chargeback" and txn.source == "settlement":
            if txn.txn_id not in claimed:
                reversals.setdefault(txn.reference, []).append([txn.txn_id])

    still_open: list[CanonicalTransaction] = []
    joined: list[MatchRecord] = []
    absorbed: set[str] = set()
    for order in open_ledger:
        found = reversals.get(order.reference)
        if order.txn_type != "payment" or order.is_duplicate or not found:
            still_open.append(order)
            continue
        reversal_ids = min(found, key=lambda ids: (transactions[ids[0]].date, ids[0]))
        found.remove(reversal_ids)
        absorbed.update(reversal_ids)
        joined.append(
            build_match_record(
                txn_ids=[order.txn_id, *reversal_ids],
                match_stage="exact",
                confidence_score=REVERSAL_CONFIDENCE,
                rule_or_model=REVERSAL_RULE,
                status="exception",
            )
        )
    kept = [r for r in records if not absorbed.intersection(r.txn_ids)]
    return still_open, kept + joined
