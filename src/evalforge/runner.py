"""Deterministic multi-dimension evaluation runner for EvalForge."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from evalforge.evaluators.failure_recovery import (
    FailureRecoveryResult,
    evaluate_failure_recovery,
)
from evalforge.evaluators.instruction_adherence import (
    InstructionAdherenceResult,
    evaluate_instruction_adherence,
)
from evalforge.evaluators.state_consistency import (
    StateConsistencyResult,
    evaluate_state_consistency,
)
from evalforge.evaluators.task_completion import (
    TaskCompletionResult,
    evaluate_task_completion,
)
from evalforge.evaluators.tool_arguments import (
    ToolArgumentResult,
    evaluate_tool_arguments,
)
from evalforge.evaluators.tool_selection import (
    ToolSelectionResult,
    evaluate_tool_selection,
)
from evalforge.loaders import _iter_bounded_jsonl_lines, load_benchmark, load_trace
from evalforge.schemas import (
    BenchmarkScenario,
    CoreDimension,
    Trace,
    _validate_timestamp,
)
from evalforge.validation import (
    InteractionToolMismatchError,
    RepeatedInteractionOperationError,
    collect_trace_warnings,
    validate_trace_against_scenario,
)

FALLBACK_FRAMEWORK_VERSION = "0.1.0"


def get_framework_version() -> str:
    """Return the installed EvalForge package version or fallback version."""
    try:
        return package_version("evalforge")
    except PackageNotFoundError:
        return FALLBACK_FRAMEWORK_VERSION


class StrictRunnerModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TraceWarningRecord(StrictRunnerModel):
    code: str
    message: str
    event_id: str | None = None


class EvaluatorErrorRecord(StrictRunnerModel):
    dimension: CoreDimension
    evaluator_name: str
    error_type: str
    message: str


class DimensionEvaluations(StrictRunnerModel):
    tool_selection: ToolSelectionResult | None = None
    tool_arguments: ToolArgumentResult | None = None
    failure_recovery: FailureRecoveryResult | None = None
    state_consistency: StateConsistencyResult | None = None
    instruction_adherence: InstructionAdherenceResult | None = None
    task_completion: TaskCompletionResult | None = None


class CaseEvaluationResult(StrictRunnerModel):
    case_id: str
    scenario_id: str | None = None
    trace_id: str | None = None
    scenario_path: str | None = None
    trace_path: str | None = None
    status: Literal["evaluated", "validation_error", "execution_error"]
    warnings: list[TraceWarningRecord] = Field(default_factory=list)
    evaluators: DimensionEvaluations = Field(default_factory=DimensionEvaluations)
    validation_errors: list[str] = Field(default_factory=list)
    execution_errors: list[EvaluatorErrorRecord] = Field(default_factory=list)


class RunSummary(StrictRunnerModel):
    total_cases: int
    evaluated_cases: int
    validation_error_cases: int
    execution_error_cases: int


class EvaluationRunReport(StrictRunnerModel):
    framework_name: Literal["evalforge"] = "evalforge"
    framework_version: str
    schema_version: Literal["1.0"] = "1.0"
    evaluated_at: str | None = None
    summary: RunSummary
    cases: list[CaseEvaluationResult]


class BenchmarkManifestCase(StrictRunnerModel):
    case_id: str = Field(min_length=1, max_length=128)
    scenario: str = Field(min_length=1)
    trace: str = Field(min_length=1)


class BenchmarkManifest(StrictRunnerModel):
    schema_version: Literal["1.0"]
    cases: list[BenchmarkManifestCase] = Field(min_length=1)


@dataclass(frozen=True)
class TraceScenarioPair:
    """In-memory trace/scenario pair with optional case metadata."""

    trace: Trace
    scenario: BenchmarkScenario
    case_id: str | None = None
    scenario_path: str | None = None
    trace_path: str | None = None


def _validate_evaluated_at(evaluated_at: str | None) -> str | None:
    if evaluated_at is None:
        return None
    validated = _validate_timestamp(evaluated_at)
    return validated


def _run_all_evaluators(
    trace: Trace,
    scenario: BenchmarkScenario,
) -> tuple[DimensionEvaluations, list[EvaluatorErrorRecord]]:
    execution_errors: list[EvaluatorErrorRecord] = []

    tool_selection: ToolSelectionResult | None = None
    tool_arguments: ToolArgumentResult | None = None
    failure_recovery: FailureRecoveryResult | None = None
    state_consistency: StateConsistencyResult | None = None
    instruction_adherence: InstructionAdherenceResult | None = None
    task_completion: TaskCompletionResult | None = None

    try:
        tool_selection = evaluate_tool_selection(trace, scenario)
    except Exception as exc:
        execution_errors.append(
            EvaluatorErrorRecord(
                dimension="tool_selection",
                evaluator_name="tool_selection_correctness",
                error_type=type(exc).__name__,
                message=str(exc),
            )
        )

    try:
        tool_arguments = evaluate_tool_arguments(trace, scenario)
    except Exception as exc:
        execution_errors.append(
            EvaluatorErrorRecord(
                dimension="tool_arguments",
                evaluator_name="tool_argument_correctness",
                error_type=type(exc).__name__,
                message=str(exc),
            )
        )

    try:
        failure_recovery = evaluate_failure_recovery(trace, scenario)
    except Exception as exc:
        execution_errors.append(
            EvaluatorErrorRecord(
                dimension="failure_recovery",
                evaluator_name="failure_recovery",
                error_type=type(exc).__name__,
                message=str(exc),
            )
        )

    try:
        state_consistency = evaluate_state_consistency(trace, scenario)
    except Exception as exc:
        execution_errors.append(
            EvaluatorErrorRecord(
                dimension="state_consistency",
                evaluator_name="state_consistency",
                error_type=type(exc).__name__,
                message=str(exc),
            )
        )

    try:
        instruction_adherence = evaluate_instruction_adherence(trace, scenario)
    except Exception as exc:
        execution_errors.append(
            EvaluatorErrorRecord(
                dimension="instruction_adherence",
                evaluator_name="instruction_adherence",
                error_type=type(exc).__name__,
                message=str(exc),
            )
        )

    try:
        task_completion = evaluate_task_completion(trace, scenario)
    except Exception as exc:
        execution_errors.append(
            EvaluatorErrorRecord(
                dimension="task_completion",
                evaluator_name="task_completion",
                error_type=type(exc).__name__,
                message=str(exc),
            )
        )

    return (
        DimensionEvaluations(
            tool_selection=tool_selection,
            tool_arguments=tool_arguments,
            failure_recovery=failure_recovery,
            state_consistency=state_consistency,
            instruction_adherence=instruction_adherence,
            task_completion=task_completion,
        ),
        execution_errors,
    )


def evaluate_trace_case(
    trace: Trace,
    scenario: BenchmarkScenario,
    *,
    case_id: str | None = None,
    scenario_path: str | None = None,
    trace_path: str | None = None,
) -> CaseEvaluationResult:
    """Evaluate one trace/scenario pair independently across all six dimensions."""
    resolved_case_id = case_id or (trace.trace_id if isinstance(trace, Trace) else "unknown-case")
    resolved_trace_id = trace.trace_id if isinstance(trace, Trace) else None
    resolved_scenario_id = scenario.scenario_id if isinstance(scenario, BenchmarkScenario) else None

    if not isinstance(trace, Trace):
        return CaseEvaluationResult(
            case_id=resolved_case_id,
            scenario_id=resolved_scenario_id,
            trace_id=resolved_trace_id,
            scenario_path=scenario_path,
            trace_path=trace_path,
            status="validation_error",
            validation_errors=["trace must be an EvalForge Trace"],
        )
    if not isinstance(scenario, BenchmarkScenario):
        return CaseEvaluationResult(
            case_id=resolved_case_id,
            scenario_id=resolved_scenario_id,
            trace_id=resolved_trace_id,
            scenario_path=scenario_path,
            trace_path=trace_path,
            status="validation_error",
            validation_errors=["scenario must be an EvalForge BenchmarkScenario"],
        )

    try:
        validated_trace = Trace.model_validate(trace.model_dump(mode="json"))
        validated_scenario = BenchmarkScenario.model_validate(scenario.model_dump(mode="json"))
    except ValidationError as exc:
        return CaseEvaluationResult(
            case_id=resolved_case_id,
            scenario_id=resolved_scenario_id,
            trace_id=resolved_trace_id,
            scenario_path=scenario_path,
            trace_path=trace_path,
            status="validation_error",
            validation_errors=[str(exc)],
        )

    try:
        validate_trace_against_scenario(validated_trace, validated_scenario)
    except (InteractionToolMismatchError, RepeatedInteractionOperationError):
        # Evaluators handle interaction/tool mismatches and repeated operations explicitly.
        pass
    except ValueError as exc:
        return CaseEvaluationResult(
            case_id=resolved_case_id,
            scenario_id=validated_scenario.scenario_id,
            trace_id=validated_trace.trace_id,
            scenario_path=scenario_path,
            trace_path=trace_path,
            status="validation_error",
            validation_errors=[str(exc)],
        )

    warnings = [
        TraceWarningRecord(
            code=warning.code,
            message=warning.message,
            event_id=warning.event_id,
        )
        for warning in collect_trace_warnings(validated_trace, validated_scenario)
    ]
    evaluators, execution_errors = _run_all_evaluators(validated_trace, validated_scenario)

    status: Literal["evaluated", "validation_error", "execution_error"]
    status = "execution_error" if execution_errors else "evaluated"

    return CaseEvaluationResult(
        case_id=resolved_case_id,
        scenario_id=validated_scenario.scenario_id,
        trace_id=validated_trace.trace_id,
        scenario_path=scenario_path,
        trace_path=trace_path,
        status=status,
        warnings=warnings,
        evaluators=evaluators,
        validation_errors=[],
        execution_errors=execution_errors,
    )


def _build_report(
    cases: list[CaseEvaluationResult],
    *,
    evaluated_at: str | None = None,
) -> EvaluationRunReport:
    validated_timestamp = _validate_evaluated_at(evaluated_at)
    evaluated_count = sum(1 for case in cases if case.status == "evaluated")
    validation_error_count = sum(1 for case in cases if case.status == "validation_error")
    execution_error_count = sum(1 for case in cases if case.status == "execution_error")

    return EvaluationRunReport(
        framework_version=get_framework_version(),
        evaluated_at=validated_timestamp,
        summary=RunSummary(
            total_cases=len(cases),
            evaluated_cases=evaluated_count,
            validation_error_cases=validation_error_count,
            execution_error_cases=execution_error_count,
        ),
        cases=cases,
    )


def evaluate_trace(
    trace: Trace,
    scenario: BenchmarkScenario,
    *,
    case_id: str | None = None,
    evaluated_at: str | None = None,
) -> EvaluationRunReport:
    """Evaluate a single in-memory trace/scenario pair and return a run report."""
    case_result = evaluate_trace_case(trace, scenario, case_id=case_id)
    return _build_report([case_result], evaluated_at=evaluated_at)


def evaluate_cases(
    cases: Sequence[TraceScenarioPair | tuple[Trace, BenchmarkScenario]],
    *,
    evaluated_at: str | None = None,
) -> EvaluationRunReport:
    """Evaluate multiple trace/scenario pairs in deterministic input order."""
    results: list[CaseEvaluationResult] = []
    for index, item in enumerate(cases, start=1):
        if isinstance(item, TraceScenarioPair):
            results.append(
                evaluate_trace_case(
                    item.trace,
                    item.scenario,
                    case_id=item.case_id or f"case-{index}",
                    scenario_path=item.scenario_path,
                    trace_path=item.trace_path,
                )
            )
        else:
            trace, scenario = item
            fallback_id = trace.trace_id if isinstance(trace, Trace) else f"case-{index}"
            results.append(evaluate_trace_case(trace, scenario, case_id=fallback_id))
    return _build_report(results, evaluated_at=evaluated_at)


def evaluate_files(
    scenario_path: str | Path,
    trace_path: str | Path,
    *,
    case_id: str | None = None,
    evaluated_at: str | None = None,
) -> EvaluationRunReport:
    """Load and evaluate one scenario JSON file and one trace JSON file."""
    case_result = _evaluate_path_pair(
        Path(scenario_path),
        Path(trace_path),
        case_id=case_id,
    )
    return _build_report([case_result], evaluated_at=evaluated_at)


def _evaluate_path_pair(
    scenario_path: Path,
    trace_path: Path,
    *,
    case_id: str | None = None,
) -> CaseEvaluationResult:
    resolved_case_id = case_id or trace_path.stem
    scenario_str = str(scenario_path)
    trace_str = str(trace_path)

    scenario: BenchmarkScenario | None = None
    trace: Trace | None = None
    errors: list[str] = []

    try:
        scenario = load_benchmark(scenario_path)
    except (OSError, ValidationError, ValueError) as exc:
        errors.append(f"Scenario load failed: {exc}")

    try:
        trace = load_trace(trace_path)
    except (OSError, ValidationError, ValueError) as exc:
        errors.append(f"Trace load failed: {exc}")

    if errors or scenario is None or trace is None:
        return CaseEvaluationResult(
            case_id=resolved_case_id,
            scenario_id=scenario.scenario_id if scenario is not None else None,
            trace_id=trace.trace_id if trace is not None else None,
            scenario_path=scenario_str,
            trace_path=trace_str,
            status="validation_error",
            validation_errors=errors,
        )

    return evaluate_trace_case(
        trace,
        scenario,
        case_id=case_id or trace.trace_id,
        scenario_path=scenario_str,
        trace_path=trace_str,
    )


def _is_non_scenario_json(file_path: Path, *, root: Path) -> bool:
    rel_parts = file_path.relative_to(root).parts
    if file_path.name == "manifest.json":
        return True
    if "traces" in rel_parts[:-1]:
        return True
    if file_path.name.endswith(("_trace.json", ".trace.json")):
        return True

    import json

    try:
        payload = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return False
    if isinstance(payload, dict):
        if "trace_id" in payload and "events" in payload:
            return True
        if "cases" in payload and "scenario_id" not in payload:
            return True
    return False


def load_benchmarks_directory(benchmarks_dir: str | Path) -> dict[str, BenchmarkScenario]:
    """Load all scenario JSON files under a directory, skipping non-scenario files."""
    root = Path(benchmarks_dir)
    if not root.is_dir():
        raise OSError(f"Benchmark directory does not exist: {root}")

    scenarios: dict[str, BenchmarkScenario] = {}
    for file_path in sorted(root.rglob("*.json")):
        if _is_non_scenario_json(file_path, root=root):
            continue
        scenario = load_benchmark(file_path)
        if scenario.scenario_id in scenarios:
            raise ValueError(f"Duplicate scenario_id {scenario.scenario_id!r} in {file_path}")
        scenarios[scenario.scenario_id] = scenario
    if not scenarios:
        raise ValueError(f"No benchmark scenario JSON files found in {root}")
    return scenarios


def evaluate_jsonl(
    scenarios: Mapping[str, BenchmarkScenario],
    traces_jsonl_path: str | Path,
    *,
    evaluated_at: str | None = None,
) -> EvaluationRunReport:
    """Evaluate traces from a JSONL file against a mapping of validated scenarios."""
    jsonl_path = Path(traces_jsonl_path)
    if not jsonl_path.is_file():
        raise OSError(f"Trace JSONL file does not exist: {jsonl_path}")

    results: list[CaseEvaluationResult] = []
    seen_trace_ids: dict[str, int] = {}
    synthetic_indexes: list[int] = []
    # Stream line-by-line so one invalid trace line does not abort subsequent lines.
    with jsonl_path.open("rb") as stream:
        for line_number, raw_line in _iter_bounded_jsonl_lines(stream):
            line_case_id = f"{jsonl_path.name}:{line_number}"
            try:
                trace = _load_trace_line(raw_line, line_number=line_number, source=jsonl_path)
            except (ValidationError, ValueError) as exc:
                synthetic_indexes.append(len(results))
                results.append(
                    CaseEvaluationResult(
                        case_id=line_case_id,
                        trace_path=f"{jsonl_path}:{line_number}",
                        status="validation_error",
                        validation_errors=[str(exc)],
                    )
                )
                continue

            # trace_id becomes the report case_id, which must stay unique for comparison.
            first_line = seen_trace_ids.setdefault(trace.trace_id, line_number)
            if first_line != line_number:
                synthetic_indexes.append(len(results))
                results.append(
                    CaseEvaluationResult(
                        case_id=line_case_id,
                        scenario_id=trace.scenario_id,
                        trace_id=trace.trace_id,
                        trace_path=f"{jsonl_path}:{line_number}",
                        status="validation_error",
                        validation_errors=[
                            f"{jsonl_path}:{line_number}: duplicate trace_id "
                            f"{trace.trace_id!r} (first seen on line {first_line})"
                        ],
                    )
                )
                continue

            scenario = scenarios.get(trace.scenario_id)
            if scenario is None:
                results.append(
                    CaseEvaluationResult(
                        case_id=trace.trace_id,
                        scenario_id=trace.scenario_id,
                        trace_id=trace.trace_id,
                        trace_path=f"{jsonl_path}:{line_number}",
                        status="validation_error",
                        validation_errors=[
                            f"{jsonl_path}:{line_number}: no scenario supplied for "
                            f"{trace.scenario_id!r}"
                        ],
                    )
                )
                continue

            results.append(
                evaluate_trace_case(
                    trace,
                    scenario,
                    case_id=trace.trace_id,
                    trace_path=f"{jsonl_path}:{line_number}",
                )
            )

    if not results:
        raise ValueError(f"No traces found in {jsonl_path}")

    _disambiguate_synthetic_case_ids(results, synthetic_indexes)

    return _build_report(results, evaluated_at=evaluated_at)


def _disambiguate_synthetic_case_ids(
    results: list[CaseEvaluationResult], synthetic_indexes: list[int]
) -> None:
    """Rename generated ``<file>:<line>`` case IDs that collide with other case IDs.

    ``trace_id`` is an arbitrary string, so a valid trace can legitimately be named
    ``traces.jsonl:2`` and collide with the ID generated for an unusable line. Real
    trace IDs stay authoritative; only generated IDs are suffixed, so the report
    never carries duplicate case IDs into comparison.
    """
    synthetic_index_set = set(synthetic_indexes)
    taken = {
        result.case_id for index, result in enumerate(results) if index not in synthetic_index_set
    }
    for index in synthetic_indexes:
        result = results[index]
        if result.case_id not in taken:
            taken.add(result.case_id)
            continue
        suffix = 2
        while f"{result.case_id}#{suffix}" in taken:
            suffix += 1
        renamed = f"{result.case_id}#{suffix}"
        results[index] = result.model_copy(update={"case_id": renamed})
        taken.add(renamed)


def _load_trace_line(raw_line: bytes | None, *, line_number: int, source: Path) -> Trace:
    import json

    from evalforge.loaders import _unique_object
    from evalforge.schemas import MAX_TRACE_BYTES

    if raw_line is None or len(raw_line) > MAX_TRACE_BYTES:
        raise ValueError(f"{source}:{line_number}: exceeds the {MAX_TRACE_BYTES}-byte trace limit")
    try:
        payload = json.loads(raw_line, object_pairs_hook=_unique_object)
        return Trace.model_validate(payload)
    except (UnicodeDecodeError, json.JSONDecodeError, ValidationError, ValueError) as exc:
        raise ValueError(f"{source}:{line_number}: {exc}") from exc


def load_manifest(manifest_path: str | Path) -> BenchmarkManifest:
    """Load and validate a benchmark manifest JSON file."""
    from evalforge.loaders import _read_json
    from evalforge.schemas import MAX_SCENARIO_BYTES

    path = Path(manifest_path)
    return BenchmarkManifest.model_validate(_read_json(path, max_bytes=MAX_SCENARIO_BYTES))


def evaluate_manifest(
    manifest_path: str | Path,
    *,
    evaluated_at: str | None = None,
) -> EvaluationRunReport:
    """Evaluate all scenario/trace pairs declared in a benchmark manifest."""
    path = Path(manifest_path)
    manifest = load_manifest(path)
    base_dir = path.parent

    results: list[CaseEvaluationResult] = []
    for entry in manifest.cases:
        scenario_path = (base_dir / entry.scenario).resolve()
        trace_path = (base_dir / entry.trace).resolve()
        results.append(
            _evaluate_path_pair(
                scenario_path,
                trace_path,
                case_id=entry.case_id,
            )
        )
    return _build_report(results, evaluated_at=evaluated_at)


class JsonlValidationError(ValueError):
    """All invalid trace lines and the warnings from valid traces in the same file."""

    def __init__(self, errors: list[str], warnings: list[str]) -> None:
        super().__init__("\n".join(errors))
        self.errors = errors
        self.warnings = warnings


def _validate_jsonl(path: Path, scenarios: Mapping[str, BenchmarkScenario] | None) -> list[str]:
    errors: list[str] = []
    warnings: list[str] = []
    with path.open("rb") as stream:
        for number, raw in _iter_bounded_jsonl_lines(stream):
            try:
                trace = _load_trace_line(raw, line_number=number, source=path)
            except RecursionError:
                errors.append(f"{path}:{number}: JSON nesting is too deep")
                continue
            except ValueError as exc:
                errors.append(str(exc))
                continue

            matched = None
            if scenarios is not None:
                matched = scenarios.get(trace.scenario_id)
                if matched is None:
                    errors.append(
                        f"{path}:{number}: no scenario supplied for {trace.scenario_id!r}"
                    )
                    continue
                try:
                    validate_trace_against_scenario(trace, matched)
                except ValueError as exc:
                    errors.append(f"{path}:{number}: {exc}")
                    continue

            for warning in collect_trace_warnings(trace, matched):
                warnings.append(f"[{trace.trace_id}] {warning.code}: {warning.message}")

    if errors:
        raise JsonlValidationError(errors, warnings)
    return warnings


def validate_inputs(
    *,
    scenario_path: str | Path | None = None,
    trace_path: str | Path | None = None,
    benchmarks_dir: str | Path | None = None,
    traces_jsonl_path: str | Path | None = None,
    manifest_path: str | Path | None = None,
) -> list[str]:
    """Validate scenarios, traces, JSONL collections, or manifests; return warning messages."""
    warnings: list[str] = []

    if manifest_path is not None:
        path = Path(manifest_path)
        manifest = load_manifest(path)
        base_dir = path.parent
        for entry in manifest.cases:
            scenario = load_benchmark(base_dir / entry.scenario)
            trace = load_trace(base_dir / entry.trace, scenario=scenario)
            for warning in collect_trace_warnings(trace, scenario):
                warnings.append(f"[{entry.case_id}] {warning.code}: {warning.message}")
        return warnings

    if benchmarks_dir is not None or traces_jsonl_path is not None:
        scenarios: Mapping[str, BenchmarkScenario] | None = None
        if benchmarks_dir is not None:
            scenarios = load_benchmarks_directory(benchmarks_dir)
        if traces_jsonl_path is not None:
            return _validate_jsonl(Path(traces_jsonl_path), scenarios)
        return warnings

    single_scenario: BenchmarkScenario | None = None
    if scenario_path is not None:
        single_scenario = load_benchmark(scenario_path)
    if trace_path is not None:
        single_trace = load_trace(trace_path, scenario=single_scenario)
        for warning in collect_trace_warnings(single_trace, single_scenario):
            warnings.append(f"[{single_trace.trace_id}] {warning.code}: {warning.message}")
    return warnings
