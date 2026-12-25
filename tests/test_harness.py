from pathlib import Path

from backend.eval.harness import _ratio, evaluate_pipeline
from backend.matching.match_record import build_match_record
from backend.matching.pipeline import MatchingResult

GROUND_TRUTH = """order_id,settlement_id,bank_reference,expected_match_status,edge_case_label,notes
order_1,setl_1,NEFT/U1/RZPPAYOUT,matched,clean_match,regular sale
order_2,,,pending,pending,no settlement yet
order_3,setl_3,REV/U3/CHARGEBACK,exception,chargeback,reversal entry
order_4,setl_4,NEFT/U4/RZPPAYOUT,matched,duplicate_id,entered twice
order_5,setl_5,NEFT/U5/RZPPAYOUT,matched,clean_match,regular sale
order_6,setl_6,REV/U6/CHARGEBACK,exception,chargeback,reversal entry
"""


def _record(txn_ids, status, rule="test_rule", details=None):
    record = build_match_record(
        txn_ids=txn_ids,
        match_stage="exact" if status == "auto_matched" else "unmatched",
        confidence_score=1.0 if status == "auto_matched" else 0.0,
        rule_or_model=rule,
        status=status,
        details=details or {},
    )
    record.status = status
    return record


def _matching_result():
    return MatchingResult(
        auto_matched=[
            _record(["led_order_1", "stl_setl_1", "bnk_cr_U1"], "auto_matched"),
            _record(["led_order_4", "stl_setl_4"], "auto_matched"),
        ],
        needs_review=[
            _record(["led_order_2"], "needs_review", rule="pending_order"),
            _record(["led_order_4#2"], "needs_review", rule="possible_duplicate"),
            _record(
                ["led_order_6", "stl_setl_6"],
                "needs_review",
                rule="exact_settlement_bank_utr",
            ),
        ],
        exceptions=[
            _record(
                ["led_order_3"],
                "exception",
                rule="no_match_found",
                details={"reason": "no settlement or bank counterpart resolved"},
            )
        ],
        stats={"total_events": 6, "processing_time_ms": 1000.0},
    )


def test_evaluate_pipeline_metrics(tmp_path: Path):
    gt_path = tmp_path / "ground_truth.csv"
    gt_path.write_text(GROUND_TRUTH, encoding="utf-8")

    metrics = evaluate_pipeline(_matching_result(), str(gt_path))

    assert metrics.total_events == 6
    assert metrics.auto_matched_count == 2
    assert metrics.review_count == 2
    assert metrics.exception_count == 2
    assert metrics.match_rate == 2 / 6
    assert metrics.review_rate == 2 / 6
    assert metrics.exception_rate == 2 / 6
    assert metrics.processing_time_ms == 1000.0
    assert metrics.records_per_second == 6.0


def test_a_break_that_only_reaches_review_is_an_error(tmp_path: Path):
    gt_path = tmp_path / "ground_truth.csv"
    gt_path.write_text(GROUND_TRUTH, encoding="utf-8")

    metrics = evaluate_pipeline(_matching_result(), str(gt_path))

    # order_5 is missing from the results, and order_6 is a chargeback sent to review
    assert metrics.correctly_routed == 4
    assert metrics.correctly_routed_rate == 4 / 6


def test_per_category_accuracy(tmp_path: Path):
    gt_path = tmp_path / "ground_truth.csv"
    gt_path.write_text(GROUND_TRUTH, encoding="utf-8")

    metrics = evaluate_pipeline(_matching_result(), str(gt_path))

    assert set(metrics.per_category) == {
        "clean_match",
        "pending",
        "chargeback",
        "duplicate_id",
    }
    clean = metrics.per_category["clean_match"]
    assert clean.total == 2
    assert clean.auto_matched == 1
    assert clean.exception == 1
    assert clean.accuracy == 0.5
    assert metrics.per_category["pending"].accuracy == 1.0
    assert metrics.per_category["pending"].expected_status == "pending"
    assert metrics.per_category["duplicate_id"].accuracy == 1.0
    chargeback = metrics.per_category["chargeback"]
    assert chargeback.total == 2
    assert chargeback.correctly_routed == 1
    assert chargeback.accuracy == 0.5


def test_missing_order_counts_as_exception(tmp_path: Path):
    gt_path = tmp_path / "ground_truth.csv"
    gt_path.write_text(GROUND_TRUTH, encoding="utf-8")

    metrics = evaluate_pipeline(_matching_result(), str(gt_path))

    clean = metrics.per_category["clean_match"]
    assert clean.exception == 1
    assert clean.correctly_routed == 1


def test_honest_exceptions_shape(tmp_path: Path):
    gt_path = tmp_path / "ground_truth.csv"
    gt_path.write_text(GROUND_TRUTH, encoding="utf-8")

    metrics = evaluate_pipeline(_matching_result(), str(gt_path))

    assert len(metrics.honest_exceptions) == 1
    entry = metrics.honest_exceptions[0]
    assert entry["txn_ids"] == ["led_order_3"]
    assert entry["rule_or_model"] == "no_match_found"
    assert entry["details"]["reason"] == "no settlement or bank counterpart resolved"
    assert [item["txn_ids"][0] for item in metrics.open_reviews] == [
        "led_order_2",
        "led_order_4#2",
        "led_order_6",
    ]


def test_duplicate_best_status_is_auto(tmp_path: Path):
    gt_path = tmp_path / "ground_truth.csv"
    gt_path.write_text(GROUND_TRUTH, encoding="utf-8")

    metrics = evaluate_pipeline(_matching_result(), str(gt_path))

    duplicate = metrics.per_category["duplicate_id"]
    assert duplicate.auto_matched == 1
    assert duplicate.needs_review == 0


def test_precision_recall_and_link_accuracy(tmp_path: Path):
    gt_path = tmp_path / "ground_truth.csv"
    gt_path.write_text(GROUND_TRUTH, encoding="utf-8")
    result = _matching_result()
    # order_1 carries the right bank row; order_4 never got one.
    result.auto_matched[0].txn_ids[2] = "bnk_cr_NEFT/U1/RZPPAYOUT"

    metrics = evaluate_pipeline(result, str(gt_path))

    # Flagged: order_3 (a real break) and order_5 (missing from the results).
    assert metrics.exception_precision == 0.5
    assert metrics.exception_recall == 0.5
    assert metrics.link_accuracy == 0.5


def test_auto_match_to_the_wrong_settlement_is_not_a_correct_link(tmp_path: Path):
    gt_path = tmp_path / "ground_truth.csv"
    gt_path.write_text(GROUND_TRUTH, encoding="utf-8")
    result = _matching_result()
    result.auto_matched[0].txn_ids[1:] = ["stl_setl_5", "bnk_cr_NEFT/U5/RZPPAYOUT"]

    assert evaluate_pipeline(result, str(gt_path)).link_accuracy == 0.0


def test_the_right_rows_plus_a_wrong_one_is_not_a_correct_link(tmp_path: Path):
    gt_path = tmp_path / "ground_truth.csv"
    gt_path.write_text(GROUND_TRUTH, encoding="utf-8")
    result = _matching_result()
    right = ["led_order_1", "stl_setl_1", "bnk_cr_NEFT/U1/RZPPAYOUT"]
    result.auto_matched = [_record(right, "auto_matched")]
    assert evaluate_pipeline(result, str(gt_path)).link_accuracy == 1.0

    result.auto_matched = [
        _record([*right, "bnk_cr_NEFT/U5/RZPPAYOUT"], "auto_matched")
    ]
    assert evaluate_pipeline(result, str(gt_path)).link_accuracy == 0.0


def test_one_error_in_a_large_batch_is_not_rounded_away():
    assert _ratio(29_999, 30_000) < 1
