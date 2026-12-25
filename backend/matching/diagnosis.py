"""Deterministic root-cause diagnosis for everything that did not auto-match.

Works out why a record is open from the transactions alone: no LLM, no network.
Each queue item gets a root cause, a reason quoting the actual figures, a suggested
action, the governing policy and the amount at stake. The LLM explainer builds on
these facts, and they stand on their own when it is unavailable.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from backend.ingestion.canonical import CanonicalTransaction

from .exact_matcher import settlement_utr
from .fuzzy_matcher import UTR_AMOUNT_BREAK_RULE, UTR_DATE_GAP_RULE
from .match_record import MatchRecord
from .three_way import REVERSAL_RULE
from .utils import rupees

FEES = "fee_schedule.md"
CHARGEBACKS = "chargeback_policy.md"
DELAYS = "settlement_delays.md"
MISMATCHES = "amount_mismatches.md"

# root cause -> (suggested action, governing policy)
_PLAYBOOK: dict[str, tuple[str, str]] = {
    "chargeback": (
        "Confirm the dispute in the gateway dashboard, then record a chargeback "
        "entry against the order in the ledger.",
        CHARGEBACKS,
    ),
    "pending_settlement": (
        "No action yet. Re-run once the next settlement file arrives.",
        DELAYS,
    ),
    "duplicate_ledger_entry": (
        "Void the repeated ledger row if it is the same sale entered twice.",
        MISMATCHES,
    ),
    "duplicate_settlement": (
        "Check with the gateway whether the order was paid out twice; a second "
        "payout is usually clawed back later.",
        MISMATCHES,
    ),
    "gross_mismatch": (
        "Compare the order value with the captured amount and correct whichever "
        "record is wrong.",
        MISMATCHES,
    ),
    "net_mismatch": (
        "Raise the shortfall with the gateway and ask for the adjustment breakup.",
        MISMATCHES,
    ),
    "currency_mismatch": (
        "Confirm the order currency and the conversion applied before matching.",
        MISMATCHES,
    ),
    "fee_overcharge": (
        "Check the contracted rate for this payment method and claim a fee "
        "correction if it does not apply.",
        FEES,
    ),
    "closed_order_paid": (
        "Reopen the order if the sale went ahead, or refund the customer if it did not.",
        MISMATCHES,
    ),
    "bank_amount_mismatch": (
        "Ask the bank or gateway for the payout breakup behind this UTR.",
        MISMATCHES,
    ),
    "late_bank_credit": (
        "Confirm the credit belongs to this payout, then accept the match.",
        DELAYS,
    ),
    "missing_bank_credit": (
        "Trace the UTR with the bank if the credit is still absent after two "
        "working days.",
        DELAYS,
    ),
    "missing_ledger_order": (
        "Find the originating order and add it to the ledger, or refund the "
        "customer if there was no sale.",
        MISMATCHES,
    ),
    "unsettled_order": (
        "Check the payment status at the gateway; if it was captured, ask for the "
        "settlement date.",
        DELAYS,
    ),
    "settlement_rejected": (
        "Review the settlement entry for this order: its type or date does not fit "
        "a normal sale.",
        MISMATCHES,
    ),
    "unidentified_settlement": (
        "Match the settlement to an order by hand, or query it with the gateway.",
        MISMATCHES,
    ),
    "unidentified_bank_entry": (
        "Identify the counterparty from the bank narration and book it to the "
        "right account.",
        MISMATCHES,
    ),
    "ambiguous_reference": (
        "Compare the UTRs by eye and accept the match if they are the same payout.",
        DELAYS,
    ),
}

SUGGESTED_ACTIONS = frozenset(action for action, _ in _PLAYBOOK.values())


@dataclass(frozen=True)
class Diagnosis:
    root_cause: str
    reason: str
    exposure_paise: int
    related_txn_ids: tuple[str, ...] = ()


class Diagnoser:
    def __init__(self, transactions: list[CanonicalTransaction]):
        self.by_id = {txn.txn_id: txn for txn in transactions}
        self.ledger_refs = {t.reference for t in transactions if t.source == "ledger"}
        self.settlements: dict[str, list[CanonicalTransaction]] = defaultdict(list)
        for txn in transactions:
            if txn.source == "settlement":
                self.settlements[txn.reference].append(txn)

    def annotate(self, record: MatchRecord) -> None:
        """Write the diagnosis into record.details."""
        diagnosis = self._diagnose(record)
        action, policy = _PLAYBOOK[diagnosis.root_cause]
        record.details.update(
            root_cause=diagnosis.root_cause,
            reason=diagnosis.reason,
            suggested_action=action,
            policy=policy,
            exposure_paise=diagnosis.exposure_paise,
        )
        if diagnosis.related_txn_ids:
            record.details["related_txn_ids"] = list(diagnosis.related_txn_ids)

    def _diagnose(self, record: MatchRecord) -> Diagnosis:
        txns = [self.by_id[txn_id] for txn_id in record.txn_ids]
        ledger = [t for t in txns if t.source == "ledger"]
        settlements = [t for t in txns if t.source == "settlement"]
        bank = [t for t in txns if t.source == "bank"]

        if record.details.get("amount_findings"):
            return self._amount_finding(record)
        if UTR_AMOUNT_BREAK_RULE in record.rule_or_model:
            return self._bank_amount_break(record)
        if UTR_DATE_GAP_RULE in record.rule_or_model:
            days = record.details["date_diff_days"]
            return Diagnosis(
                "late_bank_credit",
                f"the bank entry for UTR {record.details['utr']} is dated {days} days "
                "away from the settlement",
                int(bank[0].amount),
            )
        if record.rule_or_model == REVERSAL_RULE:
            return self._charged_back(ledger[0], settlements[0], bank)
        if ledger and not settlements:
            return self._ledger_only(record, ledger[0])
        if settlements and not ledger:
            return self._no_ledger(record, settlements, bank)
        if bank and not settlements:
            entry = bank[0]
            return Diagnosis(
                "unidentified_bank_entry",
                f"bank {entry.direction} of {rupees(entry.amount)} on {entry.date} "
                f'("{entry.counterparty[:60]}") has no settlement with a matching UTR',
                int(entry.amount),
            )
        if not bank:
            total = sum(s.amount for s in settlements)
            utr = settlement_utr(settlements[0]) or "(none)"
            return Diagnosis(
                "missing_bank_credit",
                f"gateway reports {rupees(total)} settled on {settlements[0].date} "
                f"under UTR {utr}, but no bank entry carries it",
                int(total),
            )
        return self._uncertain_link(record, bank[0])

    @staticmethod
    def _amount_finding(record: MatchRecord) -> Diagnosis:
        findings = record.details["amount_findings"]
        worst = next(f for f in findings if f["code"] == record.rule_or_model)
        expected, actual = rupees(worst["expected_paise"]), rupees(
            worst["actual_paise"]
        )
        gap = rupees(abs(worst["variance_paise"]))
        order = worst["order_id"]
        side = "short" if worst["variance_paise"] > 0 else "over"
        reason = {
            "currency_mismatch": f"order {order} is not in the settlement currency",
            "gross_mismatch": (
                f"order {order} is {expected} in the ledger but the gateway "
                f"captured {actual}, a difference of {gap}"
            ),
            "net_mismatch": (
                f"order {order} should have settled at {expected} after fees but "
                f"settled at {actual}, {gap} {side}"
            ),
            "fee_overcharge": (
                f"fees and tax on order {order} are {actual} against {expected} on "
                f"the standard schedule, {gap} too much"
            ),
            "closed_order_paid": (
                f"order {order} is marked failed or cancelled in the ledger, but "
                f"{actual} was settled for it"
            ),
        }[worst["code"]]
        return Diagnosis(
            worst["code"], reason, sum(abs(f["variance_paise"]) for f in findings)
        )

    @staticmethod
    def _bank_amount_break(record: MatchRecord) -> Diagnosis:
        settled, banked = (
            record.details["settled_paise"],
            record.details["banked_paise"],
        )
        side = "less" if banked < settled else "more"
        return Diagnosis(
            "bank_amount_mismatch",
            f"bank entry for UTR {record.details['utr']} is {rupees(banked)} but the "
            f"gateway settled {rupees(settled)}, {rupees(abs(settled - banked))} {side}",
            abs(settled - banked),
        )

    def _charged_back(
        self,
        order: CanonicalTransaction,
        reversal: CanonicalTransaction,
        bank: list[CanonicalTransaction],
    ) -> Diagnosis:
        where = "and debited by the bank" if bank else "with no bank debit yet"
        settled = self.settlements.get(order.reference, [])
        if all(s.txn_type == "chargeback" for s in settled):
            where += "; these files hold no settlement of the original payment"
        return Diagnosis(
            "chargeback",
            f"order of {rupees(order.amount)} was reversed by a chargeback of "
            f"{rupees(reversal.amount)} on {reversal.date} {where}",
            int(order.amount),
        )

    def _ledger_only(
        self, record: MatchRecord, order: CanonicalTransaction
    ) -> Diagnosis:
        amount = int(order.amount)
        if record.rule_or_model == "pending_order":
            return Diagnosis(
                "pending_settlement",
                f"the ledger still marks this order of {rupees(amount)} from "
                f"{order.date} as pending, and no settlement for it has arrived",
                amount,
            )
        if record.rule_or_model == "possible_duplicate":
            return Diagnosis(
                "duplicate_ledger_entry",
                f"order {order.reference} appears more than once in the ledger; this "
                f"copy of {rupees(amount)} has no settlement of its own",
                amount,
            )
        related = self.settlements.get(order.reference, [])
        related_ids = tuple(s.txn_id for s in related)
        if related:
            other = related[0]
            return Diagnosis(
                "settlement_rejected",
                f"settlement {other.txn_id} ({other.txn_type}, {other.direction}, "
                f"dated {other.date}) does not fit an order from {order.date}",
                amount,
                related_ids,
            )
        return Diagnosis(
            "unsettled_order",
            f"completed order of {rupees(amount)} from {order.date} has no settlement "
            "or bank counterpart",
            amount,
        )

    def _no_ledger(
        self,
        record: MatchRecord,
        settlements: list[CanonicalTransaction],
        bank: list[CanonicalTransaction],
    ) -> Diagnosis:
        paid_within = tuple(record.details.get("paid_within") or ())
        first = settlements[0]
        total = int(sum(s.amount for s in settlements))
        if all(s.txn_type == "chargeback" for s in settlements):
            where = "and debited by the bank" if bank else "with no bank debit yet"
            return Diagnosis(
                "chargeback",
                f"chargeback of {rupees(total)} on {first.date} for order "
                f"{first.reference} {where}",
                total,
            )
        known = [s for s in settlements if s.reference in self.ledger_refs]
        if known:
            siblings = tuple(
                s.txn_id
                for s in self.settlements[known[0].reference]
                if s.txn_id != known[0].txn_id
            )
            if siblings:
                return Diagnosis(
                    "duplicate_settlement",
                    f"order {known[0].reference} has more than one settlement; this "
                    f"one is for {rupees(known[0].amount)}",
                    total,
                    siblings + paid_within,
                )
            return Diagnosis(
                "settlement_rejected",
                f"settlement of {rupees(total)} ({first.txn_type}, {first.direction}, "
                f"dated {first.date}) does not fit order {known[0].reference}",
                total,
            )
        if bank or paid_within:
            how = "inside a bundled payout " if paid_within else ""
            return Diagnosis(
                "missing_ledger_order",
                f"{rupees(total)} was settled and banked {how}for order "
                f'"{first.reference}", which is not in the ledger',
                total,
                paid_within,
            )
        return Diagnosis(
            "unidentified_settlement",
            f"settlement of {rupees(total)} on {first.date} matches no ledger order "
            "and no bank entry",
            total,
        )

    @staticmethod
    def _uncertain_link(record: MatchRecord, bank: CanonicalTransaction) -> Diagnosis:
        similarity = record.details.get("utr_similarity", 0)
        rivals = record.details.get("ambiguous_candidates")
        why = (
            f"{rivals} other candidate(s) fit almost as well"
            if rivals
            else f"the UTRs are only {similarity:.0f}% alike"
        )
        return Diagnosis(
            "ambiguous_reference",
            f"amounts and dates agree with bank entry {bank.reference}, but {why}",
            int(bank.amount),
        )


def rule_based_explanation(record: MatchRecord) -> str:
    """Plain-English explanation assembled from the diagnosis alone."""
    details = record.details
    reason = str(details.get("reason") or "no counterpart could be resolved")
    text = f"{reason[0].upper()}{reason[1:]}."
    if details.get("suggested_action"):
        text += f" Suggested action: {details['suggested_action']}"
    if details.get("policy"):
        text += f" (Policy: {details['policy']})"
    return text
