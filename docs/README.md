# EvalForge Documentation

EvalForge evaluates recorded AI agent execution traces against versioned scenarios. It does not
create agents, run live workflows, connect to LLM providers, or provide a web dashboard.

## Architecture and Core Reference

- [Architecture](architecture.md) — Data flow and package responsibilities.
- [Schemas and Validation](schemas.md) — Versioned Pydantic v2 models, loaders, integrity rules,
  deterministic checks, and trace warnings.
- [Runner, Reporting, and CLI](cli-and-runner.md) — Evaluation APIs, JSON and Markdown reports,
  CLI usage, and exit codes.
- [Authoring Benchmark Scenarios](benchmark-authoring.md) — Step-by-step guide to creating,
  registering, and validating benchmark scenarios and traces.
- [Glossary](glossary.md) — Beginner-friendly definitions of core EvalForge terms.

## Six Independent Evaluation Dimensions

1. [Tool Selection Correctness](tool-selection.md)
2. [Tool Argument Correctness](tool-arguments.md)
3. [Failure Recovery](failure-recovery.md)
4. [State Consistency](state-consistency.md)
5. [Instruction Adherence](instruction-adherence.md)
6. [Task Completion](task-completion.md)

Each dimension reports independent evidence and metrics. EvalForge does not combine them into a
single reliability score.

## Contributing

See the [Contributing Guide](../CONTRIBUTING.md) for setup, checks, evaluator work, and benchmark
scenario contributions.
