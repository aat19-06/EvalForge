"""Command-line interface for EvalForge offline evaluation and validation."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError

from evalforge.comparison import compare_reports
from evalforge.reporting import (
    format_comparison_json,
    format_comparison_markdown,
    format_report_json,
    format_report_markdown,
)
from evalforge.runner import (
    EvaluationRunReport,
    JsonlValidationError,
    evaluate_files,
    evaluate_jsonl,
    evaluate_manifest,
    load_benchmarks_directory,
    validate_inputs,
)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="evalforge",
        description="Deterministic, offline AI agent reliability evaluation.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    validate_parser = subparsers.add_parser(
        "validate",
        help="Validate scenario, trace, JSONL, or manifest files.",
    )
    validate_parser.add_argument("--scenario", type=Path, help="Path to a benchmark scenario JSON.")
    validate_parser.add_argument("--trace", type=Path, help="Path to an execution trace JSON.")
    validate_parser.add_argument(
        "--benchmarks",
        type=Path,
        help="Directory containing benchmark scenario JSON files.",
    )
    validate_parser.add_argument("--traces", type=Path, help="Path to a traces JSONL file.")
    validate_parser.add_argument("--manifest", type=Path, help="Path to a benchmark manifest JSON.")

    run_parser = subparsers.add_parser(
        "run",
        help="Run all six deterministic evaluators and produce a report.",
    )
    run_parser.add_argument("--scenario", type=Path, help="Path to a benchmark scenario JSON.")
    run_parser.add_argument("--trace", type=Path, help="Path to an execution trace JSON.")
    run_parser.add_argument(
        "--benchmarks",
        type=Path,
        help="Directory containing benchmark scenario JSON files.",
    )
    run_parser.add_argument("--traces", type=Path, help="Path to a traces JSONL file.")
    run_parser.add_argument("--manifest", type=Path, help="Path to a benchmark manifest JSON.")
    run_parser.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="Output report format (default: json).",
    )
    run_parser.add_argument(
        "--output",
        type=Path,
        help="Write the formatted report to this file instead of stdout.",
    )
    run_parser.add_argument(
        "--evaluated-at",
        dest="evaluated_at",
        help="Optional ISO 8601 timestamp with timezone to include in the report.",
    )

    compare_parser = subparsers.add_parser(
        "compare",
        help="Compare two saved evaluation reports.",
    )
    compare_parser.add_argument("baseline", type=Path, help="Path to the baseline report JSON.")
    compare_parser.add_argument("current", type=Path, help="Path to the current report JSON.")
    compare_parser.add_argument(
        "--format",
        choices=("json", "markdown"),
        default="json",
        help="Output comparison format (default: json).",
    )
    compare_parser.add_argument(
        "--output",
        type=Path,
        help="Write the formatted comparison to this file instead of stdout.",
    )
    return parser


def _handle_validate(args: argparse.Namespace) -> int:
    if not any(
        value is not None
        for value in (args.scenario, args.trace, args.benchmarks, args.traces, args.manifest)
    ):
        print(
            "Error: provide at least one of --scenario, --trace, --benchmarks, --traces, "
            "or --manifest.",
            file=sys.stderr,
        )
        return 2
    if args.manifest is not None and any(
        value is not None for value in (args.scenario, args.trace, args.benchmarks, args.traces)
    ):
        print("Error: --manifest cannot be combined with other input flags.", file=sys.stderr)
        return 2

    try:
        warnings = validate_inputs(
            scenario_path=args.scenario,
            trace_path=args.trace,
            benchmarks_dir=args.benchmarks,
            traces_jsonl_path=args.traces,
            manifest_path=args.manifest,
        )
    except JsonlValidationError as exc:
        for warning in exc.warnings:
            print(f"Warning: {warning}")
        for error in exc.errors:
            print(f"Validation error: {error}", file=sys.stderr)
        return 2
    except (OSError, ValidationError, ValueError) as exc:
        print(f"Validation error: {exc}", file=sys.stderr)
        return 2

    for warning in warnings:
        print(f"Warning: {warning}")
    print("Validation succeeded.")
    return 0


def _run_report(args: argparse.Namespace) -> EvaluationRunReport:
    if args.manifest is not None:
        if any(
            value is not None for value in (args.scenario, args.trace, args.benchmarks, args.traces)
        ):
            raise ValueError("--manifest cannot be combined with other input flags.")
        return evaluate_manifest(args.manifest, evaluated_at=args.evaluated_at)

    if args.benchmarks is not None or args.traces is not None:
        if args.benchmarks is None or args.traces is None:
            raise ValueError("--benchmarks and --traces must be provided together.")
        if args.scenario is not None or args.trace is not None:
            raise ValueError("--benchmarks/--traces cannot be combined with --scenario/--trace.")
        scenarios = load_benchmarks_directory(args.benchmarks)
        return evaluate_jsonl(scenarios, args.traces, evaluated_at=args.evaluated_at)

    if args.scenario is not None or args.trace is not None:
        if args.scenario is None or args.trace is None:
            raise ValueError("--scenario and --trace must be provided together.")
        return evaluate_files(args.scenario, args.trace, evaluated_at=args.evaluated_at)

    raise ValueError("Provide --manifest, --benchmarks and --traces, or --scenario and --trace.")


def _write_output(rendered: str, output: Path | None) -> None:
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="" if rendered.endswith("\n") else "\n")


def _handle_run(args: argparse.Namespace) -> int:
    try:
        report = _run_report(args)
        rendered = (
            format_report_markdown(report)
            if args.format == "markdown"
            else format_report_json(report)
        )
        _write_output(rendered, args.output)
    except (OSError, ValidationError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    if report.summary.validation_error_cases > 0 or report.summary.execution_error_cases > 0:
        return 1
    return 0


def _handle_compare(args: argparse.Namespace) -> int:
    try:
        comparison = compare_reports(args.baseline, args.current)
        rendered = (
            format_comparison_markdown(comparison)
            if args.format == "markdown"
            else format_comparison_json(comparison)
        )
        _write_output(rendered, args.output)
    except (OSError, ValidationError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for EvalForge."""
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "validate":
        return _handle_validate(args)
    if args.command == "compare":
        return _handle_compare(args)
    return _handle_run(args)


if __name__ == "__main__":
    raise SystemExit(main())
