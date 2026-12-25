"""Event-level view of match records.

One event is one ledger order, however many rows or records it touches: a bundled
payout is one record but several events, a duplicated order is two rows but one
event. Every reported count and rate uses this unit so the numbers add up.
"""

from __future__ import annotations

import re

from .match_record import MatchRecord

STATUS_PRIORITY = {"auto_matched": 0, "needs_review": 1, "exception": 2}
LEDGER_PREFIX = "led_"
_DUPLICATE_SUFFIX = re.compile(r"#\d+$")


def order_id_from_txn_id(txn_id: str) -> str | None:
    """Recover the order_id from a ledger txn_id; None for other sources."""
    if not txn_id.startswith(LEDGER_PREFIX):
        return None
    return _DUPLICATE_SUFFIX.sub("", txn_id[len(LEDGER_PREFIX) :])


def best_status_by_order(
    records: list[MatchRecord], references: dict[str, str] | None = None
) -> dict[str, str]:
    """Most favorable status per order across all records covering it.

    `references` maps ledger txn_id -> order_id and should be passed when known:
    parsing the ID cannot tell order "A#2" from the second copy of order "A".
    """
    references = references or {}
    best: dict[str, str] = {}
    for record in records:
        for txn_id in record.txn_ids:
            order_id = references.get(txn_id) or order_id_from_txn_id(txn_id)
            if order_id is None:
                continue
            current = best.get(order_id)
            if (
                current is None
                or STATUS_PRIORITY[record.status] < STATUS_PRIORITY[current]
            ):
                best[order_id] = record.status
    return best
