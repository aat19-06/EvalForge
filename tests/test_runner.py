import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from evalforge import (
    BenchmarkScenario,
    Trace,
    TraceScenarioPair,
    evaluate_cases,
    evaluate_files,
    evaluate_jsonl,
    evaluate_manifest,
    evaluate_trace,
    evaluate_trace_case,
    iter_traces_jsonl,
    load_benchmark,
    load_benchmarks_directory,
    load_trace,
    validate_inputs,
)
from evalforge.runner import JsonlValidationError
from evalforge.schemas import MAX_TRACE_BYTES

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_PATH = ROOT / "benchmarks" / "task_completion" / "weather-chennai-convert-001.json"
TRACE_PATH = ROOT / "tests" / "fixtures" / "weather_trace.json"


def _scenario() -> BenchmarkScenario:
    return load_benchmark(SCENARIO_PATH)


def _trace() -> Trace:
    return load_trace(TRACE_PATH)


def test_evaluate_trace_runs_all_six_dimensions() -> None:
    report = evaluate_trace(_trace(), _scenario(), evaluated_at="2026-12-25T10:00:00Z")

    assert report.framework_name == "evalforge"
    assert report.schema_version == "1.0"
    assert report.evaluated_at == "2026-12-25T10:00:00Z"
    assert report.summary.model_dump() == {
        "total_cases": 1,
        "evaluated_cases": 1,
        "validation_error_cases": 0,
        "execution_error_cases": 0,
    }
    case = report.cases[0]
    assert case.status == "evaluated"
    assert case.evaluators.tool_selection is not None
    assert case.evaluators.tool_arguments is not None
    assert case.evaluators.failure_recovery is not None
    assert case.evaluators.state_consistency is not None
    assert case.evaluators.instruction_adherence is not None
    assert case.evaluators.task_completion is not None


def test_evaluate_trace_case_preserves_findings_from_multiple_dimensions() -> None:
    trace = _trace()
    trace.final_response.data["temperature_f"] = 0.0

    case = evaluate_trace_case(trace, _scenario())

    assert case.status == "evaluated"
    assert case.execution_errors == []
    assert case.evaluators.instruction_adherence is not None
    assert case.evaluators.task_completion is not None
    assert [finding.code for finding in case.evaluators.instruction_adherence.findings] == [
        "unverifiable_freeform_instructions"
    ]
    assert [finding.code for finding in case.evaluators.task_completion.findings] == [
        "numeric_check_failed"
    ]


def test_evaluate_cases_preserves_order_and_isolates_validation_errors() -> None:
    valid_trace = _trace()
    valid_scenario = _scenario()
    mismatched_trace = valid_trace.model_copy(deep=True)
    mismatched_trace.task.prompt = "Different prompt"

    report = evaluate_cases(
        [
            TraceScenarioPair(trace=valid_trace, scenario=valid_scenario, case_id="case-ok"),
            (mismatched_trace, valid_scenario),
        ]
    )

    assert report.summary.model_dump() == {
        "total_cases": 2,
        "evaluated_cases": 1,
        "validation_error_cases": 1,
        "execution_error_cases": 0,
    }
    assert [case.case_id for case in report.cases] == ["case-ok", valid_trace.trace_id]
    assert report.cases[0].status == "evaluated"
    assert report.cases[1].status == "validation_error"
    assert "prompt" in report.cases[1].validation_errors[0]


def test_evaluate_trace_case_isolates_evaluator_exceptions(monkeypatch: pytest.MonkeyPatch) -> None:
    import evalforge.runner as runner_mod

    def _boom(_trace: Trace, _scenario: BenchmarkScenario) -> object:
        raise RuntimeError("simulated evaluator failure")

    monkeypatch.setattr(runner_mod, "evaluate_tool_selection", _boom)

    case = evaluate_trace_case(_trace(), _scenario(), case_id="boom-case")

    assert case.status == "execution_error"
    assert len(case.execution_errors) == 1
    assert case.execution_errors[0].dimension == "tool_selection"
    assert case.execution_errors[0].error_type == "RuntimeError"
    assert case.evaluators.tool_selection is None
    assert case.evaluators.tool_arguments is not None


def test_evaluate_files_handles_missing_and_valid_files(tmp_path: Path) -> None:
    ok_report = evaluate_files(SCENARIO_PATH, TRACE_PATH)
    assert ok_report.summary.evaluated_cases == 1

    bad_report = evaluate_files(SCENARIO_PATH, tmp_path / "missing.json")
    assert bad_report.summary.validation_error_cases == 1
    assert bad_report.cases[0].status == "validation_error"
    assert "Trace load failed" in bad_report.cases[0].validation_errors[0]


def test_evaluate_jsonl_streams_and_isolates_bad_lines(tmp_path: Path) -> None:
    scenarios = load_benchmarks_directory(ROOT / "benchmarks")
    valid_line = json.dumps(
        json.loads(TRACE_PATH.read_text(encoding="utf-8")),
        separators=(",", ":"),
    )
    unknown_payload = json.loads(TRACE_PATH.read_text(encoding="utf-8"))
    unknown_payload["scenario_id"] = "nonexistent-scenario"
    unknown_line = json.dumps(unknown_payload, separators=(",", ":"))

    jsonl_path = tmp_path / "mixed.jsonl"
    jsonl_path.write_text(f"{valid_line}\n{{bad json\n{unknown_line}\n", encoding="utf-8")

    report = evaluate_jsonl(scenarios, jsonl_path)

    assert report.summary.model_dump() == {
        "total_cases": 3,
        "evaluated_cases": 1,
        "validation_error_cases": 2,
        "execution_error_cases": 0,
    }
    assert report.cases[0].status == "evaluated"
    assert report.cases[1].status == "validation_error"
    assert report.cases[2].status == "validation_error"
    assert "no scenario supplied" in report.cases[2].validation_errors[0]


def test_evaluate_manifest_and_validate_inputs(tmp_path: Path) -> None:
    manifest_report = evaluate_manifest(ROOT / "benchmarks" / "manifest.json")
    assert manifest_report.summary.total_cases >= 6
    assert manifest_report.summary.evaluated_cases == manifest_report.summary.total_cases

    warnings = validate_inputs(manifest_path=ROOT / "benchmarks" / "manifest.json")
    assert isinstance(warnings, list)

    partial_trace = json.loads(TRACE_PATH.read_text(encoding="utf-8"))
    partial_trace["capture_status"] = "partial"
    partial_path = tmp_path / "partial.json"
    partial_path.write_text(json.dumps(partial_trace), encoding="utf-8")
    single_warnings = validate_inputs(scenario_path=SCENARIO_PATH, trace_path=partial_path)
    assert any("partial_capture" in item for item in single_warnings)

    with pytest.raises(ValueError, match="ISO 8601"):
        evaluate_trace(_trace(), _scenario(), evaluated_at="not-a-timestamp")


def test_load_benchmarks_directory_skips_non_scenario_json_files(tmp_path: Path) -> None:
    bench_dir = tmp_path / "benchmarks"
    (bench_dir / "task_completion").mkdir(parents=True)
    (bench_dir / "traces").mkdir(parents=True)

    scenario_text = SCENARIO_PATH.read_text(encoding="utf-8")
    trace_text = TRACE_PATH.read_text(encoding="utf-8")

    (bench_dir / "task_completion" / "weather.json").write_text(scenario_text, encoding="utf-8")
    (bench_dir / "manifest.json").write_text(
        '{"schema_version": "1.0", "cases": []}', encoding="utf-8"
    )
    (bench_dir / "traces" / "weather.json").write_text(trace_text, encoding="utf-8")
    (bench_dir / "weather_trace.json").write_text(trace_text, encoding="utf-8")
    (bench_dir / "standalone_recording.json").write_text(trace_text, encoding="utf-8")

    loaded = load_benchmarks_directory(bench_dir)
    assert list(loaded) == ["weather-chennai-convert-001"]

    (bench_dir / "task_completion" / "broken_scenario.json").write_text(
        '{"schema_version": "1.0", "scenario_id": "broken"}', encoding="utf-8"
    )
    with pytest.raises(ValidationError):
        load_benchmarks_directory(bench_dir)


def test_load_benchmarks_directory_rejects_duplicate_scenario_ids(tmp_path: Path) -> None:
    bench_dir = tmp_path / "benchmarks"
    bench_dir.mkdir()
    payload = json.loads(SCENARIO_PATH.read_text(encoding="utf-8"))
    payload["scenario_id"] = "dup-scenario-001"
    scenario_text = json.dumps(payload)

    (bench_dir / "a_scenario.json").write_text(scenario_text, encoding="utf-8")
    duplicate_path = bench_dir / "b_scenario.json"
    duplicate_path.write_text(scenario_text, encoding="utf-8")

    with pytest.raises(ValueError, match="Duplicate scenario_id") as exc_info:
        load_benchmarks_directory(bench_dir)

    message = str(exc_info.value)
    assert "dup-scenario-001" in message
    assert str(duplicate_path) in message


def test_load_benchmarks_directory_loads_unique_scenario_ids(tmp_path: Path) -> None:
    bench_dir = tmp_path / "benchmarks"
    bench_dir.mkdir()
    first = json.loads(SCENARIO_PATH.read_text(encoding="utf-8"))
    second = dict(first)
    first["scenario_id"] = "scenario-a"
    second["scenario_id"] = "scenario-b"

    (bench_dir / "a_scenario.json").write_text(json.dumps(first), encoding="utf-8")
    (bench_dir / "b_scenario.json").write_text(json.dumps(second), encoding="utf-8")

    loaded = load_benchmarks_directory(bench_dir)
    assert list(loaded) == ["scenario-a", "scenario-b"]


def test_jsonl_validation_collects_errors_without_changing_the_iterator(tmp_path: Path) -> None:
    trace = json.loads(TRACE_PATH.read_text(encoding="utf-8"))
    trace["capture_status"] = "partial"
    path = tmp_path / "traces.jsonl"
    oversized = b"{" + b" " * MAX_TRACE_BYTES + b"}"
    path.write_bytes(oversized + b"\n" + b"[" * 10000 + b"\n" + json.dumps(trace).encode())

    with pytest.raises(JsonlValidationError) as failure:
        validate_inputs(traces_jsonl_path=path)
    first, second = failure.value.errors
    assert f"{path}:1:" in first and "byte trace limit" in first
    assert f"{path}:2:" in second and "nesting" in second
    assert any("partial_capture" in warning for warning in failure.value.warnings)

    with pytest.raises(ValueError, match="byte trace limit") as error:
        next(iter_traces_jsonl(path))
    assert f"{path}:2:" not in str(error.value)
