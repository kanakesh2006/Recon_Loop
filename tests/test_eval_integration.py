import csv
import importlib.util
from pathlib import Path
from types import SimpleNamespace

from backend.agents.explainer import ExceptionExplainer
from backend.agents.llm import RateLimiter
from backend.eval import robustness, run_eval
from backend.eval.harness import evaluate_pipeline
from backend.eval.reporter import generate_markdown_report
from backend.eval.robustness import evaluate_seeds, run_batch
from backend.matching.pipeline import run_matching_pipeline

PROJECT_ROOT = Path(__file__).resolve().parents[1]
GENERATOR_PATH = PROJECT_ROOT / "data" / "generate_synthetic.py"

_spec = importlib.util.spec_from_file_location("generate_synthetic", GENERATOR_PATH)
generate_synthetic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(generate_synthetic)


def test_full_eval_pipeline_on_generated_batch(tmp_path):
    out_dir = tmp_path / "samples"
    rc = generate_synthetic.main(
        ["--count", "60", "--output", str(out_dir), "--seed", "42"]
    )
    assert rc == 0

    result = run_matching_pipeline(
        str(out_dir / "internal_ledger.csv"),
        str(out_dir / "gateway_settlement.csv"),
        str(out_dir / "bank_statement.csv"),
    )
    metrics = evaluate_pipeline(result, str(out_dir / "ground_truth.csv"))

    assert metrics.total_events == 86
    assert metrics.match_rate == 81 / 86
    assert metrics.correctly_routed_rate == 1.0
    assert metrics.exception_precision == metrics.exception_recall == 1.0
    assert metrics.link_accuracy == 1.0

    with open(out_dir / "ground_truth.csv", newline="", encoding="utf-8") as handle:
        gt_labels = {row["edge_case_label"] for row in csv.DictReader(handle)}
    assert gt_labels == set(metrics.per_category)

    assert isinstance(metrics.honest_exceptions, list)
    assert metrics.records_per_second > 0
    assert metrics.processing_time_ms > 0

    for category in metrics.per_category.values():
        assert 0.0 <= category.accuracy <= 1.0
        assert category.total == (
            category.auto_matched + category.needs_review + category.exception
        )

    report = generate_markdown_report(metrics, seed=42)
    assert isinstance(report, str)
    assert len(report) > 0
    assert "# ReconLoop" in report
    assert "Honest Exception List" in report


def test_stress_batches_never_hide_a_break():
    result = evaluate_seeds(range(500, 505))

    assert result.missed_breaks == 0
    assert result.correctly_linked == result.auto_matched
    assert result.correctly_routed / result.events >= 0.99
    assert {"short_settlement", "same_price_typos"} <= set(result.per_category)


def test_the_spare_batch_ships_with_right_answers():
    spare = PROJECT_ROOT / "data" / "samples_spare"
    metrics = evaluate_pipeline(run_batch(spare), str(spare / "ground_truth.csv"))
    assert (metrics.total_events, metrics.auto_matched_count) == (106, 88)
    assert metrics.correctly_routed_rate == metrics.link_accuracy == 1.0


def test_parallel_batches_give_the_same_result(monkeypatch):
    monkeypatch.setattr(robustness, "FIRST_UNSEEN_SEED", 500)
    monkeypatch.setattr(robustness, "_SEEDS_PER_TASK", 2)
    assert robustness.evaluate_unseen(3) == evaluate_seeds(range(500, 503))


def test_run_eval_explains_exceptions_with_the_llm(tmp_path, monkeypatch):
    """The CLI used to crash here: it stored the (text, confidence) tuple as text."""
    agent = SimpleNamespace(
        invoke=lambda payload, config=None: {
            "messages": [SimpleNamespace(content="Disputed. [CONFIDENCE: 0.9]")]
        }
    )
    monkeypatch.setattr(ExceptionExplainer, "_build_agent", lambda self: agent)
    monkeypatch.setattr(RateLimiter, "wait", lambda self: None)
    report = tmp_path / "report.md"

    exit_code = run_eval.main(
        ["--output-dir", str(tmp_path), "--report", str(report)]
        + ["--stress-seeds", "1", "--no-upload"]
    )

    assert exit_code == 0
    text = report.read_text(encoding="utf-8")
    assert "AI explanation: Disputed." in text
    assert "### Exceptions (2)" in text and "### Waiting for review (5)" in text
    assert "## 8. Unseen Batches" in text
