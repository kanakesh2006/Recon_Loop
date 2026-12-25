"""Stage 1 — exact matchers.

Ledger <-> Settlement joins on `reference` (order_id = txn_ref). Amounts are
NOT compared here: ledger amounts are gross, settlement amounts are net of
fees, so a difference is expected (amounts.py verifies it once chains are built). Settlement <-> Bank joins on UTR (extracted
from the bank reference string); amounts must be equal for a 1:1 match.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable

from backend.ingestion.canonical import CanonicalTransaction
from backend.ingestion.common import to_paise

from .match_record import MatchRecord, build_match_record
from .utils import extract_utr

LS_EXACT_RULE = "exact_ledger_settlement_ref"
SB_EXACT_RULE = "exact_settlement_bank_utr"
MAX_EXACT_LAG_DAYS = 2


def settlement_utr(settlement: CanonicalTransaction) -> str:
    return str(settlement.raw_record.get("utr_number", "") or "").strip()


def sb_types_compatible(
    settlement: CanonicalTransaction, bank: CanonicalTransaction
) -> bool:
    """Bank credits (payment) settle payments and (net-of-refund) refunds.
    Bank debits pair with chargeback reversals. Money must move the same way."""
    if settlement.direction != bank.direction:
        return False
    if bank.txn_type == "payment":
        return settlement.txn_type in ("payment", "refund")
    if bank.txn_type == "chargeback":
        return settlement.txn_type == "chargeback"
    if bank.txn_type == "refund":
        return settlement.txn_type == "refund"
    return False


def pair_by_reference(
    ledger: list[CanonicalTransaction],
    settlements: list[CanonicalTransaction],
    fit: Callable[[CanonicalTransaction, CanonicalTransaction], dict | None],
) -> tuple[list[MatchRecord], list[CanonicalTransaction], list[CanonicalTransaction]]:
    """Pair rows sharing a reference one to one; `fit` returns match fields or None.

    An order can appear twice in either file. Copies whose gross amounts agree pair up
    first, then the earliest settlement wins, so the order of rows never decides.
    """
    by_ref: dict[str, list[CanonicalTransaction]] = defaultdict(list)
    for settlement in sorted(settlements, key=lambda s: (s.date, s.txn_id)):
        by_ref[settlement.reference].append(settlement)

    matches: list[MatchRecord] = []
    paired: set[str] = set()
    for gross_must_agree in (True, False):
        for led in sorted(ledger, key=lambda t: (t.date, t.amount, t.txn_id)):
            if led.txn_id in paired:
                continue
            for settlement in by_ref.get(led.reference, []):
                if settlement.txn_id in paired:
                    continue
                if gross_must_agree and not _gross_agrees(led, settlement):
                    continue
                fields = fit(led, settlement)
                if fields is None:
                    continue
                paired.update((led.txn_id, settlement.txn_id))
                matches.append(
                    build_match_record([led.txn_id, settlement.txn_id], **fields)
                )
                break
    return (
        matches,
        [t for t in ledger if t.txn_id not in paired],
        [s for s in settlements if s.txn_id not in paired],
    )


def _gross_agrees(
    ledger: CanonicalTransaction, settlement: CanonicalTransaction
) -> bool:
    gross = to_paise(settlement.raw_record.get("gross_amount"))
    return gross is None or abs(gross) == ledger.amount


def exact_match_ledger_settlement(
    ledger: list[CanonicalTransaction],
    settlements: list[CanonicalTransaction],
) -> tuple[list[MatchRecord], list[CanonicalTransaction], list[CanonicalTransaction]]:
    """Match ledger rows to settlements on exact reference + type + date window.

    One ledger row consumes one settlement (duplicate entries stay unmatched and are
    flagged downstream). Pending orders and chargeback reversals legitimately find no
    partner here.
    """

    def fit(led: CanonicalTransaction, settlement: CanonicalTransaction) -> dict | None:
        lag_days = (settlement.date - led.date).days
        if led.txn_type != settlement.txn_type or not (
            0 <= lag_days <= MAX_EXACT_LAG_DAYS
        ):
            return None
        return {
            "match_stage": "exact",
            "confidence_score": 1.0,
            "rule_or_model": LS_EXACT_RULE,
        }

    return pair_by_reference(ledger, settlements, fit)


def exact_match_settlement_bank(
    settlements: list[CanonicalTransaction],
    bank_txns: list[CanonicalTransaction],
) -> tuple[list[MatchRecord], list[CanonicalTransaction], list[CanonicalTransaction]]:
    """Match settlements to bank rows on exact UTR + equal amount + type.

    Bundled payouts (N settlements sharing one UTR, one summed bank credit)
    fail the 1:1 amount check and stay unconsumed for the bundled matcher.
    """
    bank_by_utr: dict[str, list[CanonicalTransaction]] = defaultdict(list)
    for bank in bank_txns:
        utr = extract_utr(bank.reference)
        if utr:
            bank_by_utr[utr].append(bank)

    matches: list[MatchRecord] = []
    matched_bank_ids: set[str] = set()
    unmatched_settlements: list[CanonicalTransaction] = []

    for settlement in settlements:
        bank = next(
            (
                candidate
                for candidate in bank_by_utr.get(settlement_utr(settlement), [])
                if candidate.txn_id not in matched_bank_ids
                and settlement.amount == candidate.amount
                and sb_types_compatible(settlement, candidate)
            ),
            None,
        )
        if bank is not None:
            matched_bank_ids.add(bank.txn_id)
            matches.append(
                build_match_record(
                    txn_ids=[settlement.txn_id, bank.txn_id],
                    match_stage="exact",
                    confidence_score=1.0,
                    rule_or_model=SB_EXACT_RULE,
                )
            )
        else:
            unmatched_settlements.append(settlement)

    unmatched_bank = [b for b in bank_txns if b.txn_id not in matched_bank_ids]
    return matches, unmatched_settlements, unmatched_bank
