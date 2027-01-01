import json
import os
import subprocess
import sys
from pathlib import Path

from evalforge.cli import main

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_PATH = ROOT / "benchmarks" / "task_completion" / "weather-chennai-convert-001.json"
TRACE_PATH = ROOT / "tests" / "fixtures" / "weather_trace.json"
MANIFEST_PATH = ROOT / "benchmarks" / "manifest.json"
TRACES_JSONL_PATH = ROOT / "benchmarks" / "traces.jsonl"


def test_cli_validate_commands(capsys) -> None:
    code = main(["validate", "--scenario", str(SCENARIO_PATH), "--trace", str(TRACE_PATH)])
    assert code == 0
    assert "Validation succeeded." in capsys.readouterr().out

    manifest_code = main(["validate", "--manifest", str(MANIFEST_PATH)])
    assert manifest_code == 0
    assert "Validation succeeded." in capsys.readouterr().out

    bad_code = main(
        ["validate", "--scenario", str(SCENARIO_PATH), "--manifest", str(MANIFEST_PATH)]
    )
    assert bad_code == 2
    assert "cannot be combined" in capsys.readouterr().err


def test_validate_standalone_trace_reports_partial_capture(tmp_path: Path, capsys) -> None:
    fixture = TRACE_PATH.with_name("concise_summary_trace.json")
    trace = json.loads(fixture.read_text(encoding="utf-8"))
    trace["capture_status"] = "partial"
    trace["state_instrumentation"] = "unavailable"
    path = tmp_path / "partial.json"
    path.write_text(json.dumps(trace), encoding="utf-8")

    assert main(["validate", "--trace", str(path)]) == 0
    out, err = capsys.readouterr()
    assert f"Warning: [{trace['trace_id']}] partial_capture:" in out
    assert "state_instrumentation_unavailable" not in out
    assert "Validation succeeded." in out
    assert not err


def test_cli_run_json_and_markdown_outputs(tmp_path: Path, capsys) -> None:
    json_out = tmp_path / "report.json"
    code = main(
        [
            "run",
            "--scenario",
            str(SCENARIO_PATH),
            "--trace",
            str(TRACE_PATH),
            "--format",
            "json",
            "--output",
            str(json_out),
            "--evaluated-at",
            "2026-12-25T10:00:00Z",
        ]
    )
    assert code == 0
    payload = json.loads(json_out.read_text(encoding="utf-8"))
    assert payload["summary"]["evaluated_cases"] == 1
    assert payload["evaluated_at"] == "2026-12-25T10:00:00Z"

    md_code = main(
        [
            "run",
            "--benchmarks",
            str(ROOT / "benchmarks"),
            "--traces",
            str(TRACES_JSONL_PATH),
            "--format",
            "markdown",
        ]
    )
    assert md_code == 0
    stdout = capsys.readouterr().out
    assert "# EvalForge Evaluation Report" in stdout
    assert "**Total cases:** 6" in stdout


def test_cli_run_markdown_output_to_file(tmp_path: Path, capsys) -> None:
    md_out = tmp_path / "reports" / "report.md"
    code = main(
        [
            "run",
            "--scenario",
            str(SCENARIO_PATH),
            "--trace",
            str(TRACE_PATH),
            "--format",
            "markdown",
            "--output",
            str(md_out),
            "--evaluated-at",
            "2026-12-25T10:00:00Z",
        ]
    )
    assert code == 0
    out, err = capsys.readouterr()
    assert not out
    assert not err

    content = md_out.read_text(encoding="utf-8")
    assert "# EvalForge Evaluation Report" in content
    assert "- **Evaluated at:** `2026-12-25T10:00:00Z`" in content
    assert "- **Total cases:** 1" in content
    assert "- **Evaluated cases:** 1" in content
    assert "weather-chennai-convert-001" in content


def test_cli_run_exit_codes_for_validation_and_argument_errors(tmp_path: Path, capsys) -> None:
    missing_trace = tmp_path / "missing.json"
    code_validation = main(["run", "--scenario", str(SCENARIO_PATH), "--trace", str(missing_trace)])
    assert code_validation == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["validation_error_cases"] == 1

    code_args = main(["run", "--scenario", str(SCENARIO_PATH)])
    assert code_args == 2
    assert "must be provided together" in capsys.readouterr().err


def test_python_module_entrypoint() -> None:
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    proc = subprocess.run(
        [sys.executable, "-m", "evalforge", "validate", "--manifest", str(MANIFEST_PATH)],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0
    assert "Validation succeeded." in proc.stdout


def test_validate_jsonl_reports_all_bad_lines_and_keeps_later_warnings(tmp_path, capsys) -> None:
    partial = json.loads(TRACE_PATH.read_text(encoding="utf-8"))
    partial["capture_status"] = "partial"
    path = tmp_path / "mixed.jsonl"
    path.write_bytes(b'\n{broken\n  \r\n{"a":1,"a":2}\n\xff\n{}\n' + json.dumps(partial).encode())

    assert main(["validate", "--traces", str(path)]) == 2
    out, err = capsys.readouterr()
    assert "partial_capture" in out and "Validation succeeded" not in out
    prefix = f"Validation error: {path}:"
    lines = [line.removeprefix(prefix) for line in err.splitlines() if line.startswith(prefix)]
    assert [line.split(":", 1)[0] for line in lines] == ["2", "4", "5", "6"]
    assert "duplicate key" in err


def test_validate_jsonl_continues_scenario_checks_after_parse_error(tmp_path, capsys) -> None:
    valid = json.loads(TRACE_PATH.read_text(encoding="utf-8"))
    valid["capture_status"] = "partial"
    unknown = {**valid, "scenario_id": "unknown-scenario"}
    mismatch = {**valid, "task": {**valid["task"], "prompt": "Different prompt"}}
    path = tmp_path / "traces.jsonl"
    path.write_text(
        "bad\n" + "\n".join(json.dumps(t) for t in (unknown, mismatch, valid)), encoding="utf-8"
    )
    args = ["validate", "--benchmarks", str(ROOT / "benchmarks"), "--traces", str(path)]
    assert main(args) == 2
    out, err = capsys.readouterr()
    assert f"{path}:1:" in err
    assert f"{path}:2: no scenario supplied" in err
    assert f"{path}:3: trace task prompt does not match" in err
    assert out.count("partial_capture") == 1


def test_validate_jsonl_empty_lines_and_valid_traces_succeed(tmp_path, capsys) -> None:
    path = tmp_path / "valid.jsonl"
    trace = json.loads(TRACE_PATH.read_text(encoding="utf-8"))
    path.write_text(f"\n  \n{json.dumps(trace)}\n", encoding="utf-8")
    assert main(["validate", "--traces", str(path)]) == 0
    out, err = capsys.readouterr()
    assert "Validation succeeded" in out and not err


def test_cli_compare_json_markdown_and_output_file(tmp_path: Path, capsys) -> None:
    baseline = tmp_path / "baseline.json"
    current = tmp_path / "current.json"
    assert (
        main(
            [
                "run",
                "--scenario",
                str(SCENARIO_PATH),
                "--trace",
                str(TRACE_PATH),
                "--output",
                str(baseline),
            ]
        )
        == 0
    )
    assert (
        main(
            [
                "run",
                "--manifest",
                str(MANIFEST_PATH),
                "--output",
                str(current),
            ]
        )
        == 0
    )

    assert main(["compare", str(baseline), str(current)]) == 0
    out, err = capsys.readouterr()
    assert not err
    payload = json.loads(out)
    assert len(payload["cases"]) == 7
    by_id = {case["case_id"]: case for case in payload["cases"]}
    assert by_id["trace-weather-chennai-0001"]["change"] == "removed"
    assert by_id["weather-chennai-convert-001"]["change"] == "added"

    assert main(["compare", str(baseline), str(current), "--format", "markdown"]) == 0
    out, err = capsys.readouterr()
    assert not err
    assert "# EvalForge Report Comparison" in out
    assert "`weather-chennai-convert-001` (added)" in out

    comparison_out = tmp_path / "reports" / "comparison.json"
    assert (
        main(
            [
                "compare",
                str(baseline),
                str(current),
                "--format",
                "json",
                "--output",
                str(comparison_out),
            ]
        )
        == 0
    )
    out, err = capsys.readouterr()
    assert not out and not err
    assert json.loads(comparison_out.read_text(encoding="utf-8")) == payload


def test_cli_compare_error_handling(tmp_path: Path, capsys) -> None:
    valid_report = tmp_path / "valid.json"
    assert (
        main(
            [
                "run",
                "--scenario",
                str(SCENARIO_PATH),
                "--trace",
                str(TRACE_PATH),
                "--output",
                str(valid_report),
            ]
        )
        == 0
    )

    missing_report = tmp_path / "missing.json"
    assert main(["compare", str(missing_report), str(valid_report)]) == 2
    out, err = capsys.readouterr()
    assert not out
    assert "Error: Could not read baseline report" in err

    invalid_report = tmp_path / "invalid.json"
    invalid_report.write_text("{}", encoding="utf-8")
    assert main(["compare", str(valid_report), str(invalid_report)]) == 2
    out, err = capsys.readouterr()
    assert not out
    assert "Error: Invalid current report" in err
