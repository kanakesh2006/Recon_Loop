"""ReconLoop synthetic data generator.

Produces a labeled held-out batch across three heterogeneous sources:
  - internal_ledger.csv     (merchant's own records)
  - gateway_settlement.csv  (Razorpay-style gateway settlements)
  - bank_statement.csv      (bank account feed)
plus ground_truth.csv mapping every transaction event to its expected outcome.

Clean records and deliberately-injected edge cases (see docs/raw_schemas.md) are
generated together so ground truth is known before the pipeline ever runs.

Usage:
    python data/generate_synthetic.py                      # data/samples, seed 42
    python data/generate_synthetic.py --output data/samples_spare --seed 2027 \\
        --stress --start 2026-10-01                        # the spare batch
"""

from __future__ import annotations

import argparse
import csv
import random
import string
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

from faker import Faker

PAISE = Decimal("0.01")

LEDGER_COLUMNS = [
    "order_id",
    "customer_name",
    "amount",
    "currency",
    "order_date",
    "payment_method",
    "status",
    "notes",
]
SETTLEMENT_COLUMNS = [
    "settlement_id",
    "txn_ref",
    "merchant_id",
    "gross_amount",
    "fee",
    "tax_on_fee",
    "net_amount",
    "settlement_date",
    "utr_number",
    "status",
]
BANK_COLUMNS = ["date", "description", "reference_no", "debit", "credit", "balance"]
GROUND_TRUTH_COLUMNS = [
    "order_id",
    "settlement_id",
    "bank_reference",
    "expected_match_status",
    "edge_case_label",
    "notes",
]

# Edge-case mix from the build doc (Section 6).
# bundled_match: 2 bundles x 3 orders each = 6 events.
EDGE_CASE_COUNTS = {
    "bundled_match": 2,
    "partial_refund": 3,
    "rounding_diff": 4,
    "duplicate_id": 2,
    "date_drift": 3,
    "ref_typo": 3,
    "pending": 3,
    "chargeback": 2,
}
BUNDLE_SIZE = 3

# Breaks that share valid identifiers but where the money or a record is wrong.
# Off by default so the 86-event headline batch stays comparable across versions.
STRESS_CASE_COUNTS = {
    "short_settlement": 3,
    "gross_mismatch": 2,
    "fee_overcharge": 3,
    "bank_short_credit": 2,
    "missing_bank_credit": 3,
    "bank_rounding": 3,
    "same_price_typos": 2,
}

FEE_PCT = Decimal("0.02")
FEE_FLAT = Decimal("3")
TAX_PCT = Decimal("0.18")

BASE_DATE = date(2026, 7, 1)
DATE_SPREAD_DAYS = 30
OPENING_BALANCE = Decimal("500000.00")
PAYMENT_METHODS = ("UPI", "card", "netbanking", "wallet")


def money(value: Decimal) -> str:
    return str(Decimal(value).quantize(PAISE, rounding=ROUND_HALF_UP))


def rand_alnum(n: int) -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=n))


def gen_order_id() -> str:
    return f"order_{rand_alnum(14)}"


def gen_settlement_id() -> str:
    return f"setl_{rand_alnum(14)}"


def gen_merchant_id() -> str:
    return f"mer_{rand_alnum(14)}"


def gen_utr(on_date: date) -> str:
    # Realistic-looking 22-char Indian UTR: bank code + N + yyyymmdd + 9 digits.
    return f"HDFCN{on_date.strftime('%Y%m%d')}{random.randint(100000000, 999999999)}"


def rand_amount() -> Decimal:
    base = random.choice(
        (
            random.randint(150, 999),
            random.randint(1000, 4999),
            random.randint(5000, 24999),
            random.randint(25000, 99999),
        )
    )
    paise = random.choice((0, 0, 0, 50, 99))
    return Decimal(base) + Decimal(paise) / 100


def calc_fee_tax(gross: Decimal) -> tuple[Decimal, Decimal]:
    fee = (gross * FEE_PCT + FEE_FLAT).quantize(PAISE, rounding=ROUND_HALF_UP)
    tax = (fee * TAX_PCT).quantize(PAISE, rounding=ROUND_HALF_UP)
    return fee, tax


def make_typo(value: str) -> str:
    """Return `value` with one adjacent-char swap or one char dropped."""
    while True:
        chars = list(value)
        i = random.randrange(1, len(chars) - 1)
        if random.random() < 0.5 and i + 1 < len(chars):
            chars[i], chars[i + 1] = chars[i + 1], chars[i]
        else:
            del chars[i]
        mutated = "".join(chars)
        if mutated != value:
            return mutated


class SyntheticGenerator:
    def __init__(self, seed: int, start: date = BASE_DATE):
        random.seed(seed)
        Faker.seed(seed)
        self.fake = Faker("en_IN")
        self.start = start
        self.merchant_id = gen_merchant_id()
        self.ledger_rows: list[dict] = []
        self.settlement_rows: list[dict] = []
        self.bank_rows: list[dict] = []
        self.gt_rows: list[dict] = []

    # ------------------------------------------------------------------ helpers

    def _rand_order_date(self) -> date:
        return self.start + timedelta(days=random.randint(0, DATE_SPREAD_DAYS - 1))

    def _new_order(self) -> tuple[str, Decimal, date, str, str]:
        return (
            gen_order_id(),
            rand_amount(),
            self._rand_order_date(),
            random.choice(PAYMENT_METHODS),
            self.fake.name(),
        )

    def _add_ledger(
        self,
        order_id: str,
        customer: str,
        amount: Decimal,
        order_date: date,
        method: str,
        status: str,
        notes: str,
    ) -> None:
        self.ledger_rows.append(
            {
                "order_id": order_id,
                "customer_name": customer,
                "amount": money(amount),
                "currency": "INR",
                "order_date": order_date.isoformat(),
                "payment_method": method,
                "status": status,
                "notes": notes,
            }
        )

    def _add_settlement(
        self,
        order_ref: str,
        gross: Decimal,
        fee: Decimal,
        tax: Decimal,
        net: Decimal,
        settle_date: date,
        utr: str,
        status: str,
    ) -> str:
        settlement_id = gen_settlement_id()
        self.settlement_rows.append(
            {
                "settlement_id": settlement_id,
                "txn_ref": order_ref,
                "merchant_id": self.merchant_id,
                "gross_amount": money(gross),
                "fee": money(fee),
                "tax_on_fee": money(tax),
                "net_amount": money(net),
                "settlement_date": settle_date.isoformat(),
                "utr_number": utr,
                "status": status,
            }
        )
        return settlement_id

    def _add_bank(
        self,
        on_date: date,
        description: str,
        reference_no: str,
        credit: Decimal = Decimal("0.00"),
        debit: Decimal = Decimal("0.00"),
    ) -> None:
        self.bank_rows.append(
            {
                "date": on_date.isoformat(),
                "description": description,
                "reference_no": reference_no,
                "debit": money(debit),
                "credit": money(credit),
                "balance": "0.00",  # recomputed chronologically in finalize()
            }
        )

    def _add_gt(
        self,
        order_id: str,
        settlement_id: str,
        bank_reference: str,
        expected: str,
        label: str,
        notes: str,
    ) -> None:
        self.gt_rows.append(
            {
                "order_id": order_id,
                "settlement_id": settlement_id,
                "bank_reference": bank_reference,
                "expected_match_status": expected,
                "edge_case_label": label,
                "notes": notes,
            }
        )

    # ------------------------------------------------------------------ events

    def _matched_event(
        self,
        *,
        label: str,
        notes: str,
        lag_range: tuple[int, int] = (1, 2),
        net_delta: Decimal = Decimal("0.00"),
        ledger_status: str = "completed",
        expected: str = "matched",
        gross_factor: Decimal = Decimal("1"),
        fee_factor: Decimal = Decimal("1"),
        bank_delta: Decimal = Decimal("0.00"),
        has_bank_row: bool = True,
        typo_utr: bool = False,
        order: tuple[str, Decimal, date, str, str] | None = None,
    ) -> None:
        """One order flowing through ledger -> settlement -> bank, with knobs
        for every edge case that keeps the one-order, one-payout shape."""
        order_id, amount, order_date, method, customer = order or self._new_order()
        settle_date = order_date + timedelta(days=random.randint(*lag_range))
        gross = (amount * gross_factor).quantize(PAISE, rounding=ROUND_HALF_UP)
        fee, tax = calc_fee_tax(gross)
        fee, tax = (
            (part * fee_factor).quantize(PAISE, rounding=ROUND_HALF_UP)
            for part in (fee, tax)
        )
        net = gross - fee - tax + net_delta
        utr = gen_utr(settle_date)

        self._add_ledger(
            order_id, customer, amount, order_date, method, ledger_status, notes
        )
        settlement_id = self._add_settlement(
            order_id, gross, fee, tax, net, settle_date, utr, "processed"
        )

        bank_ref = ""
        if has_bank_row:
            bank_ref = f"NEFT/{make_typo(utr) if typo_utr else utr}/RZPPAYOUT"
            bank_date = settle_date + timedelta(days=random.randint(0, 1))
            self._add_bank(
                bank_date,
                "RAZORPAY SOFTWARE PVT LTD PAYOUT",
                bank_ref,
                credit=net + bank_delta,
            )

        self._add_gt(order_id, settlement_id, bank_ref, expected, label, notes)

    def clean_event(self) -> None:
        self._matched_event(label="clean_match", notes="regular sale")

    def partial_refund_event(self) -> None:
        # net_amount is short by the refund amount; ledger keeps the full order value.
        order_id, amount, order_date, method, customer = self._new_order()
        settle_date = order_date + timedelta(days=random.randint(1, 2))
        fee, tax = calc_fee_tax(amount)
        refund = (amount * Decimal(str(random.uniform(0.10, 0.30)))).quantize(
            PAISE, rounding=ROUND_HALF_UP
        )
        net = amount - fee - tax - refund
        utr = gen_utr(settle_date)

        self._add_ledger(
            order_id,
            customer,
            amount,
            order_date,
            method,
            "completed",
            f"partial refund of Rs {money(refund)} issued",
        )
        settlement_id = self._add_settlement(
            order_id, amount, fee, tax, net, settle_date, utr, "refund"
        )

        bank_ref = f"NEFT/{utr}/RZPPAYOUT"
        bank_date = settle_date + timedelta(days=random.randint(0, 1))
        self._add_bank(
            bank_date, "RAZORPAY SOFTWARE PVT LTD PAYOUT", bank_ref, credit=net
        )

        self._add_gt(
            order_id,
            settlement_id,
            bank_ref,
            "matched",
            "partial_refund",
            f"net short by refund Rs {money(refund)}",
        )

    def rounding_diff_event(self) -> None:
        # Fee/tax rounding leaves net_amount off by Rs 0.01 - Rs 2.00.
        delta = Decimal(random.randint(1, 200)) / 100 * random.choice((1, -1))
        self._matched_event(
            label="rounding_diff",
            notes=f"fee/tax rounding difference of Rs {money(delta)}",
            net_delta=delta,
        )

    def date_drift_event(self) -> None:
        self._matched_event(
            label="date_drift",
            notes="delayed settlement: 3-5 day lag",
            lag_range=(3, 5),
        )

    def duplicate_id_event(self) -> None:
        # Same order_id entered twice in the ledger; settlement/bank exist once.
        order_id, amount, order_date, method, customer = self._new_order()
        settle_date = order_date + timedelta(days=random.randint(1, 2))
        fee, tax = calc_fee_tax(amount)
        net = amount - fee - tax
        utr = gen_utr(settle_date)

        self._add_ledger(
            order_id, customer, amount, order_date, method, "completed", "regular sale"
        )
        self._add_ledger(
            order_id,
            customer,
            amount,
            order_date,
            method,
            "completed",
            "duplicate entry - do not match twice",
        )
        settlement_id = self._add_settlement(
            order_id, amount, fee, tax, net, settle_date, utr, "processed"
        )

        bank_ref = f"NEFT/{utr}/RZPPAYOUT"
        bank_date = settle_date + timedelta(days=random.randint(0, 1))
        self._add_bank(
            bank_date, "RAZORPAY SOFTWARE PVT LTD PAYOUT", bank_ref, credit=net
        )

        self._add_gt(
            order_id,
            settlement_id,
            bank_ref,
            "matched",
            "duplicate_id",
            "ledger row entered twice; must match exactly once",
        )

    def ref_typo_event(self) -> None:
        # Bank reference_no carries a 1-2 char typo of the true UTR.
        order_id, amount, order_date, method, customer = self._new_order()
        settle_date = order_date + timedelta(days=random.randint(1, 2))
        fee, tax = calc_fee_tax(amount)
        net = amount - fee - tax
        utr = gen_utr(settle_date)
        typo_utr = make_typo(utr)

        self._add_ledger(
            order_id, customer, amount, order_date, method, "completed", "regular sale"
        )
        settlement_id = self._add_settlement(
            order_id, amount, fee, tax, net, settle_date, utr, "processed"
        )

        bank_ref = f"NEFT/{typo_utr}/RZPPAYOUT"
        bank_date = settle_date + timedelta(days=random.randint(0, 1))
        self._add_bank(
            bank_date, "RAZORPAY SOFTWARE PVT LTD PAYOUT", bank_ref, credit=net
        )

        self._add_gt(
            order_id,
            settlement_id,
            bank_ref,
            "matched",
            "ref_typo",
            f"typo of true UTR {utr} in bank reference_no",
        )

    def pending_event(self) -> None:
        # Order captured but not settled yet - must NOT be flagged as a break.
        order_id, amount, order_date, method, customer = self._new_order()
        self._add_ledger(
            order_id,
            customer,
            amount,
            order_date,
            method,
            "pending",
            "awaiting settlement",
        )
        self._add_gt(
            order_id, "", "", "pending", "pending", "no settlement/bank row yet"
        )

    def chargeback_event(self) -> None:
        # Negative settlement entry reversing a completed order, plus a bank debit.
        order_id, amount, order_date, method, customer = self._new_order()
        reverse_date = order_date + timedelta(days=random.randint(5, 10))
        utr = gen_utr(reverse_date)

        self._add_ledger(
            order_id,
            customer,
            amount,
            order_date,
            method,
            "completed",
            "regular sale (later disputed)",
        )
        settlement_id = self._add_settlement(
            order_id,
            -amount,
            Decimal("0.00"),
            Decimal("0.00"),
            -amount,
            reverse_date,
            utr,
            "chargeback",
        )

        bank_ref = f"REV/{utr}/CHARGEBACK"
        bank_date = reverse_date + timedelta(days=random.randint(0, 1))
        self._add_bank(
            bank_date, "RAZORPAY CHARGEBACK REVERSAL", bank_ref, debit=amount
        )

        self._add_gt(
            order_id,
            settlement_id,
            bank_ref,
            "exception",
            "chargeback",
            f"chargeback reversal of Rs {money(amount)}",
        )

    def bundled_match_event(self) -> None:
        # 3 orders settled in one payout: settlements share the payout UTR and the
        # bank sees a single credit for the summed net amount.
        orders = [self._new_order() for _ in range(BUNDLE_SIZE)]
        settle_date = max(o[2] for o in orders) + timedelta(days=1)
        payout_utr = gen_utr(settle_date)

        total_net = Decimal("0.00")
        settlement_ids = []
        for order_id, amount, order_date, method, customer in orders:
            fee, tax = calc_fee_tax(amount)
            net = amount - fee - tax
            total_net += net
            self._add_ledger(
                order_id,
                customer,
                amount,
                order_date,
                method,
                "completed",
                "regular sale (bundled payout)",
            )
            settlement_ids.append(
                self._add_settlement(
                    order_id,
                    amount,
                    fee,
                    tax,
                    net,
                    settle_date,
                    payout_utr,
                    "processed",
                )
            )

        bank_ref = f"NEFT/{payout_utr}/RZPPAYOUT"
        bank_date = settle_date + timedelta(days=random.randint(0, 1))
        self._add_bank(
            bank_date,
            "RAZORPAY SOFTWARE PVT LTD BUNDLE PAYOUT",
            bank_ref,
            credit=total_net,
        )

        for order_id, settlement_id in zip((o[0] for o in orders), settlement_ids):
            self._add_gt(
                order_id,
                settlement_id,
                bank_ref,
                "matched",
                "bundled_match",
                f"bundled payout {payout_utr} covering {BUNDLE_SIZE} orders",
            )

    # ------------------------------------------------------------------ stress

    def short_settlement_event(self) -> None:
        self._matched_event(
            label="short_settlement",
            notes="gateway withheld money without declaring a refund",
            net_delta=Decimal(-random.randint(5, 60)),
            expected="exception",
        )

    def gross_mismatch_event(self) -> None:
        self._matched_event(
            label="gross_mismatch",
            notes="gateway captured less than the ledger order value",
            gross_factor=Decimal(random.randint(50, 95)) / 100,
            expected="exception",
        )

    def fee_overcharge_event(self) -> None:
        self._matched_event(
            label="fee_overcharge",
            notes="gateway charged twice the scheduled fee",
            fee_factor=Decimal("2"),
            expected="review",
        )

    def bank_short_credit_event(self) -> None:
        self._matched_event(
            label="bank_short_credit",
            notes="bank credited less than the gateway settled",
            bank_delta=Decimal(-random.randint(5, 60)),
            expected="exception",
        )

    def missing_bank_credit_event(self) -> None:
        self._matched_event(
            label="missing_bank_credit",
            notes="settled at the gateway but never reached the bank",
            has_bank_row=False,
            expected="review",
        )

    def bank_rounding_event(self) -> None:
        delta = Decimal(random.randint(1, 150)) / 100 * random.choice((1, -1))
        self._matched_event(
            label="bank_rounding",
            notes=f"bank credit off by Rs {money(delta)}",
            bank_delta=delta,
        )

    def same_price_typos_event(self) -> None:
        # Two orders identical in price and date, both with a mistyped bank UTR:
        # only the reference can tell which credit belongs to which order.
        _, amount, order_date, method, _ = self._new_order()
        for _ in range(2):
            self._matched_event(
                label="same_price_typos",
                notes="same price and day as another order, UTR mistyped",
                lag_range=(1, 1),
                typo_utr=True,
                order=(gen_order_id(), amount, order_date, method, self.fake.name()),
            )

    # ------------------------------------------------------------------ output

    def add_cases(self, counts: dict[str, int]) -> None:
        """Inject each labelled case by calling its `<label>_event` method."""
        for label, repeat in counts.items():
            inject = getattr(self, f"{label}_event")
            for _ in range(repeat):
                inject()

    def finalize(self) -> None:
        """Sort bank rows chronologically and recompute the running balance."""
        self.bank_rows.sort(key=lambda r: (r["date"], r["reference_no"]))
        balance = OPENING_BALANCE
        for row in self.bank_rows:
            balance += Decimal(row["credit"]) - Decimal(row["debit"])
            row["balance"] = money(balance)

    def summary_lines(self) -> list[str]:
        label_counts: dict[str, int] = {}
        for row in self.gt_rows:
            label_counts[row["edge_case_label"]] = (
                label_counts.get(row["edge_case_label"], 0) + 1
            )
        lines = [
            f"ledger rows:     {len(self.ledger_rows)}",
            f"settlement rows: {len(self.settlement_rows)}",
            f"bank rows:       {len(self.bank_rows)}",
            f"ground truth:    {len(self.gt_rows)} events",
            "",
            "edge-case distribution:",
        ]
        for label in sorted(label_counts):
            lines.append(f"  {label:<16} {label_counts[label]}")
        return lines


def generate(
    count: int,
    edge_cases: bool,
    seed: int,
    stress: bool = False,
    start: date = BASE_DATE,
) -> SyntheticGenerator:
    gen = SyntheticGenerator(seed=seed, start=start)
    for _ in range(count):
        gen.clean_event()
    if edge_cases:
        # Order is part of the seed contract: append new cases, never reorder.
        gen.add_cases(EDGE_CASE_COUNTS)
    if stress:
        gen.add_cases(STRESS_CASE_COUNTS)
    gen.finalize()
    return gen


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Generate ReconLoop synthetic data batch."
    )
    parser.add_argument(
        "--count", type=int, default=60, help="number of clean transactions"
    )
    parser.add_argument("--output", default="data/samples", help="output directory")
    parser.add_argument(
        "--seed", type=int, default=42, help="RNG seed for reproducibility"
    )
    parser.add_argument(
        "--edge-cases",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="inject labeled edge cases (default: on)",
    )
    parser.add_argument(
        "--stress",
        action="store_true",
        help="also inject breaks where identifiers agree but the money does not",
    )
    parser.add_argument(
        "--start",
        type=date.fromisoformat,
        default=BASE_DATE,
        help=f"first order date (default: {BASE_DATE})",
    )
    args = parser.parse_args(argv)

    if args.count < 1:
        parser.error("--count must be >= 1")

    gen = generate(
        count=args.count,
        edge_cases=args.edge_cases,
        seed=args.seed,
        stress=args.stress,
        start=args.start,
    )

    out_dir = Path(args.output)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_csv(out_dir / "internal_ledger.csv", LEDGER_COLUMNS, gen.ledger_rows)
    write_csv(
        out_dir / "gateway_settlement.csv", SETTLEMENT_COLUMNS, gen.settlement_rows
    )
    write_csv(out_dir / "bank_statement.csv", BANK_COLUMNS, gen.bank_rows)
    write_csv(out_dir / "ground_truth.csv", GROUND_TRUTH_COLUMNS, gen.gt_rows)

    print(
        f"Wrote 4 files to {out_dir} (seed={args.seed}, edge_cases={args.edge_cases})"
    )
    print("\n".join(gen.summary_lines()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
