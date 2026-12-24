"""End-to-end routing and diagnosis of individual breaks, from CSV to queue."""

import pytest

from backend.matching.diagnosis import rule_based_explanation
from backend.matching.pipeline import run_matching_pipeline

UTR = "HDFCN20260702000000001"
LEDGER = (
    "order_id,customer_name,amount,currency,order_date,payment_method,status,notes\n"
)
SETTLEMENT = (
    "settlement_id,txn_ref,merchant_id,gross_amount,fee,tax_on_fee,net_amount,"
    "settlement_date,utr_number,status\n"
)
BANK = "date,description,reference_no,debit,credit,balance\n"


def order(ref="o1", amount="1000.00", day="01", status="completed", currency="INR"):
    return f"{ref},A,{amount},{currency},2026-07-{day},UPI,{status},\n"


def settled(
    ref="o1",
    sid="s1",
    net="972.86",
    gross="1000.00",
    fee="23.00",
    tax="4.14",
    day="02",
    utr=UTR,
    status="processed",
):
    return f"{sid},{ref},m,{gross},{fee},{tax},{net},2026-07-{day},{utr},{status}\n"


def banked(credit="972.86", debit="0.00", day="02", utr=UTR, text="PAYOUT"):
    return f"2026-07-{day},{text},NEFT/{utr}/RZPPAYOUT,{debit},{credit},0\n"


@pytest.fixture
def run(tmp_path):
    def _run(ledger="", settlement="", bank=""):
        paths = []
        for name, text in (
            ("l", LEDGER + ledger),
            ("s", SETTLEMENT + settlement),
            ("b", BANK + bank),
        ):
            path = tmp_path / f"{name}.csv"
            path.write_text(text, encoding="utf-8")
            paths.append(str(path))
        return run_matching_pipeline(*paths)

    return _run


def _causes(records):
    return sorted(record.details["root_cause"] for record in records)


def test_clean_order_auto_matches(run):
    result = run(order(), settled(), banked())
    assert result.stats["match_rate"] == 1.0
    assert result.queue == []


def test_short_settlement_is_an_exception_not_a_match(run):
    result = run(order(), settled(net="10.00"), banked("10.00"))
    assert _causes(result.exceptions) == ["net_mismatch"]
    assert result.auto_matched == []
    assert result.stats["exposure_paise"] == 96286


@pytest.mark.parametrize(
    "ledger, settlement, bank, bucket, cause",
    [
        (order(), settled(gross="500.00"), banked(), "exceptions", "gross_mismatch"),
        (order(currency="USD"), settled(), banked(), "exceptions", "currency_mismatch"),
        (
            order(),
            settled(fee="45.00", tax="8.10", net="946.90"),
            banked("946.90"),
            "needs_review",
            "fee_overcharge",
        ),
        (order(), settled(), banked("900.00"), "exceptions", "bank_amount_mismatch"),
        (order(), settled(), "", "needs_review", "missing_bank_credit"),
        ("", settled(), banked(), "needs_review", "missing_ledger_order"),
        ("", settled(), "", "exceptions", "unidentified_settlement"),
        ("", "", banked(), "exceptions", "unidentified_bank_entry"),
        (order(status="pending"), "", "", "needs_review", "pending_settlement"),
        (order(), "", "", "exceptions", "unsettled_order"),
        (
            order(),
            settled(),
            banked("971.86", day="20"),
            "needs_review",
            "late_bank_credit",
        ),
    ],
)
def test_single_break(run, ledger, settlement, bank, bucket, cause):
    result = run(ledger, settlement, bank)
    assert _causes(getattr(result, bucket)) == [cause]
    assert result.auto_matched == []


def test_chargeback_points_at_its_settlement(run):
    result = run(
        order(),
        settled(
            net="-1000.00", gross="-1000.00", fee="0", tax="0", status="chargeback"
        ),
        banked("0.00", "1000.00", text="CHARGEBACK REVERSAL"),
    )
    assert _causes(result.exceptions) == _causes(result.needs_review) == ["chargeback"]
    assert result.exceptions[0].details["related_txn_ids"] == ["stl_s1"]


def test_order_paid_out_twice(run):
    other = "HDFCN20260702999999999"
    result = run(
        order(), settled() + settled(sid="s2", utr=other), banked() + banked(utr=other)
    )
    assert result.stats["match_rate"] == 1.0
    assert _causes(result.queue) == ["duplicate_settlement"]


def test_debit_never_settles_a_credit(run):
    result = run(order(), settled(net="-972.86"), banked())
    assert result.auto_matched == []


def test_weak_utr_similarity_needs_a_human(run):
    """Same bank, day and amount but a different serial (86% alike): do not auto-match."""
    result = run(
        order(),
        settled(utr="HDFCN20260702123456789"),
        banked(utr="HDFCN20260702715825678"),
    )
    assert result.auto_matched == []
    assert _causes(result.needs_review) == ["ambiguous_reference"]


def test_same_price_orders_with_typos_link_to_the_right_credit(run):
    a, b = "HDFCN20260702111111111", "HDFCN20260702999999999"
    result = run(
        order("o1") + order("o2"),
        settled("o1", "s1", utr=a) + settled("o2", "s2", utr=b),
        banked(utr=b[:-1]) + banked(utr=a[:-1]),
    )
    links = {r.txn_ids[0]: r.txn_ids[2] for r in result.auto_matched}
    assert links == {
        "led_o1": f"bnk_cr_NEFT/{a[:-1]}/RZPPAYOUT",
        "led_o2": f"bnk_cr_NEFT/{b[:-1]}/RZPPAYOUT",
    }


def test_buckets_always_sum_to_total_events(run):
    result = run(
        order("#1") + order("#1") + order("#2", status="pending") + order("o3"),
        settled("#1"),
        banked(),
    )
    stats = result.stats
    assert stats["total_events"] == 3
    assert (
        stats["auto_matched_count"],
        stats["review_count"],
        stats["exception_count"],
    ) == (1, 1, 1)


def test_every_queue_item_explains_itself(run):
    result = run(order() + order("o2"), settled(net="10.00"), banked("10.00"))
    for record in result.queue:
        text = rule_based_explanation(record)
        assert "₹" in text and "Suggested action:" in text and ".md" in text


def test_ingestion_reports_are_returned(run):
    result = run(order() + order("o2", amount="-1"), settled(), banked())
    assert result.ingestion[0]["rows_skipped"] == 1
