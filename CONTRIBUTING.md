# Contributing to EvalForge

Thank you for your interest in contributing to EvalForge, an open-source framework for evaluating
AI agent reliability from recorded execution traces.

## Scope and Design Principles

- Keep the core offline and deterministic. Evaluators, loaders, runner, and CLI must not make
  provider calls or execute tools.
- Keep the six dimensions independent; do not introduce a composite reliability score.
- Do not infer positive matches or recovery links from tool names or event order when trusted
  metadata is absent.
- Preserve strict scenario and trace validation and the documented mismatch behavior.

## Development Setup

Python 3.11 or newer is required.

    git clone https://github.com/aat19-06/EvalForge.git
    cd EvalForge
    python -m pip install -e ".[dev]"

## First Contribution

1. Find an open issue labeled [`good first issue`](https://github.com/aat19-06/EvalForge/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22). Issue [#17](https://github.com/aat19-06/EvalForge/issues/17) is an example; check that it is still open and available before starting.
2. Fork `aat19-06/EvalForge` on GitHub. Clone your fork and add the original repository as `upstream`:

       git clone https://github.com/YOUR-USERNAME/EvalForge.git
       cd EvalForge
       git remote add upstream https://github.com/aat19-06/EvalForge.git

3. Sync your local `main` with upstream, then create a focused branch:

       git fetch upstream
       git switch main
       git merge --ff-only upstream/main
       git switch -c docs/my-contribution

4. Make the change described by the issue. Add deterministic offline tests for behavior changes, then run the verification commands below.
5. Push your branch and open a pull request against `main` in `aat19-06/EvalForge`:

       git push -u origin docs/my-contribution

   Use the repository's pull request template and reference the related issue in the PR description, for example `Closes #17`. Replace the example branch name and issue number with yours.

## Verification

Run the same checks used by GitHub Actions CI:

    pytest -p no:cacheprovider -q
    ruff check .
    ruff format --check .
    mypy --no-incremental

## Improving Evaluators

Each evaluator lives in src/evalforge/evaluators/ and has a specification under docs/. Keep inputs
strictly typed (Trace, BenchmarkScenario) and return the dimension's strict result model with an
independent status, metrics, structured findings, and reasons when evidence is insufficient. A
zero denominator must remain a null score. See docs/README.md for dimension references.

## Adding Scenarios and Traces

See the [Benchmark Authoring Guide](docs/benchmark-authoring.md) for a step-by-step walkthrough.

- Put scenario JSON files under benchmarks/<dimension>/<scenario-id>.json.
- Put trace fixtures under tests/fixtures/ or add JSONL records to benchmarks/traces.jsonl.
- Register scenario and trace pairs in benchmarks/manifest.json.
- Check additions locally with:

    python -m evalforge validate --manifest benchmarks/manifest.json
    python -m evalforge run --manifest benchmarks/manifest.json --format markdown

Use synthetic or appropriately redacted data. Do not commit credentials or unnecessary personal
information in traces.

## Pull Request Workflow

1. Follow the First Contribution steps to create a focused branch from the current upstream `main`.
2. Include deterministic offline tests for behavior changes.
3. Run the verification commands above.
4. Update the README or relevant documentation when behavior, schemas, or CLI flags change.
5. Open a pull request against `main` using the repository template and reference the related issue.
