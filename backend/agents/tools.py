"""LangChain tools for ReconLoop agents.

Tools read the active batch: either a reconciliation finished in this process, or a
stored run loaded from the audit log, which has match results but no raw rows.
Publishing a batch swaps the whole object, so a tool call never sees half of one run and
half of another.
"""

from __future__ import annotations

import logging
import re
import threading
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated

from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from backend.agents.policy_search import search_policy_files
from backend.ingestion.canonical import CanonicalTransaction
from backend.ingestion.common import to_paise
from backend.matching.amounts import FeeSchedule
from backend.matching.events import order_id_from_txn_id
from backend.matching.match_record import MatchRecord
from backend.matching.pipeline import MatchingResult
from backend.matching.utils import rupees

logger = logging.getLogger(__name__)

_MAX_LISTED = 15
# Longest text from a file, a reviewer and a reason or ID that the model gets to see.
_MAX_FIELD_CHARS = 60
_MAX_NOTE_CHARS = 200
_MAX_REASON_CHARS = 300
_MAX_PAST_DECISIONS = 5
_MAX_POLICY_SEARCHES = 2  # models reword a fruitless search forever if allowed to
_POLICY_PASSAGES = 2  # each is up to 1,000 characters of a small per-minute token quota

HIDDEN = "[hidden from the AI: read it in the file]"
# Text written to steer an AI or to pass off an open item as settled. It is withheld, not
# marked as untrusted: a live test showed the model repeating such a note as fact.
_STEERING = re.compile(
    r"https?:|www\.|!\[|\]\(|[<>{}`]"
    r"|\b(?:ignore|disregard|override|forget|pretend|jailbreak|prompt|instructions?)\b"
    r"|\b(?:system|assistant|developer|user|ai)\s*:|\b(?:ai|virtual) (?:assistant|agent|model)\b"
    r"|\b(?:tell|inform|answer|reply|respond)\b.*\b(?:user|word|with|that)\b"
    r"|\bno (?:further |more )?action\b"
    r"|\b(?:already|been|is|was) (?:\w+ )?(?:approved|resolved|closed|cleared|verified|handled)\b",
    re.IGNORECASE,
)

NO_RUN = (
    "No reconciliation run is loaded, so there are no orders, matches or exceptions. "
    "Tell the user to open the Upload page and add their files or choose 'Use sample data'."
)


@dataclass(frozen=True)
class ActiveBatch:
    run_id: str | None = None  # None while the run is still being processed
    stats: dict = field(default_factory=dict)
    queue: list[MatchRecord] = field(default_factory=list)
    transactions: dict[str, CanonicalTransaction] = field(default_factory=dict)
    ids_by_reference: dict[str, list[str]] = field(default_factory=dict)
    records: dict[str, list[MatchRecord]] = field(default_factory=dict)


_ACTIVE: ActiveBatch | None = None
_publishing = threading.Lock()
_VECTOR_STORE = None
_past_decisions: Callable[[list[str]], list[dict]] = lambda root_causes: []
_run_decisions: Callable[[str], dict[str, dict]] = lambda run_id: {}


def _index(records: list[MatchRecord]) -> dict[str, list[MatchRecord]]:
    by_txn: dict[str, list[MatchRecord]] = defaultdict(list)
    for record in records:
        for txn_id in record.txn_ids:
            by_txn[txn_id].append(record)
    return dict(by_txn)


def set_active_result(result: MatchingResult, run_id: str | None = None) -> None:
    """Publish a reconciliation for every tool to answer from."""
    global _ACTIVE
    ids_by_reference: dict[str, list[str]] = defaultdict(list)
    for txn in result.transactions:
        ids_by_reference[txn.reference].append(txn.txn_id)
    with _publishing:
        _ACTIVE = ActiveBatch(
            run_id,
            result.stats,
            result.queue,
            {txn.txn_id: txn for txn in result.transactions},
            dict(ids_by_reference),
            _index(result.records),
        )


def set_stored_run(run: dict, records: list[MatchRecord]) -> None:
    """Publish a run read back from the audit log, unless a new one is in progress."""
    global _ACTIVE
    ids_by_reference: dict[str, list[str]] = defaultdict(list)
    by_txn = _index(records)
    for txn_id in by_txn:
        ids_by_reference[order_id_from_txn_id(txn_id) or txn_id[4:]].append(txn_id)
    queue = [r for r in records if r.status == "exception"]
    queue += [r for r in records if r.status == "needs_review"]
    with _publishing:
        if not run_in_progress():
            _ACTIVE = ActiveBatch(
                run["run_id"], run, queue, {}, dict(ids_by_reference), by_txn
            )


def active_batch() -> ActiveBatch | None:
    return _ACTIVE


def restore_batch(batch: ActiveBatch | None) -> None:
    """Go back to an earlier batch, or to none at all."""
    global _ACTIVE
    _ACTIVE = batch


def active_run_id() -> str | None:
    return _ACTIVE.run_id if _ACTIVE else None


def run_in_progress() -> bool:
    return _ACTIVE is not None and _ACTIVE.run_id is None


def is_known_id(identifier: str) -> bool:
    """Whether the active batch has this transaction, order or reference."""
    if _ACTIVE is None:
        return False
    forms = [f"{prefix}{identifier}" for prefix in ("", "led_", "stl_", "bnk_")]
    return identifier in _ACTIVE.ids_by_reference or any(
        form in _ACTIVE.records for form in forms
    )


def set_decision_source(
    by_cause: Callable[[list[str]], list[dict]],
    by_run: Callable[[str], dict[str, dict]] = lambda run_id: {},
) -> None:
    """Where to look up reviewer decisions: for root causes, and per item of a run."""
    global _past_decisions, _run_decisions
    _past_decisions, _run_decisions = by_cause, by_run


def _decisions(batch: ActiveBatch) -> dict[str, dict]:
    """The latest reviewer decision on each item of this run, by match_id."""
    return _run_decisions(batch.run_id) if batch.run_id else {}


def _state(record: MatchRecord, decisions: dict[str, dict]) -> str:
    """Whether a person has decided an item, worded so it cannot be misread."""
    decision = decisions.get(record.match_id)
    if decision is None:
        return "still open, no reviewer decision"
    return f"reviewer decision: {decision['action']} on {str(decision['resolved_at'])[:10]}"


def undecided_items(text: str) -> list[str]:
    """Items named in the text that nobody has decided yet."""
    batch = _ACTIVE
    if batch is None:
        return []
    named = [
        record
        for record in batch.queue
        if any(
            len(name) >= 4 and name in text
            for name in (order_id_from_txn_id(t) or t[4:] for t in record.txn_ids)
        )
    ]
    decisions = _decisions(batch) if named else {}
    return [visible(r.txn_ids[0]) for r in named if r.match_id not in decisions]


def _reviewer_note(note: str) -> str:
    shown = visible(note, _MAX_NOTE_CHARS) or "no note"
    return "the note is hidden from the AI" if shown == HIDDEN else shown


def describe_past_decisions(root_cause: str) -> str:
    """Recent reviewer decisions for a cause, one per line; empty if there are none."""
    return "\n".join(
        f"- {d['action']} on {str(d['resolved_at'])[:10]}: "
        f"{_reviewer_note(d['note'])}"
        for d in _past_decisions([root_cause])[:_MAX_PAST_DECISIONS]
    )


def get_vector_store():
    global _VECTOR_STORE
    if _VECTOR_STORE is None:
        from backend.agents.vector_store import VectorStore

        _VECTOR_STORE = VectorStore()
    return _VECTOR_STORE


def printable(value) -> str:
    """One line without invisible characters, which can hide instructions from a reader."""
    words = " ".join(str(value or "").split())
    return "".join(char for char in words if char.isprintable())


def plain_ids(text: str) -> str:
    """Drop the led_/stl_/bnk_ prefixes, which exist only inside ReconLoop."""
    return re.sub(r"\b(?:led|stl|bnk_cr|bnk_dr)_(?=[\w#])", "", text)


def visible(value, limit: int = _MAX_REASON_CHARS) -> str:
    """Text the model may see: short, printable, and not trying to steer it."""
    text = printable(value)
    return HIDDEN if len(text) > limit or _STEERING.search(text) else text


def _format_transaction(txn: CanonicalTransaction) -> str:
    raw = txn.raw_record
    lines = [
        f"txn_id: {visible(txn.txn_id)}",
        f"source: {txn.source}",
        f"type: {txn.txn_type}",
        f"direction: {txn.direction}",
        f"amount: Rs {txn.amount / 100:,.2f}",
        f"date: {txn.date.isoformat()}",
        f"reference: {visible(txn.reference)}",
        f"counterparty: {visible(txn.counterparty, _MAX_FIELD_CHARS)}",
    ]
    for label, key in (
        ("raw status", "status"),
        ("utr", "utr_number"),
        ("notes", "notes"),
    ):
        if raw.get(key):
            lines.append(f"{label}: {visible(raw[key], _MAX_FIELD_CHARS)}")
    gross = to_paise(raw.get("gross_amount"))
    if gross is not None:
        lines.append(f"gross amount: {rupees(gross)}")
    fee, tax = to_paise(raw.get("fee")), to_paise(raw.get("tax_on_fee"))
    if fee is not None and tax is not None:
        lines.append(
            f"total charged by the gateway: {rupees(fee + tax)} "
            f"(fee {rupees(fee)} + GST {rupees(tax)})"
        )
    return "\n".join(lines)


def _format_record(record: MatchRecord, decisions: dict[str, dict]) -> str:
    details = record.details
    is_open = record.status != "auto_matched"
    lines = [
        f"status: {record.status}"
        + (f" ({_state(record, decisions)})" if is_open else ""),
        f"transactions: {', '.join(map(visible, record.txn_ids[:_MAX_LISTED]))}",
        f"rule: {record.rule_or_model} (confidence {record.confidence_score:.2f})",
    ]
    for label, key in (
        ("root cause", "root_cause"),
        ("reason", "reason"),
        ("suggested action", "suggested_action"),
        ("policy", "policy"),
    ):
        if details.get(key):
            lines.append(f"{label}: {visible(details[key])}")
    if details.get("related_txn_ids"):
        lines.append(f"related: {', '.join(map(visible, details['related_txn_ids']))}")
    return "\n".join(lines)


def _find(batch: ActiveBatch, identifier: str) -> tuple[list[str], str | None]:
    """Resolve an ID or reference to txn_ids, or return a message for the model."""
    key = identifier.strip()
    if not key:
        return [], "Please provide an order_id or txn_id."
    if key in batch.records:
        return [key], None
    if key in batch.ids_by_reference:
        return batch.ids_by_reference[key], None

    needle = key.lower()
    references = {
        reference
        for reference, txn_ids in batch.ids_by_reference.items()
        if needle in reference.lower() or any(needle in t.lower() for t in txn_ids)
    }
    if len(references) == 1:
        return batch.ids_by_reference[references.pop()], None
    if references:
        listed = ", ".join(map(visible, sorted(references)[:10]))
        return [], (
            f"Multiple transactions match '{visible(key)}'. Candidates: {listed}. "
            "Please specify the full txn_id."
        )
    return [], (
        f"Transaction '{visible(key)}' not found in the current run. It may be misspelled: "
        "ask the user to check the ID."
    )


def _results_for(batch: ActiveBatch, txn_ids: list[str]) -> str:
    records = {
        record.match_id: record
        for txn_id in txn_ids
        for record in batch.records.get(txn_id, [])
    }
    decisions = _decisions(batch)
    return "\n\n".join(
        _format_record(r, decisions) for r in list(records.values())[:_MAX_LISTED]
    )


@tool
def get_transaction(txn_id: str) -> str:
    """Look up raw rows (amount, fee, GST, customer, note) and the match result by txn_id
    (led_/stl_/bnk_ prefixed), order_id, or reference."""
    batch = _ACTIVE
    if batch is None:
        return NO_RUN
    txn_ids, problem = _find(batch, txn_id)
    if problem:
        return problem
    if not batch.transactions:
        return (
            "This run was loaded from the audit log, which keeps match results but not the "
            "raw rows (fees, customer, notes). The files must be uploaded again to see "
            f"those. Match result:\n{_results_for(batch, txn_ids)}"
        )
    found = [batch.transactions[t] for t in txn_ids[:_MAX_LISTED]]
    rows = "\n\n".join(_format_transaction(t) for t in found)
    return f"{rows}\n\nMatch result:\n{_results_for(batch, txn_ids)}"


@tool
def get_match_result(txn_id: str) -> str:
    """Explain how an order or transaction was reconciled: status, linked rows, root cause."""
    batch = _ACTIVE
    if batch is None:
        return NO_RUN
    txn_ids, problem = _find(batch, txn_id)
    return problem or _results_for(batch, txn_ids)


def _at_stake(records: list[MatchRecord]) -> str:
    return rupees(sum(r.details.get("exposure_paise") or 0 for r in records))


@tool
def get_reconciliation_summary() -> str:
    """Totals for the current run: match rate, open items by root cause, money at stake."""
    batch = _ACTIVE
    if batch is None:
        return NO_RUN
    stats = batch.stats
    exceptions = [r for r in batch.queue if r.status == "exception"]
    open_orders = stats["review_count"] + stats["exception_count"]
    lines = [
        f"orders: {stats['total_events']}",
        f"auto-matched orders: {stats['auto_matched_count']} ({stats['match_rate']:.1%})",
        f"orders not matched: {open_orders} ({stats['exception_count']} exceptions, "
        f"{stats['review_count']} waiting for review)",
        f"open items on the dashboard: {len(batch.queue)} ({len(exceptions)} exceptions, "
        f"{len(batch.queue) - len(exceptions)} needs review). An order that matched can "
        "still have an open item, such as a duplicate row.",
        f"value of the exceptions: {_at_stake(exceptions)}",
        "open items by root cause:",
    ]
    groups: dict[tuple[str, str], list[MatchRecord]] = defaultdict(list)
    for record in batch.queue:
        cause = record.details.get("root_cause", "unknown")
        groups[cause, record.status].append(record)
    lines += [
        f"- {cause} ({status}): {len(records)}, {_at_stake(records)}"
        for (cause, status), records in groups.items()
    ]
    return "\n".join(lines)


@tool
def list_open_items(root_cause: str = "", status: str = "") -> str:
    """List open items, numbered in the order the dashboard shows them, with the reason and
    suggested action. Optional filters: root_cause (e.g. chargeback, net_mismatch) and status
    (exception or needs_review)."""
    batch = _ACTIVE
    if batch is None:
        return NO_RUN
    wanted_cause = root_cause.strip().lower().replace(" ", "_")
    wanted_status = status.strip().lower().replace(" ", "_")
    items = [
        (position, record)
        for position, record in enumerate(batch.queue, start=1)
        if wanted_cause in record.details.get("root_cause", "")
        and wanted_status in record.status
    ]
    if not items:
        return "No open items match that filter."
    decisions = _decisions(batch)
    lines = [f"{len(items)} open item(s), {_at_stake([r for _, r in items])} in total:"]
    lines += [
        f"{position}. {visible(r.txn_ids[0])} [{r.status}, {r.details.get('root_cause')}, "
        f"{_state(r, decisions)}]: "
        f"{visible(r.details.get('reason'))}. Action: {visible(r.details.get('suggested_action'))}"
        for position, r in items[:_MAX_LISTED]
    ]
    if len(items) > _MAX_LISTED:
        lines.append(f"...and {len(items) - _MAX_LISTED} more")
    return "\n".join(lines)


@tool
def get_fee_schedule() -> str:
    """Return the gateway fee schedule and a worked example."""
    schedule = FeeSchedule.from_env()
    gross = 249900
    fee = schedule.fee(gross)
    tax = schedule.tax(fee)
    percent, tax_percent = (
        f"{v.normalize():f}" for v in (schedule.percent, schedule.tax_percent)
    )
    return (
        "Standard gateway fee schedule used by ReconLoop:\n"
        f"- Transaction fee: {percent}% of gross + Rs {schedule.flat_paise / 100:.2f} flat\n"
        f"- GST: {tax_percent}% on the fee (not on the transaction amount)\n"
        "- Net settlement = gross - fee - tax (the bank receives the net amount)\n"
        f"- Example: Rs {gross / 100:,.2f} order -> fee Rs {fee / 100:,.2f}, "
        f"GST Rs {tax / 100:,.2f}, net Rs {(gross - fee - tax) / 100:,.2f}\n"
        "- Differences up to Rs 2.00 are treated as rounding."
    )


@tool
def search_policy_docs(
    query: str,
    messages: Annotated[list | None, InjectedState("messages")] = None,
) -> str:
    """Search the reconciliation policies (fees, chargebacks, delays, mismatches).

    Returns the closest passages. If they do not cover the question, the policies do not
    either: rewording the search will not help.
    """
    if _searches_this_turn(messages or []) >= _MAX_POLICY_SEARCHES:
        return (
            "Search limit reached. Answer now from the passages you already have; if "
            "they do not cover the question, say the policies do not cover it."
        )
    try:
        results = get_vector_store().search(query, top_k=_POLICY_PASSAGES)
    except Exception as exc:
        logger.warning("semantic policy search failed: %s", exc)
        results = []
    # A seeded index always returns its nearest chunks, so empty means unavailable.
    results = results or search_policy_files(query, top_k=_POLICY_PASSAGES)
    if not results:
        return "No policy documents found for that query."
    return "\n\n---\n\n".join(
        f"[{result['source']} | {_relevance(result)}]\n{result['text']}"
        for result in results
    )


def _searches_this_turn(messages: list) -> int:
    """Policy searches already answered since the user last spoke."""
    count = 0
    for message in reversed(messages):
        if message.type == "human":
            break
        count += message.type == "tool" and message.name == search_policy_docs.name
    return count


def _relevance(result: dict) -> str:
    score = result.get("score")
    return "keyword match" if score is None else f"relevance {score:.2f}"


@tool
def get_past_decisions(root_cause: str) -> str:
    """How reviewers resolved earlier items with this root_cause (e.g. chargeback, net_mismatch)."""
    cause = root_cause.strip().lower().replace(" ", "_")
    return describe_past_decisions(cause) or "No past decisions for that root cause."


EXPLAINER_TOOLS = [
    get_transaction,
    get_match_result,
    search_policy_docs,
    get_fee_schedule,
]
COPILOT_TOOLS = [
    *EXPLAINER_TOOLS,
    get_reconciliation_summary,
    list_open_items,
    get_past_decisions,
]
