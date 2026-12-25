from datetime import date
from decimal import Decimal

import pytest

from backend.matching.utils import (
    amount_diff_paise,
    date_diff_days,
    extract_utr,
    rupees,
)


@pytest.mark.parametrize(
    "paise, shown",
    [
        (0, "₹0.00"),
        (160300, "₹1,603.00"),
        (9994300, "₹99,943.00"),
        (20213549, "₹2,02,135.49"),
        (Decimal("1234567890"), "₹1,23,45,678.90"),
        (-160300, "-₹1,603.00"),
    ],
)
def test_rupees_use_indian_grouping_like_the_dashboard(paise, shown):
    assert rupees(paise) == shown


def test_extract_utr_standard_neft():
    assert (
        extract_utr("NEFT/HDFCN20260705692749116/RZPPAYOUT") == "HDFCN20260705692749116"
    )


def test_extract_utr_reversal_format():
    assert (
        extract_utr("REV/HDFCN20260705692749116/CHARGEBACK") == "HDFCN20260705692749116"
    )


def test_extract_utr_no_slash_fallback():
    assert extract_utr("HDFCN20260705692749116") == "HDFCN20260705692749116"


def test_extract_utr_empty_returns_none():
    assert extract_utr("") is None
    assert extract_utr("   ") is None


def test_amount_diff_paise():
    assert amount_diff_paise(Decimal("98000"), Decimal("98150")) == Decimal(150)
    assert amount_diff_paise(Decimal("98150"), Decimal("98000")) == Decimal(150)
    assert amount_diff_paise(Decimal("100"), Decimal("100")) == Decimal(0)


def test_date_diff_days():
    assert date_diff_days(date(2026, 7, 5), date(2026, 7, 2)) == 3
    assert date_diff_days(date(2026, 7, 2), date(2026, 7, 5)) == 3
    assert date_diff_days(date(2026, 7, 2), date(2026, 7, 2)) == 0
