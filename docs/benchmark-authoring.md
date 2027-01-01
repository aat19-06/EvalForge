# Add a benchmark case

A `BenchmarkScenario` describes a task and the evidence needed to judge it.
A `Trace` records one attempt, including tool calls and the final response.
EvalForge reads that record offline. You do not need to run an agent.

## Start with the weather case

Open the [scenario](../benchmarks/task_completion/weather-chennai-convert-001.json)
and its [trace](../tests/fixtures/weather_trace.json) side by side. The task
asks for the weather in Chennai and a temperature conversion. Both files use
`weather-chennai-convert-001` as their `scenario_id`. The trace has its own
`trace_id`, `trace-weather-chennai-0001`, identifying that particular attempt.

1. Copy a scenario from the dimension you want to evaluate into
   `benchmarks/<dimension>/<scenario-id>.json`. Give it a new scenario ID.
   Update the task and expected evidence together.
2. Save a matching synthetic attempt under `tests/fixtures/`. Give the trace
   a unique trace ID and copy the scenario ID exactly. Remove credentials,
   personal data and private tool responses before saving.
3. Add an entry to the `cases` array in [the manifest](../benchmarks/manifest.json).
   Use a unique case ID. Paths are relative to the manifest directory.
   Here is the existing weather entry for reference.

```json
{
  "case_id": "weather-chennai-convert-001",
  "scenario": "task_completion/weather-chennai-convert-001.json",
  "trace": "../tests/fixtures/weather_trace.json"
}
```

## Check your change

After [setting up the project](../CONTRIBUTING.md), run these commands from
the repository root.

```sh
python -m evalforge validate --manifest benchmarks/manifest.json
python -m evalforge run --manifest benchmarks/manifest.json --format markdown
```

Find the new case in the report and compare the result with the recorded
evidence. If validation fails, check the two `scenario_id` values first.
A matching filename alone cannot pair the records. For unknown fields,
check the [schema guide](schemas.md) and remove unsupported keys. If the
loader cannot find a fixture, check the leading `../` in its manifest path.
