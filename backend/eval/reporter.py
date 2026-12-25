"""Markdown report generator — the buildathon proof-of-work artifact.

Section order and content follow the build doc's "What to report" (Section 6)
and the evaluation bar, including the mandatory honest exception list.
"""

from __future__ import annotations

from datetime import datetime
from math import floor

from backend.eval.harness import EvalMetrics
from backend.eval.robustness import RobustnessResult


def _pct(value: float | None) -> str:
    if value is None:
        return "n/a"
    text = f"{value * 100:.1f}%"
    # Rounding must never turn a few errors into a perfect score.
    return (
        f"{floor(value * 10_000) / 100:.2f}%"
        if text == "100.0%" and value < 1
        else text
    )


def _share(part: int, whole: int) -> str:
    return f"{_pct(part / whole if whole else None)} ({part:,}/{whole:,})"


def _open_item_lines(items: list[dict]) -> list[str]:
    lines = []
    for index, item in enumerate(items, start=1):
        details = item.get("details", {})
        lines.append(
            f"{index}. `{', '.join(item.get('txn_ids', []))}` — "
            f"rule `{item.get('rule_or_model', 'unknown')}` — "
            f"reason: {details.get('reason', 'no reason recorded')}"
        )
        explanation = (item.get("explanation") or "").strip()
        # The rule-based text only repeats the reason above.
        if explanation and details.get("explanation_source") == "llm":
            lines.append(f"   AI explanation: {explanation}")
    return lines


def _robustness_section(result: RobustnessResult) -> list[str]:
    lines = [
        "## 8. Unseen Batches",
        "",
        f"{result.batches} further batches ({result.events:,} events) from seeds never "
        "used while the matching rules were written. Each adds harder cases: short "
        "settlements, changed order amounts, overcharged fees, bank credits that are "
        "short, missing or rounded, and same-price orders whose bank references are both "
        "mistyped. Ground truth comes from the generator, as above.",
        "",
        "| Metric | Result |",
        "|---|---|",
        f"| Routed to the expected bucket | {_share(result.correctly_routed, result.events)} |",
        f"| Auto-matches linked to the true rows | {_share(result.correctly_linked, result.auto_matched)} |",
        f"| Genuine breaks caught | {_share(result.caught, result.true_breaks)} |",
        f"| False alarms among exceptions | {result.false_alarms:,} of {result.flagged:,} |",
        "",
        "| Category | Events | Routed as expected |",
        "|---|---|---|",
    ]
    lines += [
        f"| {label} | {total} | {_pct(correct / total)} |"
        for label, (total, correct) in sorted(result.per_category.items())
    ]
    return [*lines, ""]


def generate_markdown_report(
    metrics: EvalMetrics,
    seed: int = 42,
    robustness: RobustnessResult | None = None,
) -> str:
    generated_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines: list[str] = []

    lines.append("# ReconLoop — Evaluation Report")
    lines.append("")
    lines.append(
        f"**Generated:** {generated_at} &nbsp;|&nbsp; **Seed:** {seed} "
        f"&nbsp;|&nbsp; **Batch:** {metrics.total_events} labeled events"
    )
    lines.append("")
    lines.append("## 1. Executive Summary")
    lines.append("")
    lines.append(
        "This report scores ReconLoop on a labeled synthetic batch: it reads three "
        "differently formatted sources, matches them in tiers, and lists everything it "
        "could not settle."
    )
    lines.append("")
    lines.append(f"**Overall auto-match rate: {_pct(metrics.match_rate)}**")
    lines.append("")
    lines.append("## 2. Throughput")
    lines.append("")
    lines.append("| Metric | Value |")
    lines.append("|---|---|")
    lines.append(f"| Batch size | {metrics.total_events} events |")
    lines.append(
        f"| Processing time | {metrics.processing_time_ms:.1f} ms (median run) |"
    )
    lines.append(f"| Throughput | {metrics.records_per_second:,.0f} events/sec |")
    lines.append("")
    lines.append(
        "Measured on one machine. Speed changes with the hardware and with what else it "
        "is running; the accuracy figures below do not."
    )
    lines.append("")
    lines.append("## 3. Match Rate Breakdown")
    lines.append("")
    lines.append("| Bucket | Events | % of batch |")
    lines.append("|---|---|---|")
    lines.append(
        f"| Auto-matched | {metrics.auto_matched_count} | {_pct(metrics.match_rate)} |"
    )
    lines.append(
        f"| Needs review | {metrics.review_count} | {_pct(metrics.review_rate)} |"
    )
    lines.append(
        f"| Exception | {metrics.exception_count} | {_pct(metrics.exception_rate)} |"
    )
    lines.append("")
    lines.append("## 4. Edge-Case Performance")
    lines.append("")
    lines.append(
        "| Category | Total | Auto | Review | Exception | Expected | Accuracy |"
    )
    lines.append("|---|---|---|---|---|---|---|")
    totals = {"total": 0, "auto": 0, "review": 0, "exception": 0, "correct": 0}
    for label in sorted(metrics.per_category):
        category = metrics.per_category[label]
        totals["total"] += category.total
        totals["auto"] += category.auto_matched
        totals["review"] += category.needs_review
        totals["exception"] += category.exception
        totals["correct"] += category.correctly_routed
        lines.append(
            f"| {label} | {category.total} | {category.auto_matched} | "
            f"{category.needs_review} | {category.exception} | "
            f"{category.expected_status} | {_pct(category.accuracy)} |"
        )
    overall_accuracy = totals["correct"] / totals["total"] if totals["total"] else 0.0
    lines.append(
        f"| **Total** | **{totals['total']}** | **{totals['auto']}** | "
        f"**{totals['review']}** | **{totals['exception']}** | — | "
        f"**{_pct(overall_accuracy)}** |"
    )
    lines.append("")
    lines.append("## 5. Routing Accuracy")
    lines.append("")
    lines.append(
        f"**{_pct(metrics.correctly_routed_rate)}** of events "
        f"({metrics.correctly_routed}/{metrics.total_events}) landed in the "
        "pipeline bucket expected by the ground truth."
    )
    lines.append("")
    lines.append("| Metric | Value | What it answers |")
    lines.append("|---|---|---|")
    lines.append(
        f"| Exception precision | {_pct(metrics.exception_precision)} | "
        "Of the events flagged as exceptions, how many were genuine breaks? |"
    )
    lines.append(
        f"| Exception recall | {_pct(metrics.exception_recall)} | "
        "Of the genuine breaks, how many were flagged? |"
    )
    lines.append(
        f"| Link accuracy | {_pct(metrics.link_accuracy)} | "
        "Of the auto-matches, how many joined exactly the true settlement and bank "
        "rows? |"
    )
    lines.append("")
    lines.append("## 6. Honest Exception List")
    lines.append("")
    lines.append(
        "Every record the system did not settle by itself, with the rule that fired "
        "and the stated reason. Shown, not hidden."
    )
    lines.append("")
    lines.append(f"### Exceptions ({len(metrics.honest_exceptions)})")
    lines.append("")
    lines += _open_item_lines(metrics.honest_exceptions) or [
        "No unresolved exceptions."
    ]
    lines.append("")
    lines.append(f"### Waiting for review ({len(metrics.open_reviews)})")
    lines.append("")
    lines.append(
        "This can exceed the review count in section 3, which counts orders: an extra "
        "copy of a matched order is listed here as its own item."
    )
    lines.append("")
    lines += _open_item_lines(metrics.open_reviews) or ["Nothing waiting for review."]
    lines.append("")
    lines.append("## 7. Methodology")
    lines.append("")
    lines.append(
        "The generator records the right answer for every order as it creates the "
        "batch, and the pipeline never reads those answers. An event counts as correct "
        "only in its one expected bucket: a genuine break that merely reaches review is "
        "an error. This batch was also used during development, so section 8, on unseen "
        "batches, is the better guide to accuracy. The data is synthetic: these results "
        "show the engine handles the listed failure modes, not how often each occurs in "
        "production."
    )
    lines.append("")
    if robustness is not None:
        lines.extend(_robustness_section(robustness))
    return "\n".join(lines)
