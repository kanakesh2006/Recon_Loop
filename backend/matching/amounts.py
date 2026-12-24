"""Amount reconciliation for matched ledger <-> settlement pairs.

The matchers join on identifiers only: ledger amounts are gross and settlement
amounts are net, so they are never equal. This module checks that the difference
is explained by fees, and pulls any pair where it is not out of auto-match. Shared
identifiers say two rows belong together, not that the money is right.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal

from backend.config import env_decimal
from backend.ingestion.canonical import CanonicalTransaction
from backend.ingestion.common import to_paise

from .match_record import MatchRecord

FindingCode = Literal[
    "currency_mismatch", "gross_mismatch", "net_mismatch", "fee_overcharge"
]

AMOUNT_TOLERANCE_PAISE = 200
AMOUNT_BREAK_CONFIDENCE = 0.4  # below the review threshold: an exception
FEE_OVERCHARGE_CONFIDENCE = 0.7  # the money adds up, but the rate needs a human


@dataclass(frozen=True)
class FeeSchedule:
    """Gateway pricing: percentage + flat fee, with tax charged on the fee."""

    percent: Decimal = Decimal("2")
    flat_paise: Decimal = Decimal("300")
    tax_percent: Decimal = Decimal("18")

    @classmethod
    def from_env(cls) -> FeeSchedule:
        return cls(
            percent=env_decimal("FEE_PERCENT", "2"),
            flat_paise=env_decimal("FEE_FLAT_RUPEES", "3") * 100,
            tax_percent=env_decimal("FEE_TAX_PERCENT", "18"),
        )

    def fee(self, gross: Decimal) -> Decimal:
        return _round(gross * self.percent / 100 + self.flat_paise)

    def tax(self, fee: Decimal) -> Decimal:
        return _round(fee * self.tax_percent / 100)


@dataclass(frozen=True)
class AmountFinding:
    code: FindingCode
    order_id: str
    expected_paise: int
    actual_paise: int

    @property
    def variance_paise(self) -> int:
        """Positive when the merchant is out of pocket."""
        if self.code == "fee_overcharge":
            return self.actual_paise - self.expected_paise
        return self.expected_paise - self.actual_paise

    @property
    def is_break(self) -> bool:
        return self.code != "fee_overcharge"

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "order_id": self.order_id,
            "expected_paise": self.expected_paise,
            "actual_paise": self.actual_paise,
            "variance_paise": self.variance_paise,
        }


def _round(value: Decimal) -> Decimal:
    return value.quantize(Decimal("1"), rounding=ROUND_HALF_UP)


def check_amounts(
    ledger: CanonicalTransaction,
    settlement: CanonicalTransaction,
    schedule: FeeSchedule,
    tolerance: int = AMOUNT_TOLERANCE_PAISE,
) -> tuple[AmountFinding | None, dict]:
    """Return (finding or None, informational details) for one matched pair."""
    raw = settlement.raw_record
    gross = to_paise(raw.get("gross_amount"))
    stated_fee = to_paise(raw.get("fee"))
    stated_tax = to_paise(raw.get("tax_on_fee"))

    def finding(code: FindingCode, expected: Decimal, actual: Decimal) -> AmountFinding:
        return AmountFinding(code, ledger.reference, int(expected), int(actual))

    if ledger.currency != settlement.currency:
        return finding("currency_mismatch", ledger.amount, settlement.amount), {}
    if gross is not None and abs(ledger.amount - abs(gross)) > tolerance:
        return finding("gross_mismatch", ledger.amount, abs(gross)), {}

    due_fee = schedule.fee(ledger.amount)
    due_total = due_fee + schedule.tax(due_fee)
    fee = due_fee if stated_fee is None else abs(stated_fee)
    tax = schedule.tax(fee) if stated_tax is None else abs(stated_tax)

    expected_net = ledger.amount - fee - tax
    shortfall = expected_net - settlement.amount
    info: dict = {}
    if settlement.txn_type == "refund":
        # The gateway declared a refund, so being short is expected; being over is not.
        if shortfall < -tolerance:
            return finding("net_mismatch", expected_net, settlement.amount), info
        info["implied_refund_paise"] = int(max(shortfall, Decimal(0)))
    elif abs(shortfall) > tolerance:
        return finding("net_mismatch", expected_net, settlement.amount), info
    elif shortfall:
        info["rounding_diff_paise"] = int(shortfall)

    if fee + tax - due_total > tolerance:
        return finding("fee_overcharge", due_total, fee + tax), info
    return None, info


def reconcile_amounts(
    records: list[MatchRecord],
    transactions: dict[str, CanonicalTransaction],
    schedule: FeeSchedule | None = None,
) -> None:
    """Downgrade, in place, every record whose ledger and settlement disagree."""
    schedule = schedule or FeeSchedule.from_env()
    for record in records:
        txns = [transactions[txn_id] for txn_id in record.txn_ids]
        ledger_by_ref = {t.reference: t for t in txns if t.source == "ledger"}
        findings: list[AmountFinding] = []
        for settlement in (t for t in txns if t.source == "settlement"):
            ledger = ledger_by_ref.get(settlement.reference)
            if ledger is None:
                continue
            finding, info = check_amounts(ledger, settlement, schedule)
            for key, value in info.items():
                record.details.setdefault(key, value)
            if finding is not None:
                findings.append(finding)
        if not findings:
            continue

        worst = max(findings, key=lambda f: (f.is_break, abs(f.variance_paise)))
        cap = AMOUNT_BREAK_CONFIDENCE if worst.is_break else FEE_OVERCHARGE_CONFIDENCE
        record.confidence_score = min(record.confidence_score, cap)
        record.details["match_rule"] = record.rule_or_model
        record.details["amount_findings"] = [f.to_dict() for f in findings]
        record.rule_or_model = worst.code
