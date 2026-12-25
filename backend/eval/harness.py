"""Evaluation harness — measures the pipeline against the labeled ground truth.

Event-level semantics: every ground-truth event (order_id) is mapped to the
best pipeline status across all MatchRecords covering it (auto_matched >
needs_review > exception). Events with no covering record count as exception.

Routing accuracy alone would credit an order auto-matched to somebody else's
settlement, so link accuracy separately checks that the linked rows are the true ones:
all of them, and no others.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import pandas as pd

from backend.matching.events import best_status_by_order, order_id_from_txn_id
from backend.matching.match_record import MatchRecord
from backend.matching.pipeline import MatchingResult


@dataclass
class CategoryResult:
    label: str
    total: int
    auto_matched: int
    needs_review: int
    exception: int
    expected_status: str
    correctly_routed: int
    accuracy: float


@dataclass
class EvalMetrics:
    total_events: int
    auto_matched_count: int
    review_count: int
    exception_count: int
    match_rate: float
    review_rate: float
    exception_rate: float
    processing_time_ms: float
    records_per_second: float
    per_category: dict[str, CategoryResult]
    correctly_routed: int
    correctly_routed_rate: float
    honest_exceptions: list[dict] = field(default_factory=list)
    open_reviews: list[dict] = field(default_factory=list)
    correctly_linked: int = 0
    true_breaks: int = 0
    caught_breaks: int = 0

    @property
    def exception_precision(self) -> float | None:
        return _ratio(self.caught_breaks, self.exception_count)

    @property
    def exception_recall(self) -> float | None:
        return _ratio(self.caught_breaks, self.true_breaks)

    @property
    def link_accuracy(self) -> float | None:
        return _ratio(self.correctly_linked, self.auto_matched_count)


_SOURCE_PREFIX = re.compile(r"^(stl|bnk_cr|bnk_dr)_")


def _correctly_linked_orders(
    records: list[MatchRecord], true_rows: dict[str, set[str]]
) -> set[str]:
    """Orders whose record joins exactly the true settlement and bank rows."""
    correct: set[str] = set()
    for record in records:
        orders, rows = set(), set()
        for txn_id in record.txn_ids:
            order_id = order_id_from_txn_id(txn_id)
            if order_id is None:
                rows.add(_SOURCE_PREFIX.sub("", txn_id))
            else:
                orders.add(order_id)
        if rows == set().union(*(true_rows.get(order, set()) for order in orders)):
            correct |= orders
    return correct


def _open_items(records: list[MatchRecord]) -> list[dict]:
    return [
        {
            "txn_ids": list(record.txn_ids),
            "rule_or_model": record.rule_or_model,
            "details": dict(record.details),
            "explanation": record.explanation,
        }
        for record in records
    ]


def _ratio(part: int, whole: int) -> float | None:
    """None when there is nothing to measure, which is not the same as zero.

    Never rounded here: rounding could turn a few errors into a perfect score.
    """
    return part / whole if whole else None


# The one bucket each ground-truth label must land in. No partial credit: a genuine break
# that only reaches review counts as an error.
_EXPECTED_BUCKET = {
    "matched": "auto_matched",
    "pending": "needs_review",
    "review": "needs_review",
    "exception": "exception",
}


def _is_correctly_routed(expected_status: str, pipeline_status: str) -> bool:
    return _EXPECTED_BUCKET.get(expected_status) == pipeline_status


def evaluate_pipeline(
    matching_result: MatchingResult,
    ground_truth_path: str,
) -> EvalMetrics:
    ground_truth = pd.read_csv(ground_truth_path, dtype=str, keep_default_na=False)
    if ground_truth.empty:
        raise ValueError(f"no ground-truth events in {ground_truth_path}")
    best_status = best_status_by_order(matching_result.records)
    true_rows = {
        row.order_id: {row.settlement_id, row.bank_reference}
        for row in ground_truth.itertuples()
    }
    linked_orders = _correctly_linked_orders(matching_result.auto_matched, true_rows)

    rows = []
    for _, gt_row in ground_truth.iterrows():
        order_id = str(gt_row["order_id"])
        expected_status = str(gt_row["expected_match_status"]).strip().lower()
        label = str(gt_row["edge_case_label"])
        pipeline_status = best_status.get(order_id, "exception")
        rows.append(
            {
                "order_id": order_id,
                "expected_status": expected_status,
                "label": label,
                "pipeline_status": pipeline_status,
                "correct": _is_correctly_routed(expected_status, pipeline_status),
                "is_break": expected_status == "exception",
                "linked": order_id in linked_orders,
            }
        )
    events = pd.DataFrame(rows)

    total_events = len(events)
    status_counts = events["pipeline_status"].value_counts()
    auto_matched = int(status_counts.get("auto_matched", 0))
    review = int(status_counts.get("needs_review", 0))
    exception = int(status_counts.get("exception", 0))
    correctly_routed = int(events["correct"].sum())

    per_category: dict[str, CategoryResult] = {}
    for label, group in events.groupby("label"):
        label_status_counts = group["pipeline_status"].value_counts()
        label_correct = int(group["correct"].sum())
        label_total = len(group)
        per_category[str(label)] = CategoryResult(
            label=str(label),
            total=label_total,
            auto_matched=int(label_status_counts.get("auto_matched", 0)),
            needs_review=int(label_status_counts.get("needs_review", 0)),
            exception=int(label_status_counts.get("exception", 0)),
            expected_status=str(group["expected_status"].iloc[0]),
            correctly_routed=label_correct,
            accuracy=label_correct / label_total,
        )

    processing_time_ms = float(
        matching_result.stats.get("processing_time_ms", 0.0) or 0.0
    )
    records_per_second = (
        total_events / (processing_time_ms / 1000) if processing_time_ms > 0 else 0.0
    )

    flagged = events["pipeline_status"] == "exception"
    auto = events["pipeline_status"] == "auto_matched"

    return EvalMetrics(
        total_events=total_events,
        auto_matched_count=auto_matched,
        review_count=review,
        exception_count=exception,
        match_rate=auto_matched / total_events,
        review_rate=review / total_events,
        exception_rate=exception / total_events,
        processing_time_ms=processing_time_ms,
        records_per_second=round(records_per_second, 2),
        per_category=per_category,
        correctly_routed=correctly_routed,
        correctly_routed_rate=correctly_routed / total_events,
        honest_exceptions=_open_items(matching_result.exceptions),
        open_reviews=_open_items(matching_result.needs_review),
        correctly_linked=int((auto & events["linked"]).sum()),
        true_breaks=int(events["is_break"].sum()),
        caught_breaks=int((flagged & events["is_break"]).sum()),
    )
