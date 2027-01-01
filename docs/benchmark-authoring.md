# Authoring Benchmark Scenarios

This guide walks through creating a new benchmark scenario, pairing it with a recorded execution
trace, registering both in the benchmark manifest, and validating the suite locally.

## 1. Scenarios and Traces

EvalForge separates what an agent **should** do from what an agent **actually** did:

- **`BenchmarkScenario`**: defines the task (`prompt` and `instructions`), `available_tools`,
  `execution_policy.max_tool_attempts`, `expected_tool_interactions`, and deterministic
  `expected_outcome` checks. It is the authoritative source of expectations.
- **`Trace`**: records a single execution against a scenario, including the exact `task` snapshot,
  `capture_status`, `state_instrumentation`, ordered `events` (`tool_call`, `tool_result`,
  `state_update`), and `final_response`.

Multiple traces can reference the same `BenchmarkScenario`, allowing you to compare different
agent runs against identical expectations. See [Schemas and Validation](schemas.md) and the
[Glossary](glossary.md) for field-level details.

## 2. Where Files Live

Follow the existing repository layout:

- **Scenario JSON files:** `benchmarks/<dimension>/<scenario-id>.json`
  For example, `benchmarks/task_completion/weather-chennai-convert-001.json`.
  The `<dimension>` directory matches the scenario's primary `category`:
  `tool_selection`, `tool_arguments`, `failure_recovery`, `state_consistency`,
  `instruction_adherence`, or `task_completion`.
- **Trace fixtures:** `tests/fixtures/<name>_trace.json` (for single-trace JSON files referenced by
  tests or `benchmarks/manifest.json`), such as `tests/fixtures/weather_trace.json`.
- **JSONL trace collections:** `benchmarks/traces.jsonl` (one trace JSON object per line) when
  running or validating the full directory against a JSONL stream.

## 3. Matching Scenario IDs and Trace IDs

Every scenario and trace is linked by `scenario_id` (and identified individually by `trace_id`
and `case_id`):

- In the scenario file (for example, `benchmarks/task_completion/weather-chennai-convert-001.json`),
  `scenario_id` is `"weather-chennai-convert-001"`.
- In the trace file (for example, `tests/fixtures/weather_trace.json`), `scenario_id` must match
  the scenario's `scenario_id` (`"weather-chennai-convert-001"`), while `trace_id` uniquely
  identifies that execution (`"trace-weather-chennai-0001"`).
- The trace's `task.prompt` and `task.instructions` must **exactly** match the scenario's `task`.
- If a trace's `tool_call` includes the optional `scenario_interaction_id` field, that ID must
  exist in the scenario's `expected_tool_interactions` and match its `tool_name`.

If you change a scenario's task or expectations, create a new `scenario_id` instead of mutating
an existing scenario referenced by older traces.

## 4. Registering in `benchmarks/manifest.json`

Add an entry to the `cases` array in `benchmarks/manifest.json`:

```json
{
  "case_id": "weather-chennai-convert-001",
  "scenario": "task_completion/weather-chennai-convert-001.json",
  "trace": "../tests/fixtures/weather_trace.json"
}
```

- `case_id`: unique identifier for the case in the manifest and generated reports.
- `scenario`: path to the scenario JSON relative to `benchmarks/` (the manifest's directory).
- `trace`: path to the trace JSON relative to `benchmarks/`.

If you also maintain a JSONL trace stream, append the corresponding trace JSON line to
`benchmarks/traces.jsonl`.

## 5. Validating and Running Locally

Validate the manifest and all referenced scenarios and traces:

```shell
python -m evalforge validate --manifest benchmarks/manifest.json
```

You can also validate a standalone scenario or the `benchmarks/` directory with `traces.jsonl`:

```shell
python -m evalforge validate --scenario benchmarks/task_completion/weather-chennai-convert-001.json
python -m evalforge validate --benchmarks benchmarks --traces benchmarks/traces.jsonl
```

Run the benchmark suite and inspect the report:

```shell
python -m evalforge run --manifest benchmarks/manifest.json --format markdown
python -m evalforge run --scenario benchmarks/task_completion/weather-chennai-convert-001.json --trace tests/fixtures/weather_trace.json
```

Before opening a pull request, run the repository test and check suite:

```shell
pytest -p no:cacheprovider -q
ruff check .
ruff format --check .
mypy --no-incremental
```

See [Runner, Reporting, and CLI](cli-and-runner.md) for all CLI flags and exit codes.

## 6. Common Mistakes

- **Mismatched IDs or task snapshots:** A trace whose `scenario_id`, `task.prompt`, or
  `task.instructions` differs from the referenced scenario fails validation.
- **Duplicate IDs:** Reusing a `scenario_id` across two files in `benchmarks/` or reusing a
  `case_id` in `benchmarks/manifest.json` is rejected.
- **Unsupported or extra fields:** EvalForge schemas use strict Pydantic models (`extra="forbid"`).
  Adding undocumented fields (such as an extra `allowed_tools` list or custom top-level keys)
  causes a `ValidationError`.
- **Unresolved `tool_call` in a `complete` trace:** Every `tool_call` in a trace with
  `"capture_status": "complete"` must have a matching `tool_result` with the same `call_id`.
- **Sensitive trace data:** Never commit real credentials, API tokens, or unnecessary personal
  information in trace fixtures. Use synthetic or redacted values; `collect_trace_warnings`
  flags common secret field names and bearer-style tokens as warnings.
