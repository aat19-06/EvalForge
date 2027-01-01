"""Deterministic JSON and Markdown report formatting for EvalForge runs."""

from __future__ import annotations

import html
import json
import re
from typing import Any

from evalforge.comparison import ReportComparison
from evalforge.runner import CaseEvaluationResult, EvaluationRunReport

_DIMENSION_LABELS: tuple[tuple[str, str], ...] = (
    ("tool_selection", "Tool Selection Correctness"),
    ("tool_arguments", "Tool Argument Correctness"),
    ("failure_recovery", "Failure Recovery"),
    ("state_consistency", "State Consistency"),
    ("instruction_adherence", "Instruction Adherence"),
    ("task_completion", "Task Completion"),
)


def format_report_json(report: EvaluationRunReport) -> str:
    """Serialize an EvaluationRunReport deterministically without NaN/Infinity."""
    payload: dict[str, Any] = report.model_dump(mode="json")
    if report.evaluated_at is None:
        payload.pop("evaluated_at", None)
    return json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False)


def _format_score(metric: dict[str, Any]) -> str:
    numerator = metric.get("numerator")
    denominator = metric.get("denominator")
    score = metric.get("score")
    if score is None:
        return f"`{numerator}/{denominator}` (`null`)"
    return f"`{numerator}/{denominator}` (`{score:.4f}`)"


def _extract_metrics(
    dimension: str,
    result_dict: dict[str, Any],
) -> list[tuple[str, dict[str, Any]]]:
    metric_keys: dict[str, tuple[str, ...]] = {
        "tool_selection": (
            "required_interaction_coverage",
            "selection_precision",
            "policy_compliance",
        ),
        "tool_arguments": (
            "required_argument_coverage",
            "argument_value_accuracy",
            "argument_validity",
        ),
        "failure_recovery": (
            "retry_policy_compliance",
            "attempt_budget_compliance",
            "retry_resolution_rate",
        ),
        "state_consistency": (
            "state_check_accuracy",
            "response_state_consistency",
            "state_attribution_compliance",
        ),
        "instruction_adherence": (
            "tool_constraint_adherence",
            "response_constraint_adherence",
            "required_phrase_adherence",
        ),
        "task_completion": (
            "required_field_coverage",
            "required_phrase_coverage",
            "outcome_check_accuracy",
        ),
    }
    return [(key, result_dict[key]) for key in metric_keys[dimension]]


def _single_line(value: str) -> str:
    """Keep a value inside its heading or list item."""
    return re.sub(r"[\r\n]+", " ", value)


def _markdown_text(value: str) -> str:
    """Escape prose without escaping the report's own Markdown."""
    text = html.escape(_single_line(value).strip(), quote=False)
    text = re.sub(r"([\\`*_\[\]~|#])", r"\\\1", text)
    # A validation error or reason can start another list inside its bullet.
    if text.startswith(("-", "+")):
        return "\\" + text
    return re.sub(r"^(\d{1,9})([.)])(?=\s|$)", r"\1\\\2", text)


def _code_span(value: str) -> str:
    """Backslash escapes do not work inside code spans. Use a longer delimiter."""
    text = _single_line(value)
    if not text:
        return "<code></code>"
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    delimiter = "`" * (longest + 1)
    # Markdown trims one padding space from each side of a non-blank span.
    if (
        text.startswith("`")
        or text.endswith("`")
        or (text.startswith(" ") and text.endswith(" ") and text.strip(" "))
    ):
        text = f" {text} "
    return f"{delimiter}{text}{delimiter}"


def _format_finding_line(finding: dict[str, Any]) -> str:
    details: list[str] = []
    for key in (
        "interaction_id",
        "operation_id",
        "call_id",
        "attempt",
        "argument_path",
        "state_path",
        "response_path",
        "path",
        "phrase",
    ):
        value = finding.get(key)
        if value is not None:
            details.append(f"{key}={_markdown_text(repr(value))}")
    meta = f" ({', '.join(details)})" if details else ""
    return (
        f"- **[{finding['severity']}]** {_code_span(finding['code'])}{meta}: "
        f"{_markdown_text(finding['explanation'])}"
    )


def _format_case_markdown(case: CaseEvaluationResult) -> list[str]:
    lines: list[str] = [f"### Case: {_code_span(case.case_id)}", ""]
    lines.append(f"- **Case status:** `{case.status}`")
    if case.scenario_id is not None:
        lines.append(f"- **Scenario ID:** {_code_span(case.scenario_id)}")
    if case.trace_id is not None:
        lines.append(f"- **Trace ID:** {_code_span(case.trace_id)}")
    if case.scenario_path is not None:
        lines.append(f"- **Scenario path:** {_code_span(case.scenario_path)}")
    if case.trace_path is not None:
        lines.append(f"- **Trace path:** {_code_span(case.trace_path)}")
    lines.append("")

    if case.validation_errors:
        lines.append("#### Validation Errors")
        lines.append("")
        for err in case.validation_errors:
            lines.append(f"- {_markdown_text(err)}")
        lines.append("")

    if case.execution_errors:
        lines.append("#### Execution Errors")
        lines.append("")
        for exec_err in case.execution_errors:
            lines.append(
                f"- `{exec_err.dimension}` ({_code_span(exec_err.evaluator_name)}): "
                f"{_code_span(exec_err.error_type)}: {_markdown_text(exec_err.message)}"
            )
        lines.append("")

    if case.warnings:
        lines.append("#### Trace Warnings")
        lines.append("")
        for warning in case.warnings:
            event_note = f" (event {_code_span(warning.event_id)})" if warning.event_id else ""
            lines.append(
                f"- {_code_span(warning.code)}{event_note}: {_markdown_text(warning.message)}"
            )
        lines.append("")

    exec_error_by_dim = {err.dimension: err for err in case.execution_errors}
    evaluators_dict = case.evaluators.model_dump(mode="json")

    for dim_key, dim_label in _DIMENSION_LABELS:
        lines.append(f"#### {dim_label}")
        lines.append("")
        dim_result = evaluators_dict.get(dim_key)
        if dim_result is None:
            if dim_key in exec_error_by_dim:
                exec_err = exec_error_by_dim[dim_key]
                lines.append(
                    f"- **Status:** `execution_error` ({_code_span(exec_err.error_type)}: "
                    f"{_markdown_text(exec_err.message)})"
                )
            else:
                lines.append("- **Status:** `not_run` (skipped due to case validation error)")
            lines.append("")
            continue

        status = dim_result["status"]
        status_note = ""
        if status == "not_evaluated":
            status_note = " — not evaluated"
        elif status == "partially_evaluated":
            status_note = " — partially evaluated"

        lines.append(
            f"- **Evaluator:** {_code_span(dim_result['evaluator_name'])} "
            f"v{_markdown_text(dim_result['evaluator_version'])}"
        )
        lines.append(f"- **Status:** `{status}`{status_note}")
        lines.append("- **Metrics:**")
        for metric_name, metric_val in _extract_metrics(dim_key, dim_result):
            lines.append(f"  - `{metric_name}`: {_format_score(metric_val)}")

        reasons = dim_result.get("not_evaluated_reasons", [])
        if reasons:
            lines.append("- **Not evaluated reasons:**")
            for reason in reasons:
                lines.append(f"  - {_markdown_text(reason)}")

        findings = dim_result.get("findings", [])
        if findings:
            lines.append("- **Findings:**")
            for finding in findings:
                lines.append(f"  {_format_finding_line(finding)}")
        else:
            lines.append("- **Findings:** None")
        lines.append("")

    return lines


def format_report_markdown(report: EvaluationRunReport) -> str:
    """Render an EvaluationRunReport as deterministic Markdown without a composite score."""
    lines: list[str] = [
        "# EvalForge Evaluation Report",
        "",
        f"- **Framework:** `{report.framework_name}` v{_markdown_text(report.framework_version)}",
        f"- **Schema version:** `{report.schema_version}`",
    ]
    if report.evaluated_at is not None:
        lines.append(f"- **Evaluated at:** {_code_span(report.evaluated_at)}")
    lines.extend(
        [
            "",
            "## Run Summary",
            "",
            f"- **Total cases:** {report.summary.total_cases}",
            f"- **Evaluated cases:** {report.summary.evaluated_cases}",
            f"- **Validation error cases:** {report.summary.validation_error_cases}",
            f"- **Execution error cases:** {report.summary.execution_error_cases}",
            "",
            "> Dimensions are reported independently without a composite reliability score.",
            "",
        ]
    )

    for case in report.cases:
        lines.extend(_format_case_markdown(case))

    return "\n".join(lines).rstrip() + "\n"


def format_comparison_json(comparison: ReportComparison) -> str:
    """Serialize a comparison with a stable order for cases and finding targets."""
    return comparison.model_dump_json(indent=2)


def format_comparison_markdown(comparison: ReportComparison) -> str:
    """Render case transitions, per-dimension findings and validation changes."""
    lines = ["# EvalForge Report Comparison", ""]
    for case in comparison.cases:
        lines.append(f"## {_code_span(case.case_id)} ({case.change})")
        lines.append("")
        before = _code_span(case.baseline_status or "absent")
        after = _code_span(case.current_status or "absent")
        lines.append(f"- Status: {before} → {after}")
        for label, findings in (
            ("New", case.new_findings),
            ("Resolved", case.resolved_findings),
            ("Unchanged", case.unchanged_findings),
        ):
            lines.append(f"- {label} findings: {len(findings)}")
            for finding in findings:
                target = " ".join(
                    _code_span(f"{key}={value!r}") for key, value in finding.target.items()
                )
                entry = f"  - {_code_span(finding.dimension)} / {_code_span(finding.code)}"
                lines.append(f"{entry} {target}".rstrip())
        for label, errors in (
            ("Added", case.added_validation_errors),
            ("Resolved", case.resolved_validation_errors),
        ):
            for error in errors:
                lines.append(f"- {label} validation error: {_markdown_text(error)}")
        lines.append("")
    return "\n".join(lines)
