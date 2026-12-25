"""Shared ingestion plumbing: CSV decoding, header recognition, value parsing, and
the per-file report of what was read and what had to be skipped.

Every mapper goes through `read_source`, so a file with a BOM, renamed columns or
unparseable rows behaves the same way whichever source it belongs to.
"""

from __future__ import annotations

import csv
import io
import re
import sys
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from pathlib import Path
from typing import Iterator, Literal

Source = Literal["ledger", "settlement", "bank"]
SOURCES: tuple[Source, ...] = ("ledger", "settlement", "bank")

_PAISE = Decimal("100")
_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%d %b %Y",
    "%d-%b-%Y",
    "%d %B %Y",
)
_MAX_REPORTED_ISSUES = 50

# Canonical column -> accepted alternatives, after header normalization.
# Order matters: earlier aliases win when a file contains several candidates.
_ALIASES: dict[Source, dict[str, tuple[str, ...]]] = {
    "ledger": {
        "order_id": ("order_no", "order_number", "order_ref", "order"),
        "customer_name": ("customer", "buyer_name", "client_name"),
        "amount": ("order_amount", "gross_amount", "order_total", "total_amount"),
        "currency": ("currency_code",),
        "order_date": ("date", "created_at", "created_on", "transaction_date"),
        "payment_method": ("method", "payment_mode"),
        "status": ("order_status", "payment_status"),
        "notes": ("remarks", "comment", "comments"),
    },
    "settlement": {
        "settlement_id": ("setl_id", "settlement_no", "settlement_ref"),
        "txn_ref": ("order_id", "order_receipt", "order_ref", "merchant_order_id"),
        "merchant_id": ("mid", "merchant"),
        "gross_amount": ("gross", "transaction_amount", "amount"),
        "fee": ("fees", "gateway_fee", "mdr", "commission"),
        "tax_on_fee": ("tax", "gst", "gst_on_fee", "fee_tax"),
        "net_amount": ("net", "settled_amount", "amount_settled", "settlement_amount"),
        "settlement_date": ("settled_at", "settled_on", "payout_date", "date"),
        "utr_number": ("utr", "settlement_utr", "payout_utr", "bank_utr"),
        "status": ("settlement_status", "type", "entity_type"),
    },
    "bank": {
        "date": ("txn_date", "transaction_date", "value_date", "posting_date"),
        "description": ("narration", "particulars", "details", "remarks"),
        "reference_no": (
            "reference",
            "ref_no",
            "reference_number",
            "chq_ref_no",
            "cheque_ref_no",
            "utr",
            "utr_number",
        ),
        "debit": ("withdrawal", "withdrawal_amt", "withdrawal_amount", "debit_amount"),
        "credit": ("deposit", "deposit_amt", "deposit_amount", "credit_amount"),
        "balance": ("closing_balance", "running_balance", "available_balance"),
    },
}

REQUIRED_COLUMNS: dict[Source, tuple[str, ...]] = {
    "ledger": ("order_id", "amount", "order_date"),
    "settlement": (
        "settlement_id",
        "txn_ref",
        "net_amount",
        "settlement_date",
        "utr_number",
    ),
    "bank": ("date", "reference_no", "debit", "credit"),
}


class IngestionError(ValueError):
    """The file cannot be ingested at all; the message is safe to show a user."""


@dataclass
class IngestionReport:
    """What happened to every row of one source file."""

    source: Source
    rows_read: int = 0
    rows_ingested: int = 0
    issues: list[dict] = field(default_factory=list)

    @property
    def rows_skipped(self) -> int:
        return self.rows_read - self.rows_ingested

    def skip(self, line_no: int, reason: str) -> None:
        if len(self.issues) < _MAX_REPORTED_ISSUES:
            self.issues.append({"line": line_no, "reason": reason})
        print(
            f"[{self.source}_mapper] skipping malformed row {line_no}: {reason}",
            file=sys.stderr,
        )

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "rows_read": self.rows_read,
            "rows_ingested": self.rows_ingested,
            "rows_skipped": self.rows_skipped,
            "issues": list(self.issues),
        }


def normalize_header(header: str) -> str:
    """'Chq./Ref. No.' -> 'chq_ref_no'."""
    return re.sub(r"[^a-z0-9]+", "_", (header or "").strip().lower()).strip("_")


def resolve_columns(source: Source, headers: list[str]) -> dict[str, str]:
    """Map canonical column names to the headers actually present in the file.

    Exact canonical names are claimed first so an alias can never steal a column
    that belongs to another field.
    """
    available: dict[str, str] = {}
    for header in headers:
        available.setdefault(normalize_header(header), header)

    aliases = _ALIASES[source]
    resolved = {name: available[name] for name in aliases if name in available}
    claimed = set(resolved.values())
    for canonical, alternatives in aliases.items():
        if canonical in resolved:
            continue
        for alternative in alternatives:
            header = available.get(alternative)
            if header is not None and header not in claimed:
                resolved[canonical] = header
                claimed.add(header)
                break
    return resolved


def missing_columns(source: Source, headers: list[str]) -> list[str]:
    resolved = resolve_columns(source, headers)
    return [name for name in REQUIRED_COLUMNS[source] if name not in resolved]


def detect_source(headers: list[str]) -> Source | None:
    """Best-fitting source whose required columns are all present, else None."""
    normalized = {normalize_header(header) for header in headers}
    candidates = []
    for source in SOURCES:
        if missing_columns(source, headers):
            continue
        exact_hits = len(normalized & set(_ALIASES[source]))
        candidates.append((exact_hits, len(REQUIRED_COLUMNS[source]), source))
    return max(candidates)[2] if candidates else None


def decode_csv(content: bytes) -> str:
    """Decode CSV bytes as UTF-8 (with or without BOM), else Windows-1252."""
    if b"\x00" in content[:4096]:
        raise IngestionError("file is not a plain-text CSV")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")


def parse_csv(content: bytes) -> tuple[list[str], list[list[str]]]:
    """Return (headers, data rows); quoted commas and newlines are respected."""
    rows = [row for row in csv.reader(io.StringIO(decode_csv(content))) if any(row)]
    if not rows:
        return [], []
    return [header.strip() for header in rows[0]], rows[1:]


def check_columns(source: Source, headers: list[str]) -> None:
    """Raise IngestionError, naming the likely mix-up, if required columns are absent."""
    missing = missing_columns(source, headers)
    if missing:
        hint = detect_source(headers)
        suffix = f" (it looks like a {hint} file)" if hint and hint != source else ""
        raise IngestionError(
            f"{source} file is missing required column(s): {', '.join(missing)}{suffix}"
        )


def read_source(
    csv_path: str, source: Source, report: IngestionReport
) -> Iterator[tuple[int, dict]]:
    """Yield (line number, row) with canonical keys added to the original columns.

    Raises IngestionError when required columns are absent, because skipping every
    row would otherwise look like a successful run over an empty file.
    """
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"{source} CSV not found: {csv_path}")

    reader = csv.DictReader(io.StringIO(decode_csv(path.read_bytes()), newline=""))
    headers = [header for header in (reader.fieldnames or []) if header]
    check_columns(source, headers)

    columns = resolve_columns(source, headers)
    for row in reader:
        report.rows_read += 1
        original = {key: value for key, value in row.items() if key is not None}
        canonical = {name: original.get(header) for name, header in columns.items()}
        yield reader.line_num, {**original, **canonical}


@lru_cache(maxsize=4096)  # statements repeat a few dates across thousands of rows
def parse_date(raw: str | None) -> date | None:
    """Parse common statement date formats (day-first for numeric dates)."""
    value = (raw or "").strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(value).date()
    except ValueError:
        return None


def to_paise(raw) -> Decimal | None:
    """Convert a rupee string like '1,234.50' to integer paise (Decimal 123450).

    Accounting-style parentheses mean negative. Returns None when unparseable.
    """
    value = re.sub(r"(?i)₹|\brs\.?|\binr\b|[,\s]", "", str(raw or ""))
    if value.startswith("(") and value.endswith(")"):
        value = f"-{value[1:-1]}"
    if not value:
        return None
    try:
        amount = Decimal(value)
        return (amount * _PAISE).quantize(Decimal("1")) if amount.is_finite() else None
    except InvalidOperation:
        return None


class UniqueIds:
    """Suffixes repeated IDs with #2, #3, ... so txn_id stays unique per source."""

    def __init__(self) -> None:
        self._seen: dict[str, int] = {}

    def claim(self, base_id: str) -> tuple[str, bool]:
        """Return (unique id, whether base_id had been seen before)."""
        count = self._seen.get(base_id, 0) + 1
        self._seen[base_id] = count
        return (base_id, False) if count == 1 else (f"{base_id}#{count}", True)
