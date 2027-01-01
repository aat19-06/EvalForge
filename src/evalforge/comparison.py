"""Compare two saved EvalForge reports without running any evaluators."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Literal, get_args

from evalforge.loaders import _unique_object
from evalforge.runner import CaseEvaluationResult, EvaluationRunReport, StrictRunnerModel
from evalforge.schemas import CoreDimension


class FindingReference(StrictRunnerModel):
    """The parts of a finding that identify the check and its target."""

    dimension: CoreDimension
    code: str
    target: dict[str, str | int]


class CaseComparison(StrictRunnerModel):
    """Presence, status and observed findings for a single case ID."""

    case_id: str
    change: Literal["added", "removed", "matched"]
    baseline_status: str | None
    current_status: str | None
    new_findings: list[FindingReference]
    resolved_findings: list[FindingReference]
    unchanged_findings: list[FindingReference]
    added_validation_errors: list[str]
    resolved_validation_errors: list[str]


class ReportComparison(StrictRunnerModel):
    """A deterministic comparison ordered by case ID."""

    cases: list[CaseComparison]


_Report = EvaluationRunReport | str | Path
_FindingKey = tuple[CoreDimension, str, tuple[tuple[str, str | int], ...]]


def _invalid_number(value: str) -> None:
    raise ValueError(f"invalid JSON number {value}")


def _cases(source: _Report, side: str) -> dict[str, CaseEvaluationResult]:
    if isinstance(source, EvaluationRunReport):
        report = source
    else:
        path = Path(source)
        try:
            data = json.loads(
                path.read_text(encoding="utf-8"),
                object_pairs_hook=_unique_object,
                parse_constant=_invalid_number,
            )
            # The model supplies a default version when building a new report.
            # A saved report must identify its schema explicitly.
            if not isinstance(data, dict) or "schema_version" not in data:
                raise ValueError("expected a report object with schema_version")
            report = EvaluationRunReport.model_validate(data)
        except OSError as exc:
            raise OSError(f"Could not read {side} report {path}: {exc}") from exc
        except ValueError as exc:
            raise ValueError(f"Invalid {side} report {path}: {exc}") from exc

    cases: dict[str, CaseEvaluationResult] = {}
    for case in report.cases:
        if not case.case_id.strip():
            raise ValueError(f"{side} report has a blank case_id")
        if case.case_id in cases:
            raise ValueError(f"{side} report has duplicate case_id {case.case_id!r}")
        cases[case.case_id] = case
    return cases


def _findings(case: CaseEvaluationResult | None) -> Counter[_FindingKey]:
    counts: Counter[_FindingKey] = Counter()
    if case is None:
        return counts
    for dimension in get_args(CoreDimension):
        result = getattr(case.evaluators, dimension)
        if result is None:
            continue
        for finding in result.findings:
            target = finding.model_dump(
                exclude={"code", "severity", "explanation"}, exclude_none=True
            )
            counts[dimension, finding.code, tuple(sorted(target.items()))] += 1
    return counts


def _references(counts: Counter[_FindingKey]) -> list[FindingReference]:
    return [
        FindingReference(dimension=dimension, code=code, target=dict(target))
        for dimension, code, target in sorted(counts.elements())
    ]


def compare_reports(baseline: _Report, current: _Report) -> ReportComparison:
    """Compare report models or JSON file paths, matching cases by unique case_id.

    Findings match by dimension, code and target fields. Each occurrence
    matches at most once. Validation errors match by their exact text.
    """
    before = _cases(baseline, "baseline")
    after = _cases(current, "current")
    comparisons = []
    for case_id in sorted(before.keys() | after.keys()):
        old, new = before.get(case_id), after.get(case_id)
        old_findings, new_findings = _findings(old), _findings(new)
        old_errors = Counter(old.validation_errors if old else [])
        new_errors = Counter(new.validation_errors if new else [])
        comparisons.append(
            CaseComparison(
                case_id=case_id,
                change="added" if old is None else "removed" if new is None else "matched",
                baseline_status=old.status if old else None,
                current_status=new.status if new else None,
                new_findings=_references(new_findings - old_findings),
                resolved_findings=_references(old_findings - new_findings),
                unchanged_findings=_references(old_findings & new_findings),
                added_validation_errors=sorted((new_errors - old_errors).elements()),
                resolved_validation_errors=sorted((old_errors - new_errors).elements()),
            )
        )
    return ReportComparison(cases=comparisons)
