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
from evalforge.runner import EvaluationRunReport, JsonlValidationError
from evalforge.schemas import MAX_TRACE_BYTES, ToolCallEvent, ToolResultEvent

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
    # Keep this line's trace_id unique so it exercises the unknown-scenario path.
    unknown_payload["trace_id"] = f"{unknown_payload['trace_id']}-unknown-scenario"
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


def test_evaluate_jsonl_rejects_duplicate_trace_ids(tmp_path: Path) -> None:
    scenarios = load_benchmarks_directory(ROOT / "benchmarks")
    payload = json.loads(TRACE_PATH.read_text(encoding="utf-8"))
    line = json.dumps(payload, separators=(",", ":"))

    jsonl_path = tmp_path / "duplicate.jsonl"
    jsonl_path.write_text(f"{line}\n{line}\n", encoding="utf-8")

    report = evaluate_jsonl(scenarios, jsonl_path)

    assert [case.status for case in report.cases] == ["evaluated", "validation_error"]
    assert report.cases[0].case_id == payload["trace_id"]
    duplicate = report.cases[1]
    assert duplicate.trace_id == payload["trace_id"]
    assert duplicate.trace_path == f"{jsonl_path}:2"
    assert f"duplicate trace_id {payload['trace_id']!r}" in duplicate.validation_errors[0]
    assert "first seen on line 1" in duplicate.validation_errors[0]
    # The report must stay usable with report comparison, which rejects duplicates.
    assert len({case.case_id for case in report.cases}) == len(report.cases)


def test_evaluate_jsonl_generated_case_ids_never_collide_with_trace_ids(
    tmp_path: Path,
) -> None:
    scenarios = load_benchmarks_directory(ROOT / "benchmarks")
    payload = json.loads(TRACE_PATH.read_text(encoding="utf-8"))

    # A trace_id is an arbitrary string, so it can be named exactly like the
    # "<file>:<line>" ID generated for the unusable line above it.
    jsonl_path = tmp_path / "collide.jsonl"
    colliding = dict(payload, trace_id=f"{jsonl_path.name}:1")
    jsonl_path.write_text(
        f"{{bad json\n{json.dumps(colliding, separators=(',', ':'))}\n",
        encoding="utf-8",
    )

    report = evaluate_jsonl(scenarios, jsonl_path)

    assert [case.status for case in report.cases] == ["validation_error", "evaluated"]
    # The real trace keeps its own ID; only the generated one is disambiguated.
    assert report.cases[1].case_id == f"{jsonl_path.name}:1"
    assert report.cases[0].case_id == f"{jsonl_path.name}:1#2"
    assert len({case.case_id for case in report.cases}) == len(report.cases)


def test_evaluate_jsonl_generated_case_id_collision_in_either_order(
    tmp_path: Path,
) -> None:
    scenarios = load_benchmarks_directory(ROOT / "benchmarks")
    payload = json.loads(TRACE_PATH.read_text(encoding="utf-8"))

    # Same collision, with the valid trace read before the unusable line.
    jsonl_path = tmp_path / "reverse.jsonl"
    colliding = dict(payload, trace_id=f"{jsonl_path.name}:2")
    jsonl_path.write_text(
        f"{json.dumps(colliding, separators=(',', ':'))}\n{{bad json\n",
        encoding="utf-8",
    )

    report = evaluate_jsonl(scenarios, jsonl_path)

    assert [case.status for case in report.cases] == ["evaluated", "validation_error"]
    assert report.cases[0].case_id == f"{jsonl_path.name}:2"
    assert report.cases[1].case_id == f"{jsonl_path.name}:2#2"
    assert len({case.case_id for case in report.cases}) == len(report.cases)


def test_evaluate_jsonl_accepts_unique_trace_ids(tmp_path: Path) -> None:
    scenarios = load_benchmarks_directory(ROOT / "benchmarks")
    payload = json.loads(TRACE_PATH.read_text(encoding="utf-8"))
    second = dict(payload, trace_id=f"{payload['trace_id']}-second")

    jsonl_path = tmp_path / "unique.jsonl"
    jsonl_path.write_text(
        f"{json.dumps(payload, separators=(',', ':'))}\n"
        f"{json.dumps(second, separators=(',', ':'))}\n",
        encoding="utf-8",
    )

    report = evaluate_jsonl(scenarios, jsonl_path)

    assert [case.status for case in report.cases] == ["evaluated", "evaluated"]
    assert [case.case_id for case in report.cases] == [payload["trace_id"], second["trace_id"]]
    assert report.summary.validation_error_cases == 0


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


def test_evaluate_jsonl_skips_oversized_record_with_late_nonblank_and_eof(tmp_path: Path) -> None:
    scenario = _scenario()
    scenarios = {scenario.scenario_id: scenario}
    valid = json.dumps(json.loads(TRACE_PATH.read_bytes())).encode()
    path = tmp_path / "oversized.jsonl"
    # The first bounded chunk is entirely whitespace. A later non-whitespace byte
    # must still make this oversized line a validation error, not a skipped blank.
    with path.open("wb") as stream:
        stream.write(b"\n")
        stream.write(b" " * (MAX_TRACE_BYTES + 2) + b"x\r\n")
        stream.write(valid + b"\r\n")
        stream.write(b"x" * (MAX_TRACE_BYTES + 1))  # Oversized line ending at EOF.

    report = evaluate_jsonl(scenarios, path)
    assert [case.status for case in report.cases] == [
        "validation_error",
        "evaluated",
        "validation_error",
    ]
    assert [case.trace_path for case in report.cases] == [f"{path}:2", f"{path}:3", f"{path}:4"]
    for case in (report.cases[0], report.cases[2]):
        assert f"{MAX_TRACE_BYTES}-byte trace limit" in case.validation_errors[0]


def _all_six_failing_trace() -> Trace:
    """Build a schema-valid trace that triggers findings across all six evaluators."""
    trace = _trace()
    state_update = trace.events[2].model_copy(deep=True, update={"event_id": "e5", "sequence": 5})
    for change in state_update.data.changes:
        change.source_call_id = "c2"
    state_update.data.changes[2].value = 99

    trace.events[0].data.arguments = {"city": "Madurai"}
    trace.events[1] = ToolResultEvent(
        event_id="e2",
        sequence=2,
        type="tool_result",
        data={
            "call_id": "c1",
            "status": "error",
            "error": {"code": "timeout", "message": "timeout", "retryable": True},
        },
    )
    trace.events[2] = ToolCallEvent(
        event_id="e3",
        sequence=3,
        type="tool_call",
        data={
            "call_id": "c2",
            "operation_id": "weather",
            "attempt": 2,
            "scenario_interaction_id": "weather_lookup",
            "tool_name": "weather.lookup",
            "arguments": {"city": "Chennai"},
        },
    )
    trace.events.extend(
        [
            ToolResultEvent(
                event_id="e4",
                sequence=4,
                type="tool_result",
                data={
                    "call_id": "c2",
                    "status": "success",
                    "result": {
                        "city": "Chennai",
                        "condition": "sunny",
                        "temperature_c": 32,
                    },
                },
            ),
            state_update,
            ToolCallEvent(
                event_id="e6",
                sequence=6,
                type="tool_call",
                data={
                    "call_id": "c3",
                    "operation_id": "extra",
                    "attempt": 1,
                    "tool_name": "unlisted.tool",
                    "arguments": {},
                },
            ),
            ToolResultEvent(
                event_id="e7",
                sequence=7,
                type="tool_result",
                data={"call_id": "c3", "status": "success", "result": {}},
            ),
        ]
    )
    trace.final_response.data["temperature_f"] = 0.0
    return trace


def test_cross_evaluator_all_passing_has_zero_findings() -> None:
    scenario = _scenario()
    trace = _trace()
    scenario.task.instructions = []
    trace.task.instructions = []

    report = evaluate_trace(trace, scenario, evaluated_at="2026-12-28T20:00:00Z")

    assert report.summary.model_dump() == {
        "total_cases": 1,
        "evaluated_cases": 1,
        "validation_error_cases": 0,
        "execution_error_cases": 0,
    }
    case = report.cases[0]
    assert case.status == "evaluated"
    assert case.execution_errors == []
    for dimension in (
        "tool_selection",
        "tool_arguments",
        "failure_recovery",
        "state_consistency",
        "instruction_adherence",
        "task_completion",
    ):
        result = getattr(case.evaluators, dimension)
        assert result is not None
        assert result.status == "completed"
        assert result.findings == []


def test_cross_evaluator_preserves_findings_across_all_six_dimensions() -> None:
    report = evaluate_trace(
        _all_six_failing_trace(),
        _scenario(),
        evaluated_at="2026-12-28T20:00:00Z",
    )

    assert report.summary.model_dump() == {
        "total_cases": 1,
        "evaluated_cases": 1,
        "validation_error_cases": 0,
        "execution_error_cases": 0,
    }
    restored = EvaluationRunReport.model_validate_json(report.model_dump_json())
    case = restored.cases[0]
    assert case.status == "evaluated"
    assert case.execution_errors == []

    expected = {
        "tool_selection": (
            "tool_selection_correctness",
            "partially_evaluated",
            ["tool_policy_violation"],
        ),
        "tool_arguments": (
            "tool_argument_correctness",
            "partially_evaluated",
            ["argument_value_mismatch"],
        ),
        "failure_recovery": ("failure_recovery", "completed", ["attempt_budget_exceeded"]),
        "state_consistency": (
            "state_consistency",
            "completed",
            ["response_state_mismatch", "state_value_mismatch"],
        ),
        "instruction_adherence": (
            "instruction_adherence",
            "partially_evaluated",
            [
                "attempt_budget_violation",
                "tool_allowlist_violation",
                "unverifiable_freeform_instructions",
            ],
        ),
        "task_completion": ("task_completion", "completed", ["numeric_check_failed"]),
    }
    for dimension, (expected_name, expected_status, expected_codes) in expected.items():
        result = getattr(case.evaluators, dimension)
        assert result is not None
        assert result.evaluator_name == expected_name
        assert result.status == expected_status
        assert [finding.code for finding in result.findings] == expected_codes


def test_cross_evaluator_mixed_batch_keeps_results_and_isolates_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import evalforge.runner as runner_mod

    clean_scenario = _scenario()
    clean_trace = _trace()
    clean_scenario.task.instructions = []
    clean_trace.task.instructions = []

    partial_trace = _trace()
    partial_trace.final_response.data["temperature_f"] = 0.0

    failing_trace = _all_six_failing_trace()
    failing_trace.trace_id = "trace-all-six-error"

    original_state = runner_mod.evaluate_state_consistency

    def _maybe_fail(trace: Trace, scenario: BenchmarkScenario) -> object:
        if trace.trace_id == "trace-all-six-error":
            raise RuntimeError("simulated state evaluator crash")
        return original_state(trace, scenario)

    monkeypatch.setattr(runner_mod, "evaluate_state_consistency", _maybe_fail)

    report = evaluate_cases(
        [
            TraceScenarioPair(trace=clean_trace, scenario=clean_scenario, case_id="all-pass"),
            TraceScenarioPair(trace=partial_trace, scenario=_scenario(), case_id="mixed-partial"),
            TraceScenarioPair(trace=failing_trace, scenario=_scenario(), case_id="mixed-error"),
        ],
        evaluated_at="2026-12-28T20:00:00Z",
    )

    assert report.summary.model_dump() == {
        "total_cases": 3,
        "evaluated_cases": 2,
        "validation_error_cases": 0,
        "execution_error_cases": 1,
    }
    by_id = {case.case_id: case for case in report.cases}

    assert by_id["all-pass"].status == "evaluated"
    assert by_id["all-pass"].evaluators.task_completion is not None
    assert by_id["all-pass"].evaluators.task_completion.findings == []

    partial = by_id["mixed-partial"]
    assert partial.status == "evaluated"
    assert partial.evaluators.tool_selection is not None
    assert partial.evaluators.tool_selection.findings == []
    assert partial.evaluators.tool_arguments is not None
    assert partial.evaluators.tool_arguments.findings == []
    assert partial.evaluators.failure_recovery is not None
    assert partial.evaluators.failure_recovery.findings == []
    assert partial.evaluators.state_consistency is not None
    assert partial.evaluators.state_consistency.findings == []
    assert partial.evaluators.task_completion is not None
    assert [f.code for f in partial.evaluators.task_completion.findings] == ["numeric_check_failed"]
    assert partial.evaluators.instruction_adherence is not None
    assert [f.code for f in partial.evaluators.instruction_adherence.findings] == [
        "unverifiable_freeform_instructions"
    ]

    errored = by_id["mixed-error"]
    assert errored.status == "execution_error"
    assert [e.dimension for e in errored.execution_errors] == ["state_consistency"]
    assert errored.evaluators.state_consistency is None
    assert errored.evaluators.tool_selection is not None
    assert [f.code for f in errored.evaluators.tool_selection.findings] == ["tool_policy_violation"]
    assert errored.evaluators.tool_arguments is not None
    assert [f.code for f in errored.evaluators.tool_arguments.findings] == [
        "argument_value_mismatch"
    ]
    assert errored.evaluators.failure_recovery is not None
    assert [f.code for f in errored.evaluators.failure_recovery.findings] == [
        "attempt_budget_exceeded"
    ]
    assert errored.evaluators.task_completion is not None
    assert [f.code for f in errored.evaluators.task_completion.findings] == ["numeric_check_failed"]
