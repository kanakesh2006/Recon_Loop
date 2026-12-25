"""Ingestor for gateway_settlement.csv -> CanonicalTransaction list.

The canonical `amount` is `net_amount` (after fees); `fee` / `tax_on_fee` are
preserved in `raw_record`. Rows with a negative net_amount are money leaving the
merchant: the amount is stored positive with direction="debit".
"""

from __future__ import annotations

from .canonical import CanonicalTransaction, TxnType
from .common import IngestionReport, UniqueIds, parse_date, read_source, to_paise


def infer_txn_type(status: str | None, is_debit: bool = False) -> TxnType:
    value = (status or "").strip().lower()
    if "chargeback" in value or "reversal" in value:
        return "chargeback"
    if "refund" in value:
        return "refund"
    # A clawback the gateway did not label must not pass as an ordinary payment.
    return "adjustment" if is_debit else "payment"


def ingest_settlement(
    csv_path: str, report: IngestionReport | None = None
) -> list[CanonicalTransaction]:
    """Read the gateway settlement CSV into canonical transactions.

    Rows without a usable settlement_id / non-zero net_amount / settlement_date are
    skipped and recorded in `report`.
    """
    report = report or IngestionReport("settlement")
    ids = UniqueIds()
    transactions: list[CanonicalTransaction] = []

    for line_no, row in read_source(csv_path, "settlement", report):
        settlement_id = (row.get("settlement_id") or "").strip()
        net = to_paise(row.get("net_amount"))
        txn_date = parse_date(row.get("settlement_date"))

        if not settlement_id:
            report.skip(line_no, "missing settlement_id")
            continue
        if not net:
            report.skip(line_no, "net_amount is missing, invalid or zero")
            continue
        if txn_date is None:
            report.skip(line_no, "unrecognized settlement_date")
            continue

        is_debit = net < 0
        txn_id, is_duplicate = ids.claim(f"stl_{settlement_id}")
        transactions.append(
            CanonicalTransaction(
                txn_id=txn_id,
                source="settlement",
                amount=abs(net),
                currency="INR",
                date=txn_date,
                reference=(row.get("txn_ref") or "").strip(),
                counterparty=(row.get("merchant_id") or "").strip(),
                txn_type=infer_txn_type(row.get("status"), is_debit),
                direction="debit" if is_debit else "credit",
                is_duplicate=is_duplicate,
                raw_record=row,
            )
        )
        report.rows_ingested += 1
    return transactions
