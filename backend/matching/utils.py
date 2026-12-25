"""Small matching utilities: UTR extraction, amount/date diffs, rupee formatting."""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from backend.ingestion.canonical import CanonicalTransaction

_UTR_TOKEN = re.compile(r"[A-Za-z0-9]{12,30}")


def extract_utr(bank_reference: str) -> str | None:
    """Extract the UTR from a bank reference like 'NEFT/{utr}/RZPPAYOUT'.

    Slash-delimited references use the second segment. Other layouts
    ('NEFT-{utr}-RAZORPAY') use the token with the most digits that is long enough
    to be a UTR; failing that, the whole string is returned.
    """
    value = (bank_reference or "").strip()
    if not value:
        return None
    parts = value.split("/")
    if len(parts) > 1 and parts[1].strip():
        return parts[1].strip()
    tokens = [t for t in _UTR_TOKEN.findall(value) if sum(map(str.isdigit, t)) >= 8]
    if tokens:
        return max(tokens, key=lambda token: sum(map(str.isdigit, token)))
    return value


# Ledger statuses that mean no money is due.
_CLOSED_STATUSES = {
    "cancelled",
    "canceled",
    "declined",
    "expired",
    "failed",
    "void",
    "voided",
}


def is_closed_order(order: CanonicalTransaction) -> bool:
    status = str(order.raw_record.get("status") or "").strip().lower()
    return status in _CLOSED_STATUSES


def amount_diff_paise(a: Decimal, b: Decimal) -> Decimal:
    return abs(a - b)


def date_diff_days(d1: date, d2: date) -> int:
    return abs((d1 - d2).days)


def rupees(paise: Decimal | int) -> str:
    """Indian grouping, as on the dashboard: ₹2,02,135.49."""
    whole, fraction = f"{abs(Decimal(paise)) / 100:.2f}".split(".")
    grouped = re.sub(r"\d(?=(?:\d\d)+\d$)", r"\g<0>,", whole)
    return f"{'-' if paise < 0 else ''}₹{grouped}.{fraction}"
