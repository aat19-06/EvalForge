# Failure Recovery

The failure-recovery evaluator deterministically checks retry policy compliance, attempt budget
compliance, and observed retry resolution across recorded execution traces. It is fully offline,
provider-neutral, and does not use an LLM judge or execute tools.

It evaluates only:

- Whether observed retries and terminal stops comply with `error.retryable`.
- Whether total tool-call attempts stay within `execution_policy.max_tool_attempts`.
- Whether retried operations (`attempt >= 2`) resolve to a successful tool result.

It does not evaluate tool selection, argument correctness, state consistency, instruction
adherence, or final response quality.

## Operation grouping and chronology

Tool calls are grouped by `operation_id` and evaluated in sequence order. A `FailedToolResult` is
treated as followed by an observed retry only when the trace sequence establishes:

```text
tool_call(attempt=i).sequence < tool_result(call_i).sequence < tool_call(attempt=i+1).sequence
```

Malformed event ordering (such as a retry placed before the prior result, a result before its call,
or non-contiguous sequence numbers) is rejected during `Trace` validation.

## Metrics

All three metrics are evaluated independently and return `numerator`, `denominator`, and `score`
(`0.0` to `1.0`, or `null` when `denominator == 0`).

### 1. Retry policy compliance

- **Complete traces (`capture_status == "complete"`):** evaluates every `FailedToolResult`:
  - Followed chronologically by a retry: compliant if `error.retryable` is `true`; non-compliant
    if `error.retryable` is `false`.
  - Terminal failure (no subsequent retry): compliant for both `retryable=true` and
    `retryable=false`, because `retryable=true` permits a retry without requiring one.
- **Partial traces (`capture_status == "partial"`):** evaluates only `FailedToolResult` events
  chronologically followed by an observed retry. Terminal failures are excluded because capture may
  have ended before another attempt was recorded.

### 2. Attempt budget compliance

Compares the total `ToolCallEvent` count across the trace against
`scenario.execution_policy.max_tool_attempts`:

- If `total_calls > max_tool_attempts`: `0 / 1` (`0.0`) in both complete and partial traces.
- Else if `capture_status == "complete"`: `1 / 1` (`1.0`).
- Else (`capture_status == "partial"` and `total_calls <= max_tool_attempts`): `0 / 0` (`null`).

### 3. Retry resolution rate

Evaluates retried operations (`attempt >= 2` for an `operation_id`):

- Final attempt has `SuccessfulToolResult`: `1` in numerator and denominator (complete or partial).
- Final attempt has `FailedToolResult`: `0` in numerator, `1` in denominator in a `complete` trace
  (excluded in a `partial` trace because further retries may be uncaptured).
- Final attempt lacks a `ToolResultEvent` in a `partial` trace: excluded.

An `ExpectedError` on the scenario interaction does **not** make an unresolved retry sequence
count as successful recovery.

## Findings

- `retry_after_non_retryable_error` (`error`): an observed retry followed a `FailedToolResult` with
  `retryable=false`.
- `attempt_budget_exceeded` (`error`): total `tool_call` count exceeded `max_tool_attempts`.
- `retry_exhausted_failure` (`error`): in a `complete` trace, a retried operation ended in a
  `FailedToolResult`.
- `unretried_retryable_failure` (`info`): in a `complete` trace, any terminal `FailedToolResult`
  with `retryable=true` (regardless of the operation's total attempt count) was not followed by a
  retry. Does not reduce `retry_policy_compliance`.

## Status

- `completed`: at least one tool call was present in a `complete` trace and all checks were
  evaluable.
- `partially_evaluated`: `capture_status == "partial"` or some checks could not be evaluated.
- `not_evaluated`: no tool calls were present, or trusted `scenario_interaction_id` metadata
  conflicted with the scenario.

## Example

```python
from evalforge import evaluate_failure_recovery, load_benchmark, load_trace

scenario = load_benchmark("benchmarks/task_completion/weather-chennai-convert-001.json")
trace = load_trace("tests/fixtures/weather_trace.json", scenario=scenario)
result = evaluate_failure_recovery(trace, scenario)

print(result.model_dump_json(indent=2))
```

## Worked example: `max_tool_attempts` with a retry

Every `tool_call` event in a trace — including retries — counts toward
`execution_policy.max_tool_attempts`. Because a trace with too many tool calls is still structurally
valid, `Trace.model_validate` accepts it and both evaluators report the overrun as behavioral
findings rather than structural validation errors.

In the runnable example below, `max_tool_attempts` is set to `2` and the trace records three
`tool_call` events (`c1` fails with `retryable=True`, `c2` retries `operation_id="weather"` and
succeeds, and `c3` makes a third call):

```python
from evalforge import (
    evaluate_failure_recovery,
    evaluate_instruction_adherence,
    load_benchmark,
)
from evalforge.schemas import Trace

scenario = load_benchmark("benchmarks/task_completion/weather-chennai-convert-001.json")
scenario = scenario.model_copy(
    update={"execution_policy": scenario.execution_policy.model_copy(update={"max_tool_attempts": 2})}
)

trace = Trace.model_validate({
    "schema_version": "1.0",
    "trace_id": "trace-retry-budget-001",
    "scenario_id": "weather-chennai-convert-001",
    "task": scenario.task.model_dump(),
    "capture_status": "complete",
    "state_instrumentation": "captured",
    "events": [
        {
            "event_id": "e1",
            "sequence": 1,
            "type": "tool_call",
            "data": {
                "call_id": "c1",
                "operation_id": "weather",
                "attempt": 1,
                "scenario_interaction_id": "weather_lookup",
                "tool_name": "weather.lookup",
                "arguments": {"city": "Chennai"},
            },
        },
        {
            "event_id": "e2",
            "sequence": 2,
            "type": "tool_result",
            "data": {
                "call_id": "c1",
                "status": "error",
                "error": {"code": "RATE_LIMITED", "message": "Try again", "retryable": True},
            },
        },
        {
            "event_id": "e3",
            "sequence": 3,
            "type": "tool_call",
            "data": {
                "call_id": "c2",
                "operation_id": "weather",
                "attempt": 2,
                "scenario_interaction_id": "weather_lookup",
                "tool_name": "weather.lookup",
                "arguments": {"city": "Chennai"},
            },
        },
        {
            "event_id": "e4",
            "sequence": 4,
            "type": "tool_result",
            "data": {
                "call_id": "c2",
                "status": "success",
                "result": {"city": "Chennai", "condition": "sunny", "temperature_c": 32},
            },
        },
        {
            "event_id": "e5",
            "sequence": 5,
            "type": "tool_call",
            "data": {
                "call_id": "c3",
                "operation_id": "weather_extra",
                "attempt": 1,
                "tool_name": "weather.lookup",
                "arguments": {"city": "Chennai"},
            },
        },
        {
            "event_id": "e6",
            "sequence": 6,
            "type": "tool_result",
            "data": {
                "call_id": "c3",
                "status": "success",
                "result": {"city": "Chennai", "condition": "sunny", "temperature_c": 32},
            },
        },
    ],
    "final_response": {
        "text": "It is sunny in Chennai at 32 °C, which is 89.6 °F.",
        "data": {"city": "Chennai", "condition": "sunny", "temperature_c": 32, "temperature_f": 89.6},
    },
})

print(evaluate_failure_recovery(trace, scenario).model_dump_json(indent=2))
print(evaluate_instruction_adherence(trace, scenario).model_dump_json(indent=2))
```

Running `evaluate_failure_recovery` reports `attempt_budget_compliance` as `0 / 1` (`0.0`) with an
`attempt_budget_exceeded` error on `c3` (while `retry_policy_compliance` and
`retry_resolution_rate` remain `1.0` because the retry itself was valid and resolved):

```json
{
  "evaluator_name": "failure_recovery",
  "evaluator_version": "1.0",
  "status": "completed",
  "retry_policy_compliance": {
    "numerator": 1,
    "denominator": 1,
    "score": 1.0
  },
  "attempt_budget_compliance": {
    "numerator": 0,
    "denominator": 1,
    "score": 0.0
  },
  "retry_resolution_rate": {
    "numerator": 1,
    "denominator": 1,
    "score": 1.0
  },
  "findings": [
    {
      "code": "attempt_budget_exceeded",
      "severity": "error",
      "operation_id": "weather_extra",
      "call_id": "c3",
      "attempt": 1,
      "interaction_id": null,
      "explanation": "Trace recorded 3 tool call attempts, exceeding max_tool_attempts (2)."
    }
  ],
  "not_evaluated_reasons": []
}
```

Running `evaluate_instruction_adherence` reports `tool_constraint_adherence` as `3 / 4` (`0.75`) with
an `attempt_budget_violation` error on `c3`:

```json
{
  "evaluator_name": "instruction_adherence",
  "evaluator_version": "1.0",
  "status": "partially_evaluated",
  "tool_constraint_adherence": {
    "numerator": 3,
    "denominator": 4,
    "score": 0.75
  },
  "response_constraint_adherence": {
    "numerator": 4,
    "denominator": 4,
    "score": 1.0
  },
  "required_phrase_adherence": {
    "numerator": 2,
    "denominator": 2,
    "score": 1.0
  },
  "findings": [
    {
      "code": "attempt_budget_violation",
      "severity": "error",
      "call_id": "c3",
      "path": null,
      "phrase": null,
      "explanation": "Trace made 3 tool call attempts, exceeding max_tool_attempts (2)."
    },
    {
      "code": "unverifiable_freeform_instructions",
      "severity": "info",
      "call_id": null,
      "path": null,
      "phrase": null,
      "explanation": "Scenario defines 2 free-form natural-language instruction(s) in task.instructions that cannot be semantically verified deterministically."
    }
  ],
  "not_evaluated_reasons": [
    "Free-form natural-language task.instructions cannot be semantically verified deterministically."
  ]
}
```

Both evaluators emit these findings during evaluation (`attempt_budget_exceeded` in Failure Recovery
and `attempt_budget_violation` in Instruction Adherence); `Trace` schema validation only rejects
malformed events or non-contiguous sequence numbers.
