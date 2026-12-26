# EvalForge v1.0 Schemas

EvalForge separates a **benchmark scenario** from an **execution trace**:

- A scenario defines the task, available tools, constraints, expected interactions, and
  deterministic outcome checks.
- A trace records one execution: the exact task given to the agent, observed events, and final
  response.

One scenario can be referenced by multiple traces. The scenario is the authoritative source of
expectations. In v1, a trace's prompt and instructions must exactly match its referenced
scenario. A changed scenario should receive a new scenario ID rather than changing the meaning
of existing traces.

The models live in `src/evalforge/schemas.py`; local loaders live in
`src/evalforge/loaders.py`.

## Scenario shape

Each benchmark JSON file has:

- `schema_version`: currently `"1.0"`.
- `scenario_id`: stable unique identifier.
- `category`: the primary dimension used to organize the scenario. It does not exclude other
  applicable dimensions.
- `difficulty`: `beginner`, `intermediate`, or `advanced`.
- `task`: the prompt and instructions supplied to the agent.
- `available_tools`: the authoritative list of allowed tools and their argument schemas.
- `execution_policy.max_tool_attempts`: maximum number of `tool_call` attempts; retries count.
- `expected_tool_interactions`: expected tool names, argument checks, and expected result
  fixtures. These fixtures support deterministic offline scenarios.
- `expected_outcome`: response checks and optional state consistency checks.
- `evaluation_criteria` and `failure_conditions`: human-readable documentation for scenario
  authors and contributors.

There is deliberately no second `allowed_tools` list, `dimensions` list, or tool-call limit.
Tools not in `available_tools` are policy violations. A call to an available tool that does not
match an expected interaction is an unexpected interaction; neither makes the trace structurally
invalid. `max_tool_attempts` counts every `tool_call`, including retries. Exceeding it is a
behavior violation reported as findings by the [failure-recovery](failure-recovery.md) and
[instruction-adherence](instruction-adherence.md) evaluators, not a structural parse error.

The v1 model checks the basic shape of argument schemas (object type, properties, required
names, and boolean `additionalProperties`), but it does not implement a general JSON Schema
validator. Trace argument values are preserved as evaluation input rather than rejected for
disagreeing with an expected argument type.

## Trace shape

A trace includes `schema_version`, `trace_id`, `scenario_id`, `task`, `capture_status`,
`state_instrumentation`, `events`, and `final_response`. Optional metadata may identify an agent
and timestamps; do not include credentials or unnecessary personal data.

Events share an `event_id`, one-based `sequence`, optional timestamp, `type`, and typed `data`:

- `tool_call` records a unique `call_id`, logical `operation_id`, one-based `attempt`,
  `tool_name`, and JSON-object `arguments`. `scenario_interaction_id` is optional trusted
  adapter metadata, not agent-supplied data.
- `tool_result` has the matching `call_id` and either a successful JSON `result` or a structured
  error.
- `state_update` records observable state mutations as JSON Pointer paths and `set`/`delete`
  operations. A change can cite a `source_call_id`; that call must have a prior successful
  result.

Retries reuse an `operation_id`, increment `attempt` by exactly one, and follow a failed result.
They use the same tool; a different tool represents a different operation in v1. Independent
calls use different operation IDs and may complete concurrently. Results correlate by `call_id`,
not by adjacency in the event list.

`capture_status` describes the recording, not task success. A missing result is invalid in a
`complete` trace. In a `partial` trace, it is accepted with a warning and result-dependent
checks lack sufficient evidence. If `state_instrumentation` is `unavailable`, state checks are
not evaluated; EvalForge does not infer hidden state.

## Deterministic response checks

Response checks apply to `final_response`:

- `required_fields` are JSON Pointer paths in structured `final_response.data`. A field must
  exist and be non-null.
- `required_phrases` are literal, case-sensitive substrings in `final_response.text`.
- `numeric_checks` target a structured data path and pass when the absolute difference from the
  expected value is no greater than the non-negative tolerance.
- `required_facts` compare a path in an expected tool interaction's result with a path in
  response data.

JSON Pointers must start with `/`; `~` escapes are limited to `~0` and `~1`. Arbitrary natural
language equivalence and number extraction from prose are not attempted.

## Loading and warnings

Load an individual scenario and trace, checking that the task snapshot matches:

```python
from pathlib import Path

from evalforge import collect_trace_warnings, load_benchmark, load_trace

scenario = load_benchmark(Path("benchmarks/task_completion/weather-chennai-convert-001.json"))
trace = load_trace(
    Path("tests/fixtures/weather_trace.json"),
    scenario=scenario,
)
warnings = collect_trace_warnings(trace, scenario)
```

`load_trace` validates the trace structure. Supplying `scenario` additionally validates its ID,
exact task prompt/instructions, and any trusted scenario-interaction annotations.
`collect_trace_warnings` returns non-fatal capture limitations; structural problems raise
Pydantic `ValidationError` or `ValueError`.

JSONL collections can be streamed locally:

```python
from evalforge import iter_traces_jsonl

for trace in iter_traces_jsonl("traces.jsonl"):
    print(trace.trace_id, trace.scenario_id)
```

Blank lines are ignored. Errors identify the source line. Pass a mapping of scenario IDs to
validated scenarios with `scenarios=...` to validate each trace against its scenario.

## Validation and safety limits

The v1 limits are 1 MiB per scenario, 5 MiB per trace, 10,000 events, 256 KiB per event
payload, and 32 nested JSON levels. Strict models reject unknown fields in schema structures.
Tool arguments and results are preserved as JSON values subject to these limits; the schema does
not coerce a recorded argument such as `42` into `"42"`.

These limits do not make trace data safe to publish. Adapters should redact secrets before
recording arguments, results, metadata, or error messages. Error messages are limited to 4 KiB.
`collect_trace_warnings` flags common sensitive field names and bearer-style values without
echoing their contents. This heuristic is not a guarantee.

## Running tests

```shell
python -m pip install -e ".[dev]"
python -m pytest
ruff check .
mypy
```

Tests use local fixtures and do not call APIs or execute tools.

## Evaluation boundaries

Schema validation establishes data shape and event integrity. The six evaluators assess observable
trace evidence against scenario expectations; they do not establish hidden agent state or reasoning.
State checks cover only state surfaces captured by the trace. Free-form semantic equivalence is not
inferred: response checks use deterministic fields, phrases, numbers, and facts declared by the
scenario. When capture is partial or evidence is missing, the relevant evaluator can report that the
dimension was only partially evaluated or not evaluated.
