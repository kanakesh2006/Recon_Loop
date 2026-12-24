"""Multi-seed stress evaluation.

One seed can flatter a matcher. This reruns the pipeline over many freshly generated
batches that include breaks where the identifiers agree but the money does not, and
pools the results.
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from backend.eval.harness import evaluate_pipeline
from backend.matching.pipeline import MatchingResult, run_matching_pipeline

PROJECT_ROOT = Path(__file__).resolve().parents[2]


@dataclass
class RobustnessResult:
    batches: int = 0
    events: int = 0
    correctly_routed: int = 0
    auto_matched: int = 0
    correctly_linked: int = 0
    true_breaks: int = 0
    flagged: int = 0
    caught: int = 0
    # label -> [events, correctly routed]
    per_category: dict[str, list[int]] = field(default_factory=dict)

    @property
    def missed_breaks(self) -> int:
        return self.true_breaks - self.caught

    @property
    def false_alarms(self) -> int:
        return self.flagged - self.caught


@lru_cache(maxsize=1)
def load_generator():
    """Import data/generate_synthetic.py, which lives outside the backend package."""
    path = PROJECT_ROOT / "data" / "generate_synthetic.py"
    spec = importlib.util.spec_from_file_location("generate_synthetic", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_batch(directory: Path) -> MatchingResult:
    return run_matching_pipeline(
        str(directory / "internal_ledger.csv"),
        str(directory / "gateway_settlement.csv"),
        str(directory / "bank_statement.csv"),
    )


def evaluate_seeds(seeds: range, count: int = 60) -> RobustnessResult:
    pooled = RobustnessResult()
    for seed in seeds:
        with tempfile.TemporaryDirectory() as directory:
            with contextlib.redirect_stdout(io.StringIO()):
                load_generator().main(
                    ["--stress", "--count", str(count)]
                    + ["--seed", str(seed), "--output", directory]
                )
            metrics = evaluate_pipeline(
                run_batch(Path(directory)), str(Path(directory) / "ground_truth.csv")
            )
        true_breaks = sum(
            category.total
            for category in metrics.per_category.values()
            if category.expected_status == "exception"
        )
        pooled.batches += 1
        pooled.events += metrics.total_events
        pooled.correctly_routed += metrics.correctly_routed
        pooled.auto_matched += metrics.auto_matched_count
        pooled.correctly_linked += round(
            (metrics.link_accuracy or 0) * metrics.auto_matched_count
        )
        pooled.true_breaks += true_breaks
        pooled.flagged += metrics.exception_count
        pooled.caught += round((metrics.exception_recall or 0) * true_breaks)
        for label, category in metrics.per_category.items():
            totals = pooled.per_category.setdefault(label, [0, 0])
            totals[0] += category.total
            totals[1] += category.correctly_routed
    return pooled
