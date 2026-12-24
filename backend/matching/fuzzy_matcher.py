"""Stage 2 — fuzzy matching on unmatched residuals.

Four passes live here:
- match_bundled_payouts: N settlements sharing one UTR vs one summed bank
  credit (one-to-many).
- fuzzy_match_residuals: settlement <-> bank via rapidfuzz UTR similarity with
  amount-tolerance and date-window bands (catches rounding_diff, date drift
  on the bank side, ref_typo).
- match_utr_breaks: settlements and bank rows that share a UTR but disagree on
  the amount or date. Linking them turns two unexplained orphans into one break
  with a known variance.
- fuzzy_match_ledger_settlement: ledger <-> settlement residuals where the
  reference key matched exactly but the exact window/type rules failed
  (settlement date drift beyond the exact window, partial-refund type
  mismatch). Chargeback reversals are never paired here.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from decimal import Decimal

from rapidfuzz import fuzz

from backend.ingestion.canonical import CanonicalTransaction

from .exact_matcher import sb_types_compatible, settlement_utr
from .match_record import MatchRecord, build_match_record
from .utils import amount_diff_paise, date_diff_days, extract_utr

FUZZY_SB_RULE = "fuzzy_utr_amount_date"
BUNDLED_RULE = "bundled_payout_utr"
UTR_AMOUNT_BREAK_RULE = "utr_amount_mismatch"
UTR_DATE_GAP_RULE = "utr_date_gap"
LS_DATE_WINDOW_RULE = "fuzzy_ls_ref_date_window"
LS_PARTIAL_REFUND_RULE = "fuzzy_ls_ref_partial_refund"

DEFAULT_AMOUNT_TOLERANCE_PAISE = 200
DEFAULT_DATE_TOLERANCE_DAYS = 5
DEFAULT_REF_SIMILARITY_THRESHOLD = 80.0
DEFAULT_BUNDLE_TOLERANCE_PAISE = 100
DEFAULT_LS_DATE_WINDOW_DAYS = 30
BUNDLE_CONFIDENCE = 0.95
LS_DATE_WINDOW_CONFIDENCE = 0.9
LS_PARTIAL_REFUND_CONFIDENCE = 0.88
BUNDLE_FUZZY_THRESHOLD = 90.0

# UTRs issued by one bank on one day share 13 of 22 characters, so about 5% of
# unrelated pairs score above 80. A one- or two-character typo scores above 90.
STRONG_REF_SIMILARITY = 90.0
WEAK_REF_CONFIDENCE_CAP = 0.8
# An identical UTR settles identity, so a difference inside the tolerance is rounding.
EXACT_REF_CONFIDENCE_FLOOR = 0.9
AMBIGUITY_MARGIN = 0.03
AMBIGUOUS_CONFIDENCE_CAP = 0.7
UTR_AMOUNT_BREAK_CONFIDENCE = 0.4
UTR_DATE_GAP_CONFIDENCE = 0.7


def fuzzy_match_residuals(
    unmatched_settlements: list[CanonicalTransaction],
    unmatched_bank: list[CanonicalTransaction],
    amount_tolerance_paise: int = DEFAULT_AMOUNT_TOLERANCE_PAISE,
    date_tolerance_days: int = DEFAULT_DATE_TOLERANCE_DAYS,
    ref_similarity_threshold: float = DEFAULT_REF_SIMILARITY_THRESHOLD,
) -> tuple[list[MatchRecord], list[CanonicalTransaction], list[CanonicalTransaction]]:
    """Pair residuals best-first, so input order never decides who gets a bank row.

    Weak or ambiguous references are still linked, but capped below the
    auto-match threshold so a human confirms them.
    """
    bank_by_amount = sorted(unmatched_bank, key=lambda bank: bank.amount)
    amounts = [bank.amount for bank in bank_by_amount]

    candidates: list[tuple[float, int, int, dict]] = []
    for s_index, settlement in enumerate(unmatched_settlements):
        utr = settlement_utr(settlement)
        if not utr:
            continue
        low = bisect_left(amounts, settlement.amount - amount_tolerance_paise)
        high = bisect_right(amounts, settlement.amount + amount_tolerance_paise)
        for b_index in range(low, high):
            bank = bank_by_amount[b_index]
            days_diff = date_diff_days(settlement.date, bank.date)
            if days_diff > date_tolerance_days:
                continue
            if not sb_types_compatible(settlement, bank):
                continue
            similarity = fuzz.ratio(utr, extract_utr(bank.reference) or "")
            if similarity < ref_similarity_threshold:
                continue
            amount_diff = amount_diff_paise(settlement.amount, bank.amount)
            confidence = (
                0.5 * similarity / 100.0
                + 0.3 * (1.0 - float(amount_diff) / amount_tolerance_paise)
                + 0.2 * (1.0 - days_diff / date_tolerance_days)
            )
            if similarity == 100.0:
                confidence = max(confidence, EXACT_REF_CONFIDENCE_FLOOR)
            details = {
                "utr_similarity": round(similarity, 2),
                "amount_diff_paise": int(amount_diff),
                "date_diff_days": days_diff,
            }
            candidates.append((confidence, s_index, b_index, details))

    by_settlement: dict[int, list[float]] = defaultdict(list)
    by_bank: dict[int, list[float]] = defaultdict(list)
    for confidence, s_index, b_index, _ in candidates:
        by_settlement[s_index].append(confidence)
        by_bank[b_index].append(confidence)

    matches: list[MatchRecord] = []
    used_settlements: set[int] = set()
    used_bank: set[int] = set()
    for confidence, s_index, b_index, details in sorted(
        candidates, key=lambda c: (-c[0], c[1], c[2])
    ):
        if s_index in used_settlements or b_index in used_bank:
            continue
        used_settlements.add(s_index)
        used_bank.add(b_index)

        floor = confidence - AMBIGUITY_MARGIN
        rivals = (
            sum(score >= floor for score in by_settlement[s_index])
            + sum(score >= floor for score in by_bank[b_index])
            - 2
        )
        if details["utr_similarity"] < STRONG_REF_SIMILARITY:
            confidence = min(confidence, WEAK_REF_CONFIDENCE_CAP)
            details["weak_reference"] = True
        if rivals > 0:
            confidence = min(confidence, AMBIGUOUS_CONFIDENCE_CAP)
            details["ambiguous_candidates"] = rivals
        matches.append(
            build_match_record(
                txn_ids=[
                    unmatched_settlements[s_index].txn_id,
                    bank_by_amount[b_index].txn_id,
                ],
                match_stage="fuzzy",
                confidence_score=round(confidence, 4),
                rule_or_model=FUZZY_SB_RULE,
                details=details,
            )
        )

    used_bank_ids = {bank_by_amount[index].txn_id for index in used_bank}
    return (
        matches,
        [s for i, s in enumerate(unmatched_settlements) if i not in used_settlements],
        [b for b in unmatched_bank if b.txn_id not in used_bank_ids],
    )


def _group_by_utr(
    settlements: list[CanonicalTransaction],
) -> dict[str, list[CanonicalTransaction]]:
    groups: dict[str, list[CanonicalTransaction]] = defaultdict(list)
    for settlement in settlements:
        utr = settlement_utr(settlement)
        if utr:
            groups[utr].append(settlement)
    return groups


def match_bundled_payouts(
    unmatched_settlements: list[CanonicalTransaction],
    unmatched_bank: list[CanonicalTransaction],
    amount_tolerance_paise: int = DEFAULT_BUNDLE_TOLERANCE_PAISE,
) -> tuple[list[MatchRecord], list[CanonicalTransaction], list[CanonicalTransaction]]:
    available = list(unmatched_bank)
    matches: list[MatchRecord] = []
    consumed_settlement_ids: set[str] = set()

    for utr, group in _group_by_utr(unmatched_settlements).items():
        if len(group) < 2:
            continue
        total = sum((s.amount for s in group), Decimal("0"))
        best: tuple[float, CanonicalTransaction] | None = None
        for candidate in available:
            if amount_diff_paise(total, candidate.amount) > amount_tolerance_paise:
                continue
            if not all(sb_types_compatible(s, candidate) for s in group):
                continue
            score = fuzz.ratio(utr, extract_utr(candidate.reference) or "")
            if score >= BUNDLE_FUZZY_THRESHOLD and (best is None or score > best[0]):
                best = (score, candidate)
        if best is None:
            continue

        bank = best[1]
        consumed_settlement_ids.update(s.txn_id for s in group)
        available.remove(bank)
        matches.append(
            build_match_record(
                txn_ids=[s.txn_id for s in group] + [bank.txn_id],
                match_stage="fuzzy",
                confidence_score=BUNDLE_CONFIDENCE,
                rule_or_model=BUNDLED_RULE,
                details={
                    "utr": utr,
                    "settlement_count": len(group),
                    "summed_net_paise": int(total),
                    "amount_diff_paise": int(amount_diff_paise(total, bank.amount)),
                },
            )
        )

    remaining_settlements = [
        s for s in unmatched_settlements if s.txn_id not in consumed_settlement_ids
    ]
    return matches, remaining_settlements, available


def match_utr_breaks(
    unmatched_settlements: list[CanonicalTransaction],
    unmatched_bank: list[CanonicalTransaction],
    amount_tolerance_paise: int = DEFAULT_AMOUNT_TOLERANCE_PAISE,
) -> tuple[list[MatchRecord], list[CanonicalTransaction], list[CanonicalTransaction]]:
    """Link residuals sharing an exact UTR, scored so they can never auto-match."""
    bank_by_utr: dict[str, list[CanonicalTransaction]] = defaultdict(list)
    for bank in unmatched_bank:
        utr = extract_utr(bank.reference)
        if utr:
            bank_by_utr[utr].append(bank)

    matches: list[MatchRecord] = []
    consumed: set[str] = set()
    for utr, group in _group_by_utr(unmatched_settlements).items():
        total = sum((s.amount for s in group), Decimal("0"))
        compatible = [
            bank
            for bank in bank_by_utr.get(utr, [])
            if all(sb_types_compatible(s, bank) for s in group)
        ]
        if not compatible:
            continue
        bank = min(compatible, key=lambda b: amount_diff_paise(total, b.amount))
        diff = amount_diff_paise(total, bank.amount)
        is_amount_break = diff > amount_tolerance_paise
        txn_ids = [s.txn_id for s in group] + [bank.txn_id]
        consumed.update(txn_ids)
        matches.append(
            build_match_record(
                txn_ids=txn_ids,
                match_stage="fuzzy",
                confidence_score=(
                    UTR_AMOUNT_BREAK_CONFIDENCE
                    if is_amount_break
                    else UTR_DATE_GAP_CONFIDENCE
                ),
                rule_or_model=(
                    UTR_AMOUNT_BREAK_RULE if is_amount_break else UTR_DATE_GAP_RULE
                ),
                details={
                    "utr": utr,
                    "settled_paise": int(total),
                    "banked_paise": int(bank.amount),
                    "amount_diff_paise": int(diff),
                    "date_diff_days": max(
                        date_diff_days(s.date, bank.date) for s in group
                    ),
                },
            )
        )
    return (
        matches,
        [s for s in unmatched_settlements if s.txn_id not in consumed],
        [b for b in unmatched_bank if b.txn_id not in consumed],
    )


def fuzzy_match_ledger_settlement(
    unmatched_ledger: list[CanonicalTransaction],
    unmatched_settlements: list[CanonicalTransaction],
    date_window_days: int = DEFAULT_LS_DATE_WINDOW_DAYS,
) -> tuple[list[MatchRecord], list[CanonicalTransaction], list[CanonicalTransaction]]:
    by_ref: dict[str, list[CanonicalTransaction]] = defaultdict(list)
    for settlement in unmatched_settlements:
        by_ref[settlement.reference].append(settlement)

    matches: list[MatchRecord] = []
    consumed_settlement_ids: set[str] = set()
    remaining_ledger: list[CanonicalTransaction] = []

    for led in unmatched_ledger:
        found: CanonicalTransaction | None = None
        details: dict | None = None
        rule = ""
        confidence = 0.0
        for settlement in by_ref.get(led.reference, []):
            if settlement.txn_id in consumed_settlement_ids:
                continue
            lag_days = (settlement.date - led.date).days
            if settlement.txn_type == "chargeback":
                continue
            if not 0 <= lag_days <= date_window_days:
                continue
            if led.txn_type == "payment" and settlement.txn_type == "refund":
                found = settlement
                rule = LS_PARTIAL_REFUND_RULE
                confidence = LS_PARTIAL_REFUND_CONFIDENCE
                details = {
                    "type_mismatch": "ledger_payment_vs_settlement_refund",
                    "date_diff_days": lag_days,
                }
                break
            if led.txn_type == settlement.txn_type:
                found = settlement
                rule = LS_DATE_WINDOW_RULE
                confidence = LS_DATE_WINDOW_CONFIDENCE
                details = {"date_diff_days": lag_days}
                break
        if found is not None:
            consumed_settlement_ids.add(found.txn_id)
            matches.append(
                build_match_record(
                    txn_ids=[led.txn_id, found.txn_id],
                    match_stage="fuzzy",
                    confidence_score=confidence,
                    rule_or_model=rule,
                    details=details,
                )
            )
        else:
            remaining_ledger.append(led)

    remaining_settlements = [
        s for s in unmatched_settlements if s.txn_id not in consumed_settlement_ids
    ]
    return matches, remaining_ledger, remaining_settlements
