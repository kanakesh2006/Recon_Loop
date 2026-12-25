"""Regression tests for real-world CSV quirks that used to lose rows or crash."""

from decimal import Decimal

import pytest

from backend.ingestion.bank_mapper import ingest_bank
from backend.ingestion.common import (
    IngestionError,
    IngestionReport,
    detect_source,
    parse_csv,
    parse_date,
    to_paise,
)
from backend.ingestion.ledger_mapper import ingest_ledger
from backend.ingestion.settlement_mapper import ingest_settlement

LEDGER = "order_id,customer_name,amount,currency,order_date,status\n"
SETTLEMENT = "settlement_id,txn_ref,net_amount,settlement_date,utr_number,status\n"


def _write(tmp_path, text, encoding="utf-8"):
    path = tmp_path / "file.csv"
    path.write_bytes(text.encode(encoding))
    return str(path)


def test_excel_bom_does_not_hide_the_first_column(tmp_path):
    path = _write(
        tmp_path, LEDGER + "o1,A,10.00,INR,2026-07-01,completed\n", "utf-8-sig"
    )
    assert [t.reference for t in ingest_ledger(path)] == ["o1"]


def test_windows_1252_file_is_readable(tmp_path):
    path = _write(
        tmp_path, LEDGER + "o1,José,10.00,INR,2026-07-01,completed\n", "cp1252"
    )
    assert ingest_ledger(path)[0].counterparty == "José"


def test_binary_file_is_rejected(tmp_path):
    with pytest.raises(IngestionError, match="not a plain-text CSV"):
        ingest_ledger(_write(tmp_path, "PK\x00\x00garbage"))


def test_hash_order_ids_are_not_mistaken_for_duplicates(tmp_path):
    rows = "#4521,A,10,INR,2026-07-01,completed\n" * 2 + "#4522,B,10,INR,2026-07-01,x\n"
    txns = ingest_ledger(_write(tmp_path, LEDGER + rows))
    assert [(t.reference, t.is_duplicate) for t in txns] == [
        ("#4521", False),
        ("#4521", True),
        ("#4522", False),
    ]


def test_bad_amounts_are_reported_instead_of_failing_the_batch(tmp_path):
    rows = "".join(
        f"o{i},A,{amount},INR,2026-07-01,completed\n"
        for i, amount in enumerate(["10.00", "-5.00", "0", "NaN", "abc"])
    )
    report = IngestionReport("ledger")
    assert len(ingest_ledger(_write(tmp_path, LEDGER + rows), report)) == 1
    assert (report.rows_read, report.rows_ingested, report.rows_skipped) == (5, 1, 4)
    assert [issue["line"] for issue in report.issues] == [3, 4, 5, 6]


def test_missing_columns_fail_loudly_and_name_the_likely_type(tmp_path):
    path = _write(tmp_path, "date,narration,reference_no,debit,credit\n")
    with pytest.raises(IngestionError, match="order_id.*looks like a bank file"):
        ingest_ledger(path)


def test_renamed_columns_are_recognized_and_originals_kept(tmp_path):
    path = _write(
        tmp_path,
        "Txn Date,Narration,Chq./Ref. No.,Withdrawal Amt.,Deposit Amt.\n"
        '01-Jul-2026,PAYOUT,NEFT/U1/X,,"1,234.50"\n',
    )
    txn = ingest_bank(path)[0]
    assert (txn.amount, txn.direction) == (Decimal("123450"), "credit")
    assert txn.raw_record["Deposit Amt."] == "1,234.50"
    assert txn.raw_record["credit"] == "1,234.50"


def test_unlabelled_negative_settlement_is_a_debit_adjustment(tmp_path):
    path = _write(tmp_path, SETTLEMENT + "s1,o1,-94.10,2026-07-02,U1,processed\n")
    txn = ingest_settlement(path)[0]
    assert (txn.txn_type, txn.direction) == ("adjustment", "debit")


def test_repeated_settlement_ids_stay_unique(tmp_path):
    path = _write(tmp_path, SETTLEMENT + "s1,o1,9.00,2026-07-02,U1,processed\n" * 2)
    assert [t.txn_id for t in ingest_settlement(path)] == ["stl_s1", "stl_s1#2"]


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("₹1,234.50", 123450),
        ("Rs. 500", 50000),
        ("(12.00)", -1200),
        ("", None),
        ("Infinity", None),
    ],
)
def test_to_paise(raw, expected):
    assert to_paise(raw) == expected


@pytest.mark.parametrize(
    "raw",
    ["2026-07-05", "05/07/2026", "05-07-2026", "5 Jul 2026", "2026-07-05T10:30:00"],
)
def test_parse_date_formats(raw):
    assert parse_date(raw).isoformat() == "2026-07-05"


def test_detect_source():
    assert detect_source(LEDGER.strip().split(",")) == "ledger"
    assert detect_source(SETTLEMENT.strip().split(",")) == "settlement"
    assert detect_source(["foo", "bar"]) is None


def test_parse_csv_respects_quoted_commas():
    headers, rows = parse_csv(b'a,b\n"1,000",x\n')
    assert (headers, rows) == (["a", "b"], [["1,000", "x"]])
