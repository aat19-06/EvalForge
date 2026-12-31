# EvalForge Glossary

A beginner-friendly guide to the core concepts used across EvalForge. This glossary is meant to help
first-time contributors understand the project's terminology without needing to read the entire
codebase.

---

## 1. Scenario

A **scenario** (`BenchmarkScenario`) is a defined test case used to evaluate an AI agent. It is
stored as a versioned JSON file under `benchmarks/` and describes the task, available tools,
execution policy, expected tool interactions, and outcome checks.

In EvalForge, scenario expectations are **authoritative**—they define what *should* happen.

**Example:** `benchmarks/task_completion/weather-chennai-convert-001.json` defines a task asking
an agent to look up the weather in Chennai and convert the temperature.

---

## 2. Execution Trace

An **execution trace** (`Trace`) is a recorded sequence of actions and events from a single run of
an AI agent. It captures the task snapshot, ordered events (such as tool calls and tool results),
any recorded state instrumentation, and the agent's final response.

Traces represent **observations** of what actually happened. They are stored as JSON or JSONL
files (for example, `tests/fixtures/weather_trace.json` or `benchmarks/traces.jsonl`).

**Key details:**
- A trace can only be evaluated against a scenario if its scenario ID and task snapshot match.
- Tool calls and tool results are matched by `call_id`; retries share an operation ID and increment
  the attempt number.

---

## 3. Evaluation Run

An **evaluation run** is the process of evaluating one or more recorded traces against their
matching scenarios using `runner.py` (or the `evalforge run` CLI command).

**Example:**
```shell
evalforge run --manifest benchmarks/manifest.json --format markdown
```

During an evaluation run, EvalForge validates inputs, runs all six evaluators independently,
isolates any validation or execution errors per case, and outputs a deterministic JSON or Markdown
report.

---

## 4. Evaluator

An **evaluator** is a component under `src/evalforge/evaluators/` that checks one specific aspect
of an agent's behavior against a scenario and its trace.

Each evaluator runs independently and returns its own `status` (`completed`, `partially_evaluated`,
or `not_evaluated`), independent `{numerator, denominator, score}` metrics, any
`not_evaluated_reasons`, and structured `findings`.

**Example:** `evaluate_tool_selection` (in `src/evalforge/evaluators/tool_selection.py`) checks
whether the agent picked the right tools for the task.

---

## 5. Finding

A **finding** is a structured issue or observation reported by an evaluator when inspecting a
trace against a scenario. Findings explain *why* a metric passed, failed, or could not be fully
evaluated, without relying on hidden state or unrecorded agent reasoning.

**Example:** If a trace omits a required state snapshot or calls a tool with the wrong parameter
value, the relevant evaluator records a finding describing that gap or mismatch.

---

## 6. Evaluation Dimension

An **evaluation dimension** (`CoreDimension`) is one of the six independent aspects of AI agent
behavior that EvalForge evaluates:

1. [Tool Selection Correctness](tool-selection.md)
2. [Tool Argument Correctness](tool-arguments.md)
3. [Failure Recovery](failure-recovery.md)
4. [State Consistency](state-consistency.md)
5. [Instruction Adherence](instruction-adherence.md)
6. [Task Completion](task-completion.md)

Each dimension is reported separately with its own evidence and metrics. EvalForge **never**
combines them into a single composite reliability score.

---

## 7. Validation Error

A **validation error** is an error indicating that input data (a scenario, trace, JSONL stream, or manifest) does not conform to EvalForge's expected structure or rules.
Validation is performed in `schemas.py` and `validation.py`, as well as in `loaders.py` during JSONL loading and in `runner.py` for manifest and run-level checks.

**Example:** A trace whose `scenario_id` or task snapshot does not match its scenario triggers a
validation error rather than being evaluated against the wrong expectations.

You can check inputs ahead of time with:
```shell
evalforge validate --manifest benchmarks/manifest.json
```

---

## 8. Baseline Report

A **baseline report** is an existing JSON evaluation report used as a reference point for
comparison when evaluating new traces or changes (via `src/evalforge/comparison.py`). Comparing a
new evaluation run against a baseline report helps contributors spot regressions or improvements
across each evaluation dimension independently.

---

## Additional Project Terms

- **Manifest** — A JSON index (`benchmarks/manifest.json`) listing scenarios and traces to validate
  or evaluate together.
- **Task Snapshot** — The copy of the task recorded inside a trace, checked against the scenario to
  ensure both refer to the exact same task.
- - **Trace Warning** – A non-fatal issue reported by `collect_trace_warnings()` in `validation.py` during trace validation. Warnings flag capture or data-quality problems that do not invalidate the trace, including missing instrumentation or partial evidence, missing tool results, possible sensitive values, and non-monotonic timestamps.

---

## Related Documentation

- [Documentation Index](README.md)
- [Architecture](architecture.md)
- [Schemas and Validation](schemas.md)
- [Runner, Reporting, and CLI](cli-and-runner.md)
