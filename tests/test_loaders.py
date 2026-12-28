import json
from pathlib import Path

import pytest

from evalforge import (
    iter_traces_jsonl,
    load_benchmark,
    load_trace,
)
from evalforge.schemas import MAX_SCENARIO_BYTES, MAX_TRACE_BYTES

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_PATH = ROOT / "benchmarks" / "task_completion" / "weather-chennai-convert-001.json"
TRACE_PATH = ROOT / "tests" / "fixtures" / "weather_trace.json"


def test_load_trace_with_scenario(tmp_path: Path) -> None:
    scenario = load_benchmark(SCENARIO_PATH)
    trace = load_trace(TRACE_PATH, scenario=scenario)

    assert trace.trace_id == "trace-weather-chennai-0001"


def test_jsonl_loader_yields_traces_and_skips_blank_lines(tmp_path: Path) -> None:
    trace_json = json.dumps(
        json.loads(TRACE_PATH.read_text(encoding="utf-8")),
        separators=(",", ":"),
    )
    jsonl_path = tmp_path / "traces.jsonl"
    jsonl_path.write_text(f"\n{trace_json}\n\n{trace_json}\n", encoding="utf-8")

    traces = list(iter_traces_jsonl(jsonl_path))

    assert [trace.trace_id for trace in traces] == [
        "trace-weather-chennai-0001",
        "trace-weather-chennai-0001",
    ]


def test_jsonl_loader_validates_against_scenario_mapping(tmp_path: Path) -> None:
    scenario = load_benchmark(SCENARIO_PATH)
    trace_json = json.dumps(
        json.loads(TRACE_PATH.read_text(encoding="utf-8")),
        separators=(",", ":"),
    )
    jsonl_path = tmp_path / "traces.jsonl"
    jsonl_path.write_text(trace_json, encoding="utf-8")

    traces = list(
        iter_traces_jsonl(
            jsonl_path,
            scenarios={scenario.scenario_id: scenario},
        )
    )

    assert len(traces) == 1


def test_jsonl_loader_reports_line_number(tmp_path: Path) -> None:
    jsonl_path = tmp_path / "traces.jsonl"
    jsonl_path.write_text('{"schema_version":"1.0"}\n', encoding="utf-8")

    with pytest.raises(ValueError, match=r":1:"):
        list(iter_traces_jsonl(jsonl_path))


def test_jsonl_loader_rejects_unknown_scenario_mapping(tmp_path: Path) -> None:
    trace_json = json.loads(TRACE_PATH.read_text(encoding="utf-8"))
    jsonl_path = tmp_path / "traces.jsonl"
    jsonl_path.write_text(json.dumps(trace_json), encoding="utf-8")

    with pytest.raises(ValueError, match="no scenario supplied"):
        list(iter_traces_jsonl(jsonl_path, scenarios={}))


def test_json_loader_rejects_duplicate_object_keys(tmp_path: Path) -> None:
    duplicate_key_path = tmp_path / "duplicate.json"
    duplicate_key_path.write_text(
        '{"schema_version":"1.0","schema_version":"1.0"}',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="duplicate key"):
        load_benchmark(duplicate_key_path)


def test_jsonl_loader_rejects_duplicate_keys_and_reports_line(tmp_path: Path) -> None:
    jsonl_path = tmp_path / "duplicate.jsonl"
    jsonl_path.write_text(
        '{"schema_version":"1.0","trace_id":"a","trace_id":"b"}\n'
        '{"schema_version":"1.0","task":{"prompt":"T","instructions":[],"prompt":"Again"}}\n',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=r":1:.*duplicate key"):
        list(iter_traces_jsonl(jsonl_path))

    jsonl_path.write_text(
        '{"schema_version":"1.0","trace_id":"a","scenario_id":"s",'
        '"task":{"prompt":"T","instructions":[],"prompt":"Again"}}\n',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match=r":1:.*duplicate key"):
        list(iter_traces_jsonl(jsonl_path))


def test_load_benchmark_rejects_oversized_file(tmp_path: Path) -> None:
    scenario_path = tmp_path / "oversized_scenario.json"
    scenario_path.write_bytes(b" " * (MAX_SCENARIO_BYTES + 1))

    with pytest.raises(ValueError, match=f"{MAX_SCENARIO_BYTES}-byte file limit") as exc_info:
        load_benchmark(scenario_path)

    assert str(scenario_path) in str(exc_info.value)


def test_load_trace_rejects_oversized_file(tmp_path: Path) -> None:
    trace_path = tmp_path / "oversized_trace.json"
    trace_path.write_bytes(b" " * (MAX_TRACE_BYTES + 1))

    with pytest.raises(ValueError, match=f"{MAX_TRACE_BYTES}-byte file limit") as exc_info:
        load_trace(trace_path)

    assert str(trace_path) in str(exc_info.value)


def test_iter_traces_jsonl_rejects_oversized_line_with_line_number(tmp_path: Path) -> None:
    valid_line = json.dumps(
        json.loads(TRACE_PATH.read_text(encoding="utf-8")),
        separators=(",", ":"),
    ).encode("utf-8")
    oversized_line = b"{" + b" " * MAX_TRACE_BYTES + b"}"
    jsonl_path = tmp_path / "oversized_traces.jsonl"
    jsonl_path.write_bytes(valid_line + b"\n" + oversized_line + b"\n")

    with pytest.raises(ValueError, match=f"{MAX_TRACE_BYTES}-byte trace limit") as exc_info:
        list(iter_traces_jsonl(jsonl_path))

    assert f"{jsonl_path}:2" in str(exc_info.value)


def test_json_loader_rejects_invalid_utf8_and_reports_path(tmp_path: Path) -> None:
    json_path = tmp_path / "invalid.json"
    json_path.write_bytes(b'{"schema_version":"1.0","name":"bad-\xff"}')

    with pytest.raises(ValueError, match="not valid UTF-8 JSON") as exc_info:
        load_benchmark(json_path)

    assert str(json_path) in str(exc_info.value)


def test_jsonl_loader_rejects_invalid_utf8_and_reports_path_and_line(
    tmp_path: Path,
) -> None:
    jsonl_path = tmp_path / "invalid.jsonl"
    valid_trace = json.dumps(
        json.loads(TRACE_PATH.read_text(encoding="utf-8")),
        separators=(",", ":"),
    ).encode("utf-8")
    jsonl_path.write_bytes(b"\n" + valid_trace + b"\n" + b'{"name":"bad-\xff"}\n')

    with pytest.raises(ValueError) as exc_info:
        list(iter_traces_jsonl(jsonl_path))

    message = str(exc_info.value)
    assert str(jsonl_path) in message
    assert ":3:" in message
    assert "utf-8" in message.lower()
