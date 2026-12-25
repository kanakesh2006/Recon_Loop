"""Ingestor for bank_statement.csv -> CanonicalTransaction list.

Credits become payments; debits get a txn_type inferred from keywords in the
description or reference (refund / chargeback, else adjustment). Exactly one canonical row per
bank row — a bundled payout credit ingests as a single row with the summed amount.
"""

from __future__ import annotations

from decimal import Decimal

from .canonical import CanonicalTransaction, TxnType
from .common import IngestionReport, UniqueIds, parse_date, read_source, to_paise

_ZERO = Decimal("0")


def infer_debit_type(narration: str | None) -> TxnType:
    value = (narration or "").lower()
    if "chargeback" in value or "reversal" in value:
        return "chargeback"
    if "refund" in value:
        return "refund"
    return "adjustment"


def ingest_bank(
    csv_path: str, report: IngestionReport | None = None
) -> list[CanonicalTransaction]:
    """Read the bank statement CSV into canonical transactions.

    Debits are accepted with either sign, since banks export both. Rows that are
    undated, unreferenced or carry no single amount are skipped and recorded in
    `report`.
    """
    report = report or IngestionReport("bank")
    ids = UniqueIds()
    transactions: list[CanonicalTransaction] = []

    for line_no, row in read_source(csv_path, "bank", report):
        txn_date = parse_date(row.get("date"))
        credit = to_paise(row.get("credit")) or _ZERO
        debit = abs(to_paise(row.get("debit")) or _ZERO)
        reference_no = (row.get("reference_no") or "").strip()
        description = (row.get("description") or "").strip()

        if txn_date is None:
            report.skip(line_no, "unrecognized date")
            continue
        if not reference_no:
            report.skip(line_no, "missing reference_no")
            continue
        if credit > 0 and debit > 0:
            report.skip(line_no, "both debit and credit set")
            continue
        if credit <= 0 and debit <= 0:
            report.skip(line_no, "no amount")
            continue

        is_debit = debit > 0
        txn_id, is_duplicate = ids.claim(
            f"bnk_{'dr' if is_debit else 'cr'}_{reference_no}"
        )
        transactions.append(
            CanonicalTransaction(
                txn_id=txn_id,
                source="bank",
                amount=debit if is_debit else credit,
                currency="INR",
                date=txn_date,
                reference=reference_no,
                counterparty=description,
                txn_type=(
                    infer_debit_type(f"{description} {reference_no}")
                    if is_debit
                    else "payment"
                ),
                direction="debit" if is_debit else "credit",
                is_duplicate=is_duplicate,
                raw_record=row,
            )
        )
        report.rows_ingested += 1
    return transactions
