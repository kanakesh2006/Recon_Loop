"""Amount reconciliation: shared identifiers must never hide missing money."""

from decimal import Decimal

import pytest
from factories import ledger_txn, settlement_txn

from backend.matching.amounts import FeeSchedule, check_amounts


def _pair(net, gross="1000.00", fee="23.00", tax="4.14", **settlement):
    led = ledger_txn(amount_paise=100000)
    stl = settlement_txn(amount_paise=net, **settlement)
    stl.raw_record.update(gross_amount=gross, fee=fee, tax_on_fee=tax)
    return led, stl


def _code(led, stl):
    finding, _ = check_amounts(led, stl, FeeSchedule())
    return finding.code if finding else None


def test_fee_schedule_matches_documented_example():
    schedule = FeeSchedule()
    fee = schedule.fee(Decimal(249900))
    assert (fee, schedule.tax(fee)) == (Decimal(5298), Decimal(954))


def test_expected_net_passes():
    assert _code(*_pair(97286)) is None


@pytest.mark.parametrize(
    "delta, code",
    [(200, None), (-200, None), (201, "net_mismatch"), (-201, "net_mismatch")],
)
def test_rounding_tolerance_boundary(delta, code):
    assert _code(*_pair(97286 - delta)) == code


def test_short_settlement_reports_signed_variance():
    finding, _ = check_amounts(*_pair(50000), FeeSchedule())
    assert finding.code == "net_mismatch"
    assert finding.variance_paise == 47286


def test_gross_mismatch_wins_over_net():
    assert _code(*_pair(48000, gross="500.00")) == "gross_mismatch"


def test_declared_refund_may_be_short_but_not_over():
    refund = {"txn_type": "refund", "status": "refund"}
    finding, info = check_amounts(*_pair(77286, **refund), FeeSchedule())
    assert finding is None
    assert info["implied_refund_paise"] == 20000
    assert _code(*_pair(99000, **refund)) == "net_mismatch"


def test_overcharged_fee_is_flagged_even_when_the_row_adds_up():
    assert _code(*_pair(94690, fee="45.00", tax="8.10")) == "fee_overcharge"


def test_custom_schedule_from_env(monkeypatch):
    monkeypatch.setenv("FEE_PERCENT", "4.2")
    led, stl = _pair(94690, fee="45.00", tax="8.10")
    assert check_amounts(led, stl, FeeSchedule.from_env())[0] is None


def test_missing_fee_columns_fall_back_to_the_schedule():
    led, stl = ledger_txn(amount_paise=100000), settlement_txn(amount_paise=97286)
    assert _code(led, stl) is None
    assert _code(led, settlement_txn(amount_paise=60000)) == "net_mismatch"


def test_currency_mismatch():
    led, stl = _pair(97286)
    led.currency = "USD"
    assert _code(led, stl) == "currency_mismatch"
