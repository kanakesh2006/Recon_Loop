"""CLI runner: generate -> match -> explain -> evaluate -> report -> audit upload.

Works fully offline: without Groq the explanations are rule-based, and without
Supabase the upload is skipped with a notice.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from statistics import median

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.agents.explainer import ExceptionExplainer
from backend.agents.tools import set_active_result
from backend.audit.supabase_client import AuditLogger
from backend.eval.harness import evaluate_pipeline
from backend.eval.reporter import generate_markdown_report
from backend.eval.robustness import evaluate_unseen, load_generator, run_batch

_TIMED_RUNS = 9


def _parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the ReconLoop evaluation end-to-end."
    )
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--count", type=int, default=60)
    parser.add_argument("--output-dir", default=str(PROJECT_ROOT / "data" / "samples"))
    parser.add_argument("--report", default=str(PROJECT_ROOT / "eval_report.md"))
    parser.add_argument(
        "--stress-seeds",
        type=int,
        default=200,
        help="unseen stress batches to evaluate (0 to skip)",
    )
    parser.add_argument(
        "--no-llm", action="store_true", help="use rule-based explanations only"
    )
    parser.add_argument(
        "--no-upload", action="store_true", help="do not write to Supabase"
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    args = _parse_args(argv)

    out_dir = Path(args.output_dir)
    load_generator().main(
        ["--count", str(args.count), "--output", str(out_dir), "--seed", str(args.seed)]
    )
    result = run_batch(out_dir)
    # One run says more about what else the machine is doing than about the pipeline.
    times = [run_batch(out_dir).stats["processing_time_ms"] for _ in range(_TIMED_RUNS)]
    result.stats["processing_time_ms"] = median(times)

    set_active_result(result)
    explainer = ExceptionExplainer()
    explained = explainer.explain_queue(
        result.queue,
        limit=0 if args.no_llm else None,
        on_progress=lambda n, total: print(f"explaining open item {n}/{total}..."),
    )
    print(f"explanations: {explained} by LLM, {len(result.queue) - explained} by rules")

    metrics = evaluate_pipeline(result, str(out_dir / "ground_truth.csv"))
    robustness = evaluate_unseen(args.stress_seeds) if args.stress_seeds else None
    report_path = Path(args.report)
    report_path.write_text(
        generate_markdown_report(metrics, seed=args.seed, robustness=robustness),
        encoding="utf-8",
    )

    print("=== ReconLoop eval summary ===")
    print(f"match rate:        {metrics.match_rate:.2%}")
    print(f"correctly routed:  {metrics.correctly_routed}/{metrics.total_events}")
    print(f"exceptions:        {metrics.exception_count}")
    print(f"throughput:        {metrics.records_per_second:,.0f} events/sec")
    if robustness:
        print(
            f"unseen batches:    {robustness.correctly_routed:,}/{robustness.events:,} "
            f"routed as expected, {robustness.missed_breaks} missed breaks"
        )
    print(f"report written to: {report_path}")

    if args.no_upload:
        return 0
    audit_logger = AuditLogger()
    if not audit_logger.is_connected:
        print("⚠ Supabase not configured — audit log skipped")
        return 0
    run_id = audit_logger.create_run(result.stats, seed=args.seed)
    written = audit_logger.write_batch(result.records, run_id) if run_id else 0
    if written == len(result.records):
        print(f"audit log: {written} records uploaded (run_id={run_id})")
    else:
        print(
            f"⚠ audit log incomplete: {written} of {len(result.records)} records "
            "uploaded — check SUPABASE_URL and SUPABASE_KEY"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
