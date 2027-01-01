# Runner, Reporting, CLI, and Offline Benchmarks

EvalForge provides a deterministic, offline multi-dimension runner, JSON/Markdown report
formatters, a standard-library CLI, and an offline benchmark suite covering all six dimensions.

## Python Runner API

- `evaluate_trace(trace, scenario, *, case_id=None, evaluated_at=None)`: evaluates one
  in-memory trace/scenario pair across all six dimensions independently.
- `evaluate_cases(cases, *, evaluated_at=None)`: evaluates a sequence of `TraceScenarioPair` or
  `(Trace, BenchmarkScenario)` pairs in deterministic input order.
- `evaluate_files(scenario_path, trace_path, *, case_id=None, evaluated_at=None)`: loads and
  evaluates one scenario JSON file and one trace JSON file.
- `evaluate_jsonl(scenarios, traces_jsonl_path, *, evaluated_at=None)`: streams a JSONL trace
  file line-by-line against a `scenario_id -> BenchmarkScenario` mapping.
- `evaluate_manifest(manifest_path, *, evaluated_at=None)`: evaluates all cases declared in a
  `BenchmarkManifest` JSON file.

## Report Formatting

- `format_report_json(report)`: deterministic JSON serialization with `allow_nan=False`.
- `format_report_markdown(report)`: deterministic Markdown report listing all six dimensions
  independently without a composite reliability score.

## Compare saved reports

Use `compare_reports` with two report objects or paths to JSON files written by
`evalforge run --format json`. The baseline comes first. Comparing reports reads
only the supplied inputs and never runs evaluators or tools.

```python
from pathlib import Path

from evalforge import compare_reports, format_comparison_json, format_comparison_markdown

changes = compare_reports("baseline.json", "current.json")
Path("changes.json").write_text(format_comparison_json(changes), encoding="utf-8")
print(format_comparison_markdown(changes))
```

Each entry in `changes.cases` has a unique `case_id`, a `change` of `added`, `removed`
or `matched`, and the baseline and current statuses. A missing side has a null
status. Check these statuses when interpreting a resolved finding. It means the
finding is absent from the current report, which can also happen when a case
was removed or failed validation.

Within a case, findings match by dimension, code and all populated target
fields, including IDs, attempt number, paths and phrase. Changes to severity or
explanation alone leave the finding unchanged. Each occurrence matches once,
so two identical findings becoming one produce one unchanged and one resolved
reference. Validation errors match by exact message with the same counting rule.

Results are sorted by case ID and finding identity. Files must declare a supported
`schema_version`. Malformed reports and blank or duplicate case IDs raise
`ValueError`. Unreadable files raise `OSError`.

## CLI Usage

```shell
evalforge validate --manifest benchmarks/manifest.json
evalforge validate --benchmarks benchmarks --traces benchmarks/traces.jsonl
evalforge run --manifest benchmarks/manifest.json --format markdown
evalforge run --benchmarks benchmarks --traces benchmarks/traces.jsonl --format json --output report.json
evalforge run --scenario benchmarks/task_completion/weather-chennai-convert-001.json --trace tests/fixtures/weather_trace.json
evalforge compare baseline.json current.json
evalforge compare baseline.json current.json --format markdown
evalforge compare baseline.json current.json --format json --output comparison.json
```

You can also invoke the CLI via `python -m evalforge`.

`validate --traces` checks every nonblank line. Each invalid trace is reported on stderr
with its file path and one-based line number. With `--benchmarks`, validation also checks
each trace against its scenario. Warnings from valid traces still appear on stdout even
if other lines fail. The Python iterator `iter_traces_jsonl` still stops at the first error.

Exit codes:
- `0`: validation succeeded, comparison succeeded, or all run cases have `status == "evaluated"`.
- `1`: `run` completed with one or more `validation_error` or `execution_error` cases.
- `2`: invalid CLI arguments, unreadable files, or validation errors (including invalid JSONL lines).
