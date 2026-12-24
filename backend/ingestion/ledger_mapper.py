"""Ingestor for internal_ledger.csv -> CanonicalTransaction list."""

from __future__ import annotations

from .canonical import CanonicalTransaction, TxnType
from .common import IngestionReport, UniqueIds, parse_date, read_source, to_paise


def infer_txn_type(status: str | None) -> TxnType:
    value = (status or "").strip().lower()
    if "refund" in value:
        return "refund"
    if "chargeback" in value or "reversal" in value:
        return "chargeback"
    return "payment"


def ingest_ledger(
    csv_path: str, report: IngestionReport | None = None
) -> list[CanonicalTransaction]:
    """Read the ledger CSV into canonical transactions.

    Rows without a usable order_id / positive amount / date are skipped and recorded
    in `report`. A repeated order_id (the `duplicate_id` edge case) gets a `#2`, `#3`
    suffix on txn_id and is_duplicate=True, while `reference` keeps the raw order_id
    for matching.
    """
    report = report or IngestionReport("ledger")
    ids = UniqueIds()
    transactions: list[CanonicalTransaction] = []

    for line_no, row in read_source(csv_path, "ledger", report):
        order_id = (row.get("order_id") or "").strip()
        amount = to_paise(row.get("amount"))
        txn_date = parse_date(row.get("order_date"))

        if not order_id:
            report.skip(line_no, "missing order_id")
            continue
        if amount is None or amount <= 0:
            report.skip(line_no, "amount is missing, invalid or not positive")
            continue
        if txn_date is None:
            report.skip(line_no, "unrecognized order_date")
            continue

        txn_id, is_duplicate = ids.claim(f"led_{order_id}")
        transactions.append(
            CanonicalTransaction(
                txn_id=txn_id,
                source="ledger",
                amount=amount,
                currency=(row.get("currency") or "").strip().upper() or "INR",
                date=txn_date,
                reference=order_id,
                counterparty=(row.get("customer_name") or "").strip(),
                txn_type=infer_txn_type(row.get("status")),
                is_duplicate=is_duplicate,
                raw_record=row,
            )
        )
        report.rows_ingested += 1
    return transactions
