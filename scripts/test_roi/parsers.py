"""Parsers for JUnit XML, pytest-json-report, Vitest/Jest JSON, cargo test, and Bats timing outputs."""

from __future__ import annotations

import json
import re
import xml.etree.ElementTree as ET
from typing import TYPE_CHECKING, cast

from .model import TIMING_SCHEMA, TestTiming, TimingReport, build_timing_report

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

CARGO_TIME_RE = re.compile(r"^test\s+(\S+)\s+\.\.\.\s+(\w+)(?:\s+<([0-9.]+)s>)?")
BATS_TIME_RE = re.compile(r"^(ok|not ok)\s+\d+\s+(.+?)\s+in\s+(\d+(?:\.\d+)?)\s*(ms|s)\s*$", re.MULTILINE)


def _as_float(value: object, default: float = 0.0) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value)
        except ValueError:
            return default
    return default


def _normalize_file(raw: str) -> str:
    return raw.replace("\\", "/").lstrip("./") or "<unknown>"


def parse_junit_xml(text: str, runner: str = "junit") -> TimingReport:
    root = ET.fromstring(text)
    tests: list[TestTiming] = []
    for case in root.iter("testcase"):
        name = case.attrib.get("name", "<unnamed>")
        classname = case.attrib.get("classname", "")
        raw_file = case.attrib.get("file") or (classname.replace(".", "/") + ".py" if classname else "<unknown>")
        duration = _as_float(case.attrib.get("time"))
        outcome = "passed"
        if case.find("failure") is not None or case.find("error") is not None:
            outcome = "failed"
        elif case.find("skipped") is not None:
            outcome = "skipped"
        tests.append(TestTiming(file=_normalize_file(raw_file), name=name, duration_s=round(duration, 6), outcome=outcome, call_s=round(duration, 6)))
    return build_timing_report(runner, tests)


def _stage_duration(entry: Mapping[str, object], stage: str) -> float:
    block = entry.get(stage)
    return _as_float(cast("Mapping[str, object]", block).get("duration")) if isinstance(block, dict) else 0.0


def _dict_rows(value: object) -> list[Mapping[str, object]]:
    if not isinstance(value, list):
        return []
    return [cast("Mapping[str, object]", item) for item in cast("list[object]", value) if isinstance(item, dict)]


def parse_pytest_json(data: Mapping[str, object]) -> TimingReport:
    tests: list[TestTiming] = []
    for row in _dict_rows(data.get("tests")):
        nodeid = str(row.get("nodeid", "<unknown>"))
        file_part, _, name_part = nodeid.partition("::")
        setup_s, call_s, teardown_s = _stage_duration(row, "setup"), _stage_duration(row, "call"), _stage_duration(row, "teardown")
        total = _as_float(row.get("duration"), setup_s + call_s + teardown_s)
        tests.append(TestTiming(file=_normalize_file(file_part), name=name_part or nodeid, duration_s=round(total, 6), outcome=str(row.get("outcome", "passed")), setup_s=round(setup_s, 6), call_s=round(call_s, 6), teardown_s=round(teardown_s, 6)))
    return build_timing_report("pytest", tests)


def parse_vitest_json(data: Mapping[str, object], runner: str = "vitest") -> TimingReport:
    tests: list[TestTiming] = []
    for suite_map in _dict_rows(data.get("testResults")):
        file_name = _normalize_file(str(suite_map.get("name", "<unknown>")))
        for cmap in _dict_rows(suite_map.get("assertionResults")):
            dur_s = _as_float(cmap.get("duration")) / 1000.0
            tests.append(TestTiming(file=file_name, name=str(cmap.get("fullName") or cmap.get("title") or "<unnamed>"), duration_s=round(dur_s, 6), outcome=str(cmap.get("status", "passed")), call_s=round(dur_s, 6)))
    return build_timing_report(runner, tests)


def _cargo_test_timing(name: str, status: str, dur: float) -> TestTiming:
    mod = name.split("::", 1)[0] if "::" in name else "crate"
    return TestTiming(file=mod, name=name, duration_s=round(dur, 6), outcome="passed" if status == "ok" else status, call_s=round(dur, 6))


def parse_cargo_output(text: str) -> TimingReport:
    tests: list[TestTiming] = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("{"):
            try:
                event = cast("Mapping[str, object]", json.loads(stripped))
            except json.JSONDecodeError:
                continue
            if event.get("type") == "test" and event.get("event") in {"ok", "failed", "ignored"}:
                tests.append(_cargo_test_timing(str(event.get("name", "<unnamed>")), str(event.get("event")), _as_float(event.get("exec_time"))))
        elif match := CARGO_TIME_RE.match(stripped):
            tests.append(_cargo_test_timing(match.group(1), match.group(2), _as_float(match.group(3))))
    return build_timing_report("cargo", tests)


def parse_bats_output(text: str, default_file: str = "tests.bats") -> TimingReport:
    tests: list[TestTiming] = []
    for line in text.splitlines():
        if match := BATS_TIME_RE.match(line.strip()):
            status, name, amount, unit = match.group(1), match.group(2), float(match.group(3)), match.group(4)
            dur = amount / 1000.0 if unit == "ms" else amount
            tests.append(TestTiming(file=default_file, name=name, duration_s=round(dur, 6), outcome="passed" if status == "ok" else "failed", call_s=round(dur, 6)))
    return build_timing_report("bats", tests)


def _parse_existing_timing_json(data: Mapping[str, object]) -> TimingReport:
    tests = [
        TestTiming(file=_normalize_file(str(row.get("file", "<unknown>"))), name=str(row.get("name", "<unnamed>")), duration_s=_as_float(row.get("duration_s")), outcome=str(row.get("outcome", "passed")), setup_s=_as_float(row.get("setup_s")), call_s=_as_float(row.get("call_s")) if row.get("call_s") is not None else None, teardown_s=_as_float(row.get("teardown_s")))
        for row in _dict_rows(data.get("tests"))
    ]
    return build_timing_report(str(data.get("runner", "custom")), tests)


def parse_report_file(path: Path, fmt: str = "auto") -> TimingReport:
    text = path.read_text(encoding="utf-8", errors="replace")
    stripped = text.lstrip()
    if fmt == "junit" or (fmt == "auto" and stripped.startswith("<")):
        return parse_junit_xml(text)
    if fmt in {"pytest-json", "vitest", "jest"} or (fmt == "auto" and stripped.startswith("{")):
        data = cast("Mapping[str, object]", json.loads(text))
        if data.get("schema") == TIMING_SCHEMA:
            return _parse_existing_timing_json(data)
        if fmt == "vitest" or fmt == "jest" or "testResults" in data:
            return parse_vitest_json(data, runner=fmt if fmt in {"vitest", "jest"} else "vitest")
        return parse_pytest_json(data)
    if fmt == "bats" or (fmt == "auto" and BATS_TIME_RE.search(text)):
        return parse_bats_output(text, default_file=path.name)
    return parse_cargo_output(text)
