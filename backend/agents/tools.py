"""LangChain tools for ReconLoop agents.

Tools read the active batch: the transactions and match results of the most recent
reconciliation in this process. Publishing a new batch swaps the whole object, so a
tool call never sees half of one run and half of another.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Annotated

from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from backend.agents.policy_search import search_policy_files
from backend.ingestion.canonical import CanonicalTransaction
from backend.matching.amounts import FeeSchedule
from backend.matching.match_record import MatchRecord
from backend.matching.pipeline import MatchingResult
from backend.matching.utils import rupees

logger = logging.getLogger(__name__)

_MAX_LISTED = 15
_MAX_FIELD_CHARS = 200
_MAX_PAST_DECISIONS = 5
_MAX_POLICY_SEARCHES = 2  # models reword a fruitless search forever if allowed to
_POLICY_PASSAGES = 2  # each is up to 1,000 characters of a small per-minute token quota


@dataclass(frozen=True)
class ActiveBatch:
    by_id: dict[str, CanonicalTransaction] = field(default_factory=dict)
    by_reference: dict[str, list[CanonicalTransaction]] = field(default_factory=dict)
    records: dict[str, list[MatchRecord]] = field(default_factory=dict)
    result: MatchingResult | None = None


_ACTIVE = ActiveBatch()
_VECTOR_STORE = None
_past_decisions: Callable[[list[str]], list[dict]] = lambda root_causes: []


def set_active_result(result: MatchingResult) -> None:
    """Publish a finished reconciliation for every tool to answer from."""
    global _ACTIVE
    by_reference: dict[str, list[CanonicalTransaction]] = defaultdict(list)
    for txn in result.transactions:
        by_reference[txn.reference].append(txn)
    records: dict[str, list[MatchRecord]] = defaultdict(list)
    for record in result.records:
        for txn_id in record.txn_ids:
            records[txn_id].append(record)
    _ACTIVE = ActiveBatch(
        {txn.txn_id: txn for txn in result.transactions},
        dict(by_reference),
        dict(records),
        result,
    )


def has_active_batch() -> bool:
    return bool(_ACTIVE.by_id)


def set_decision_source(source: Callable[[list[str]], list[dict]]) -> None:
    """Where to look up how reviewers resolved earlier items of a root cause."""
    global _past_decisions
    _past_decisions = source


def describe_past_decisions(root_cause: str) -> str:
    """Recent reviewer decisions for a cause, one per line; empty if there are none."""
    return "\n".join(
        f"- {d['action']} on {str(d['resolved_at'])[:10]}: {_clip(d['note']) or 'no note'}"
        for d in _past_decisions([root_cause])[:_MAX_PAST_DECISIONS]
    )


def get_vector_store():
    global _VECTOR_STORE
    if _VECTOR_STORE is None:
        from backend.agents.vector_store import VectorStore

        _VECTOR_STORE = VectorStore()
    return _VECTOR_STORE


def _clip(value) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= _MAX_FIELD_CHARS else f"{text[:_MAX_FIELD_CHARS]}..."


def _format_transaction(txn: CanonicalTransaction) -> str:
    raw = txn.raw_record
    lines = [
        f"txn_id: {txn.txn_id}",
        f"source: {txn.source}",
        f"type: {txn.txn_type}",
        f"direction: {txn.direction}",
        f"amount: Rs {txn.amount / 100:,.2f}",
        f"date: {txn.date.isoformat()}",
        f"reference: {_clip(txn.reference)}",
        f"counterparty: {_clip(txn.counterparty)}",
    ]
    for label, key in (
        ("raw status", "status"),
        ("gross amount", "gross_amount"),
        ("fee", "fee"),
        ("tax on fee", "tax_on_fee"),
        ("utr", "utr_number"),
        ("notes", "notes"),
    ):
        if raw.get(key):
            lines.append(f"{label}: {_clip(raw[key])}")
    return "\n".join(lines)


def _format_record(record: MatchRecord) -> str:
    details = record.details
    lines = [
        f"status: {record.status}",
        f"transactions: {', '.join(record.txn_ids)}",
        f"rule: {record.rule_or_model} (confidence {record.confidence_score:.2f})",
    ]
    for label, key in (
        ("root cause", "root_cause"),
        ("reason", "reason"),
        ("suggested action", "suggested_action"),
        ("policy", "policy"),
    ):
        if details.get(key):
            lines.append(f"{label}: {_clip(details[key])}")
    if details.get("related_txn_ids"):
        lines.append(f"related: {', '.join(details['related_txn_ids'])}")
    return "\n".join(lines)


def _find(identifier: str) -> tuple[list[CanonicalTransaction], str | None]:
    """Resolve an ID or reference to transactions, or return a message for the model."""
    batch, key = _ACTIVE, identifier.strip()
    if not key:
        return [], "Please provide an order_id or txn_id."
    if key in batch.by_id:
        return [batch.by_id[key]], None
    if key in batch.by_reference:
        return batch.by_reference[key], None

    needle = key.lower()
    references = {
        reference
        for reference, txns in batch.by_reference.items()
        if needle in reference.lower() or any(needle in t.txn_id.lower() for t in txns)
    }
    if len(references) == 1:
        return batch.by_reference[references.pop()], None
    if references:
        listed = ", ".join(sorted(references)[:10])
        return [], (
            f"Multiple transactions match '{identifier}'. Candidates: {listed}. "
            "Please specify the full txn_id."
        )
    return [], (
        f"Transaction '{identifier}' not found. Try the order_id (e.g. order_abc123), "
        "a txn_id (led_/stl_/bnk_ prefixed), or the raw reference."
    )


@tool
def get_transaction(txn_id: str) -> str:
    """Look up raw transaction rows by txn_id (led_/stl_/bnk_ prefixed), order_id, or reference."""
    transactions, problem = _find(txn_id)
    if problem:
        return problem
    return "\n\n".join(_format_transaction(t) for t in transactions[:_MAX_LISTED])


@tool
def get_match_result(txn_id: str) -> str:
    """Explain how an order or transaction was reconciled: status, linked rows, root cause."""
    if _ACTIVE.result is None:
        return "No reconciliation results are loaded."
    transactions, problem = _find(txn_id)
    if problem:
        return problem
    records = {
        record.match_id: record
        for txn in transactions
        for record in _ACTIVE.records.get(txn.txn_id, [])
    }
    return "\n\n".join(_format_record(r) for r in list(records.values())[:_MAX_LISTED])


@tool
def get_reconciliation_summary() -> str:
    """Totals for the current batch: match rate, open items by root cause, money at stake."""
    result = _ACTIVE.result
    if result is None:
        return "No reconciliation results are loaded."
    stats = result.stats
    lines = [
        f"orders: {stats['total_events']}",
        f"auto-matched: {stats['auto_matched_count']} ({stats['match_rate']:.1%})",
        f"needs review: {stats['review_count']}",
        f"exceptions: {stats['exception_count']}",
        f"value tied up in exceptions: {rupees(stats['exposure_paise'])}",
        "open records by root cause:",
    ]
    causes = Counter(
        (r.details.get("root_cause", "unknown"), r.status) for r in result.queue
    )
    lines += [f"- {c} ({status}): {n}" for (c, status), n in causes.most_common()]
    return "\n".join(lines)


@tool
def list_open_items(root_cause: str = "", status: str = "") -> str:
    """List unresolved records, optionally filtered by root_cause (e.g. chargeback, net_mismatch)
    and status (exception or needs_review). Largest amounts first."""
    if _ACTIVE.result is None:
        return "No reconciliation results are loaded."
    wanted_cause = root_cause.strip().lower().replace(" ", "_")
    wanted_status = status.strip().lower().replace(" ", "_")
    items = [
        record
        for record in _ACTIVE.result.queue
        if wanted_cause in record.details.get("root_cause", "")
        and wanted_status in record.status
    ]
    if not items:
        return "No open items match that filter."
    items.sort(key=lambda r: -r.details.get("exposure_paise", 0))
    lines = [f"{len(items)} open item(s):"]
    lines += [
        f"- {r.txn_ids[0]} [{r.status}, {r.details.get('root_cause')}]: "
        f"{_clip(r.details.get('reason'))}"
        for r in items[:_MAX_LISTED]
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
