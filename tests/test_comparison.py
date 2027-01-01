import json
from pathlib import Path

import pytest

from evalforge import (
    CaseEvaluationResult,
    DimensionEvaluations,
    EvaluationRunReport,
    EvaluatorErrorRecord,
    RunSummary,
    compare_reports,
    evaluate_trace,
    format_comparison_json,
    format_comparison_markdown,
    format_report_json,
    load_benchmark,
    load_trace,
)

ROOT = Path(__file__).resolve().parents[1]


def _report(*cases: CaseEvaluationResult) -> EvaluationRunReport:
    return EvaluationRunReport(
        framework_version="0.1.0",
        summary=RunSummary(
            total_cases=len(cases),
            evaluated_cases=sum(c.status == "evaluated" for c in cases),
            validation_error_cases=sum(c.status == "validation_error" for c in cases),
            execution_error_cases=sum(c.status == "execution_error" for c in cases),
        ),
        cases=list(cases),
    )


@pytest.fixture
def weather() -> CaseEvaluationResult:
    return evaluate_trace(
        load_trace(ROOT / "tests/fixtures/weather_trace.json"),
        load_benchmark(ROOT / "benchmarks/task_completion/weather-chennai-convert-001.json"),
    ).cases[0]


@pytest.mark.parametrize(
    ("dimension", "code", "field"),
    [
        ("tool_selection", "unexpected_interaction", "call_id"),
        ("tool_arguments", "argument_value_mismatch", "argument_path"),
        ("failure_recovery", "attempt_budget_exceeded", "operation_id"),
        ("state_consistency", "response_state_mismatch", "state_path"),
        ("instruction_adherence", "missing_required_phrase", "phrase"),
        ("task_completion", "missing_required_field", "path"),
    ],
)
def test_match_by_target_and_count_duplicates(
    weather: CaseEvaluationResult, dimension: str, code: str, field: str
) -> None:
    def with_findings(*targets: str) -> EvaluationRunReport:
        data = weather.model_dump()
        for result in data["evaluators"].values():
            result["findings"] = []
        data["evaluators"][dimension]["findings"] = [
            {"code": code, "severity": "error", "explanation": f"Item {i}", field: target}
            for i, target in enumerate(targets)
        ]
        return _report(CaseEvaluationResult.model_validate(data))

    old = with_findings("shared", "gone", "shared")
    new = with_findings("added", "shared")
    delta = compare_reports(old, new)
    case = delta.cases[0]
    assert [(f.dimension, f.code, f.target) for f in case.unchanged_findings] == [
        (dimension, code, {field: "shared"})
    ]
    assert [f.target[field] for f in case.new_findings] == ["added"]
    assert [f.target[field] for f in case.resolved_findings] == ["gone", "shared"]
    assert compare_reports(old, with_findings("shared", "added")) == delta
    markdown = format_comparison_markdown(delta)
    assert f"`{dimension}` / `{code}`" in markdown
    assert f"{field}='shared'" in markdown


@pytest.mark.parametrize(
    ("field", "new_value"),
    [("argument_path", "/units"), ("interaction_id", "forecast"), ("attempt", 2)],
)
def test_changing_one_part_of_a_finding_target(
    weather: CaseEvaluationResult, field: str, new_value: str | int
) -> None:
    def report(target: dict[str, str | int]) -> EvaluationRunReport:
        data = weather.model_dump()
        for result in data["evaluators"].values():
            result["findings"] = []
        data["evaluators"]["tool_arguments"]["findings"] = [
            {
                "code": "argument_value_mismatch",
                "severity": "error",
                "explanation": "Unexpected value",
                **target,
            }
        ]
        return _report(CaseEvaluationResult.model_validate(data))

    old: dict[str, str | int] = {
        "argument_path": "/city",
        "interaction_id": "weather",
        "attempt": 1,
    }
    new = {**old, field: new_value}
    case = compare_reports(report(old), report(new)).cases[0]
    assert not case.unchanged_findings
    assert [f.target for f in case.resolved_findings] == [old]
    assert [f.target for f in case.new_findings] == [new]


def test_same_code_in_different_dimensions_does_not_match(weather: CaseEvaluationResult) -> None:
    def report(dimension: str) -> EvaluationRunReport:
        data = weather.model_dump()
        data["evaluators"]["instruction_adherence"]["findings"] = []
        data["evaluators"][dimension]["findings"] = [
            {
                "code": "missing_required_phrase",
                "severity": "error",
                "phrase": "x",
                "explanation": "Missing x",
            }
        ]
        return _report(CaseEvaluationResult.model_validate(data))

    delta = compare_reports(report("instruction_adherence"), report("task_completion"))
    case = delta.cases[0]
    assert not case.unchanged_findings
    assert [f.dimension for f in case.new_findings] == ["task_completion"]
    assert [f.dimension for f in case.resolved_findings] == ["instruction_adherence"]


def test_files_status_validation_errors_and_unmatched_cases(tmp_path: Path) -> None:
    old = CaseEvaluationResult(case_id="a", status="evaluated")
    failed = CaseEvaluationResult(
        case_id="a", status="validation_error", validation_errors=["bad\n# header", "bad"]
    )
    gone = CaseEvaluationResult(case_id="b", status="execution_error")
    added = CaseEvaluationResult(case_id="c", status="evaluated")
    baseline = tmp_path / "before.json"
    current = tmp_path / "after.json"
    baseline.write_text(format_report_json(_report(gone, old)), encoding="utf-8")
    current.write_text(format_report_json(_report(added, failed)), encoding="utf-8")

    delta = compare_reports(baseline, str(current))
    assert [(c.case_id, c.change) for c in delta.cases] == [
        ("a", "matched"),
        ("b", "removed"),
        ("c", "added"),
    ]
    a = delta.cases[0]
    assert (a.baseline_status, a.current_status) == ("evaluated", "validation_error")
    assert a.added_validation_errors == ["bad", "bad\n# header"]
    reverse = compare_reports(current, baseline)
    assert reverse.cases[0].resolved_validation_errors == a.added_validation_errors
    reordered = compare_reports(_report(old, gone), _report(failed, added))
    assert format_comparison_json(delta) == format_comparison_json(reordered)
    assert json.loads(format_comparison_json(delta))["cases"][1]["current_status"] is None
    md = format_comparison_markdown(delta)
    assert md == format_comparison_markdown(reordered)
    assert "evaluated" in md and "validation_error" in md
    assert "\n# header" not in md and "header" in md


def test_reject_ambiguous_and_invalid_reports(tmp_path: Path) -> None:
    case = CaseEvaluationResult(case_id="a", status="evaluated")
    with pytest.raises(ValueError, match="duplicate case_id"):
        compare_reports(_report(case, case), _report())
    path = tmp_path / "current.json"
    with pytest.raises(OSError, match="current.json"):
        compare_reports(_report(), path)
    for data in (b"{", b"\xff", b"[]", b"{}", b'{"schema_version":"1.0","cases":[]}'):
        path.write_bytes(data)
        with pytest.raises(ValueError, match="current.json"):
            compare_reports(_report(), path)
    payload = _report().model_dump()
    payload["schema_version"] = "2.0"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="schema_version"):
        compare_reports(path, _report())


def test_partial_results_and_repeated_validation_errors(weather: CaseEvaluationResult) -> None:
    # Only the attempted dimensions have results when an evaluator failed.
    old = CaseEvaluationResult(
        case_id="x",
        status="validation_error",
        validation_errors=["old", "repeated", "repeated"],
    )
    partial = CaseEvaluationResult(
        case_id=weather.case_id,
        status="execution_error",
        execution_errors=[
            EvaluatorErrorRecord(
                dimension="task_completion",
                evaluator_name="task_completion",
                error_type="ValueError",
                message="failed",
            )
        ],
        evaluators=DimensionEvaluations(
            instruction_adherence=weather.evaluators.instruction_adherence
        ),
    )
    changed = old.model_copy(update={"validation_errors": ["new", "repeated"]})
    original = _report(weather, old)
    before = format_report_json(original)
    delta = compare_reports(original, _report(changed, partial))
    cases = {c.case_id: c for c in delta.cases}
    assert cases["x"].added_validation_errors == ["new"]
    assert cases["x"].resolved_validation_errors == ["old", "repeated"]
    assert cases[weather.case_id].current_status == "execution_error"
    assert not cases[weather.case_id].new_findings
    assert not cases[weather.case_id].resolved_findings
    assert format_report_json(original) == before


def test_reject_ambiguous_json_and_missing_identifiers(tmp_path: Path) -> None:
    path = tmp_path / "baseline.json"
    valid = format_report_json(_report())
    for key, value in (("schema_version", '"1.0"'), ("evaluated_at", "NaN")):
        path.write_text(f'{{"{key}":{value},' + valid[1:], encoding="utf-8")
        with pytest.raises(ValueError, match="baseline.json"):
            compare_reports(path, _report())
    with pytest.raises(ValueError, match="blank case_id"):
        compare_reports(_report(), _report(CaseEvaluationResult(case_id="  ", status="evaluated")))
