"""End-to-end routing and diagnosis of individual breaks, from CSV to queue."""

import random
import re

import pytest

from backend.api.jobs import SAMPLES_DIR, SOURCE_FILENAMES, run_files
from backend.matching.diagnosis import rule_based_explanation
from backend.matching.events import best_status_by_order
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


def test_a_charged_back_order_is_one_item_with_its_reversal(run):
    result = run(
        order(),
        settled(
            net="-1000.00", gross="-1000.00", fee="0", tax="0", status="chargeback"
        ),
        banked("0.00", "1000.00", text="CHARGEBACK REVERSAL"),
    )
    (item,) = result.queue
    assert (item.status, item.details["root_cause"]) == ("exception", "chargeback")
    assert [txn_id[:4] for txn_id in item.txn_ids] == ["led_", "stl_", "bnk_"]
    assert "no settlement of the original payment" in item.details["reason"]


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


BUNDLE = settled("o1", "s1") + settled("o2", "s2")
BUNDLE_CREDIT = banked("1945.72")


def _statuses(result):
    references = {
        t.txn_id: t.reference for t in result.transactions if t.source == "ledger"
    }
    return best_status_by_order(result.records, references)


def test_a_bundled_payment_without_an_order_is_not_hidden(run):
    result = run(order("o1"), BUNDLE, BUNDLE_CREDIT)

    (item,) = result.queue
    assert item.txn_ids == ["stl_s2"]
    assert item.details["root_cause"] == "missing_ledger_order"
    assert item.details["exposure_paise"] == 97286
    assert _statuses(result) == {"o1": "auto_matched"}


def test_one_wrong_order_does_not_condemn_the_whole_bundle(run):
    result = run(order("o1") + order("o2", amount="1500.00"), BUNDLE, BUNDLE_CREDIT)

    (item,) = result.queue
    assert item.txn_ids == ["led_o2", "stl_s2"]
    assert item.details["root_cause"] == "gross_mismatch"
    assert _statuses(result) == {"o1": "auto_matched", "o2": "exception"}


def test_an_order_paid_twice_in_one_bundle_is_reported(run):
    twice = settled("o1", "s1") + settled("o1", "s2")
    result = run(order("o1"), twice, BUNDLE_CREDIT)
    assert _causes(result.queue) == ["duplicate_settlement"]
    assert _statuses(result) == {"o1": "auto_matched"}


def test_the_ledger_copy_with_the_right_amount_is_matched(run):
    copies = [order(amount="9000.00"), order(amount="1000.00")]
    for ledger in (copies, copies[::-1]):
        result = run("".join(ledger), settled(), banked())
        assert result.stats["match_rate"] == 1.0
        assert _causes(result.queue) == ["duplicate_ledger_entry"]
        assert result.queue[0].details["exposure_paise"] == 900000


def test_the_earlier_of_two_payments_is_the_match(run):
    early, late = settled(sid="s9"), settled(sid="s1", day="03", utr=UTR[:-1] + "9")
    credits = banked() + banked(day="03", utr=UTR[:-1] + "9")
    for settlements in (early + late, late + early):
        result = run(order(), settlements, credits)
        assert "stl_s9" in result.auto_matched[0].txn_ids


@pytest.mark.parametrize("status", ["failed", "Cancelled", "voided"])
def test_no_money_is_expected_for_a_closed_order(run, status):
    result = run(order(status=status))
    assert result.queue == []
    assert result.auto_matched[0].rule_or_model == "no_payment_due"


def test_payment_for_a_cancelled_order_needs_review(run):
    result = run(order(status="cancelled"), settled(), banked())
    assert _causes(result.needs_review) == ["closed_order_paid"]
    assert result.queue[0].details["exposure_paise"] == 97286


def test_a_chargeback_after_a_normal_sale_stays_a_separate_item(run):
    reversal = settled(
        sid="s2",
        net="-1000.00",
        gross="-1000.00",
        fee="0",
        tax="0",
        day="09",
        utr=UTR[:-1] + "9",
        status="chargeback",
    )
    debit = banked("0.00", "1000.00", "09", UTR[:-1] + "9", "CHARGEBACK")
    result = run(order(), settled() + reversal, banked() + debit)
    assert _statuses(result) == {"o1": "auto_matched"}
    assert _causes(result.queue) == ["chargeback"]


def test_queue_lists_exceptions_then_the_largest_amounts(run):
    orders = (
        order("small", "10.00", status="pending")
        + order("large", "900.00", status="pending")
        + order("lost", "5.00")
    )
    result = run(orders)
    assert [r.txn_ids[0] for r in result.queue] == [
        "led_lost",
        "led_large",
        "led_small",
    ]


def test_row_order_never_changes_the_outcome(tmp_path):
    def outcome(directory):
        result = run_files(directory)
        return sorted((r.status, r.rule_or_model, r.txn_ids) for r in result.records)

    for name in SOURCE_FILENAMES.values():
        header, *rows = (SAMPLES_DIR / name).read_text(encoding="utf-8").splitlines()
        shuffled = random.Random(7).sample(rows, len(rows))
        (tmp_path / name).write_text("\n".join([header, *shuffled]), encoding="utf-8")

    def without_copy_numbers(records):
        return sorted(
            (status, rule, sorted(re.sub(r"#\d+$", "", t) for t in ids))
            for status, rule, ids in records
        )

    assert without_copy_numbers(outcome(tmp_path)) == without_copy_numbers(
        outcome(SAMPLES_DIR)
    )
