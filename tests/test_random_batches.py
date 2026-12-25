"""Random messy batches, checked against answers known when each batch was generated.

Every scenario below states what should happen to its order. Nothing here uses the
matching code to decide what is right, so a wrong rule cannot approve itself.
"""

import csv
import random
from collections import Counter, defaultdict
from datetime import date, timedelta

import pytest

from backend.matching.pipeline import run_matching_pipeline

HEADERS = {
    "ledger": "order_id,customer_name,amount,currency,order_date,payment_method,status",
    "settlement": "settlement_id,txn_ref,merchant_id,gross_amount,fee,tax_on_fee,"
    "net_amount,settlement_date,utr_number,status",
    "bank": "date,description,reference_no,debit,credit",
}
AUTO, REVIEW, EXCEPTION = "auto_matched", "needs_review", "exception"
BEST_FIRST = [AUTO, REVIEW, EXCEPTION]

# scenario -> (best status of the order, root causes that must be reported for it)
EXPECTED = {
    "clean": (AUTO, set()),
    "refund": (AUTO, set()),
    "typo": (AUTO, set()),
    "cancelled": (AUTO, set()),
    "pending": (REVIEW, {"pending_settlement"}),
    "cancelled_but_paid": (REVIEW, {"closed_order_paid"}),
    "not_banked": (REVIEW, {"missing_bank_credit"}),
    "short": (EXCEPTION, {"net_mismatch"}),
    "bank_short": (EXCEPTION, {"bank_amount_mismatch"}),
    "charged_back": (EXCEPTION, {"chargeback"}),
    "sold_then_charged_back": (AUTO, {"chargeback"}),
    "entered_twice": (AUTO, {"duplicate_ledger_entry"}),
    "paid_twice": (AUTO, {"duplicate_settlement"}),
    "not_in_ledger": (None, {"missing_ledger_order"}),
    "bundle": (AUTO, set()),
    "bundle_with_stranger": (AUTO, set()),
    "bundle_with_wrong_amount": (AUTO, set()),
    "bundle_paying_twice": (AUTO, set()),
}


class Batch:
    def __init__(self, seed):
        self.rng = random.Random(seed)
        self.rows = {name: [] for name in HEADERS}
        self.expected = {}
        for number in range(self.rng.randint(8, 24)):
            self._add(self.rng.choice(list(EXPECTED)), f"order_{seed}_{number}")

    def _utr(self):
        return f"HDFCN2026{self.rng.randrange(10**13):013d}"

    def _order(self, order_id, gross, day, status="completed"):
        row = [order_id, "Asha", f"{gross / 100:.2f}", "INR", day, "upi", status]
        self.rows["ledger"].append(row)

    def _settle(self, order_id, gross, day, utr, status="processed", short=0):
        fee = 0 if gross < 0 else round(gross * 0.02 + 300)
        tax = round(fee * 0.18)
        net = gross - fee - tax - short
        amounts = [f"{paise / 100:.2f}" for paise in (gross, fee, tax, net)]
        number = len(self.rows["settlement"])
        self.rows["settlement"].append(
            [f"s{number}", order_id, "m", *amounts, day, utr, status]
        )
        return net

    def _bank(self, net, day, utr):
        debit, credit = (-net, 0) if net < 0 else (0, net)
        text = "CHARGEBACK" if net < 0 else "PAYOUT"
        money = [f"{debit / 100:.2f}", f"{credit / 100:.2f}"]
        self.rows["bank"].append([day, text, f"NEFT/{utr}/X", *money])

    def _add(self, kind, order_id):
        rng = self.rng
        gross, short = rng.randint(5_000, 900_000), rng.randint(300, 4_000)
        start = date(2026, 7, 1) + timedelta(days=rng.randint(0, 15))
        day, paid, later = (start + timedelta(days=n) for n in (0, 1, 9))
        utr, other_utr = self._utr(), self._utr()
        self.expected[order_id] = EXPECTED[kind]

        if kind.startswith("bundle"):
            self._add_bundle(kind, order_id, day, paid, utr)
            return
        if kind != "not_in_ledger":
            closed = kind.startswith("cancelled")
            status = "cancelled" if closed else "pending" if kind == "pending" else ""
            self._order(order_id, gross, day, status or "completed")
        if kind == "entered_twice":
            self._order(order_id, gross + rng.choice([0, short]), day)
        if kind in ("pending", "cancelled"):
            return
        if kind == "charged_back":
            net = self._settle(order_id, -gross, later, utr, "chargeback")
            self._bank(net, later, utr)
            return

        status = "partial_refund" if kind == "refund" else "processed"
        missing = short if kind in ("refund", "short") else 0
        net = self._settle(order_id, gross, paid, utr, status, missing)
        if kind == "typo":
            utr = utr[:-3] + str((int(utr[-3]) + 1) % 10) + utr[-2:]
        if kind != "not_banked":
            self._bank(net - (short if kind == "bank_short" else 0), paid, utr)
        if kind == "sold_then_charged_back":
            net = self._settle(order_id, -gross, later, other_utr, "chargeback")
            self._bank(net, later, other_utr)
        if kind == "paid_twice":
            self._bank(
                self._settle(order_id, gross, later, other_utr), later, other_utr
            )

    def _add_bundle(self, kind, order_id, day, paid, utr):
        total = 0
        for part in range(3):
            name, gross = f"{order_id}_{part}", self.rng.randint(5_000, 90_000)
            self.expected[name] = EXPECTED[kind]
            entered = gross
            if part == 1 and kind == "bundle_with_wrong_amount":
                entered += 5_000
                self.expected[name] = (EXCEPTION, {"gross_mismatch"})
            if part == 1 and kind == "bundle_with_stranger":
                self.expected[name] = EXPECTED["not_in_ledger"]
            else:
                self._order(name, entered, day)
            total += self._settle(name, gross, paid, utr)
            if part == 1 and kind == "bundle_paying_twice":
                total += self._settle(name, gross, paid, utr)
                self.expected[name] = EXPECTED["paid_twice"]
        del self.expected[order_id]
        self._bank(total, paid, utr)

    def reconcile(self, directory, shuffled=False):
        paths = []
        for name, header in HEADERS.items():
            rows = self.rows[name]
            if shuffled:
                rows = self.rng.sample(rows, len(rows))
            path = directory / f"{name}.csv"
            with path.open("w", newline="", encoding="utf-8") as file:
                file.write(f"{header}\n")
                csv.writer(file).writerows(rows)
            paths.append(str(path))
        return run_matching_pipeline(*paths)


def _answers(result):
    transactions = {txn.txn_id: txn for txn in result.transactions}
    statuses, causes = {}, defaultdict(set)
    for record in result.records:
        for txn in (transactions[txn_id] for txn_id in record.txn_ids):
            if txn.source == "bank":
                continue
            if txn.source == "ledger":
                seen = [record.status, statuses.get(txn.reference, EXCEPTION)]
                statuses[txn.reference] = min(seen, key=BEST_FIRST.index)
            if record.status != AUTO:
                causes[txn.reference].add(record.details["root_cause"])
    return statuses, dict(causes)


@pytest.mark.parametrize("seed", range(60))
def test_every_order_gets_the_right_answer(tmp_path, seed):
    batch = Batch(seed)
    result = batch.reconcile(tmp_path)

    statuses, causes = _answers(result)
    found = {
        order: (statuses.get(order), causes.get(order, set()))
        for order in batch.expected
    }
    assert found == batch.expected

    used = Counter(txn_id for record in result.records for txn_id in record.txn_ids)
    assert used == Counter(txn.txn_id for txn in result.transactions)
    stats = result.stats
    assert stats["total_events"] == len(statuses)
    assert stats["queue_records"] == stats["exception_items"] + stats["review_items"]

    assert _answers(batch.reconcile(tmp_path, shuffled=True)) == (statuses, causes)
