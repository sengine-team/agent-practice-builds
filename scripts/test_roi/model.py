"""Data models and aggregation helpers for test ROI timing and triage."""

from __future__ import annotations

import dataclasses
import json
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from pathlib import Path

TIMING_SCHEMA = "test-roi-timing/v1"


@dataclasses.dataclass(frozen=True)
class TestTiming:
    file: str
    name: str
    duration_s: float
    outcome: str = "passed"
    setup_s: float = 0.0
    call_s: float | None = None
    teardown_s: float = 0.0


@dataclasses.dataclass(frozen=True)
class FileTiming:
    file: str
    test_count: int
    total_s: float
    max_s: float
    p95_s: float


@dataclasses.dataclass(frozen=True)
class TimingReport:
    runner: str
    total_seconds: float
    tests: list[TestTiming]
    by_file: list[FileTiming]
    schema: str = TIMING_SCHEMA

    def to_dict(self) -> dict[str, object]:
        return {
            "schema": self.schema,
            "runner": self.runner,
            "total_seconds": round(self.total_seconds, 6),
            "tests": [dataclasses.asdict(t) for t in self.tests],
            "by_file": [dataclasses.asdict(f) for f in self.by_file],
        }


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * pct)))
    return ordered[idx]


def aggregate_by_file(tests: list[TestTiming]) -> list[FileTiming]:
    grouped: dict[str, list[float]] = {}
    for item in tests:
        grouped.setdefault(item.file, []).append(item.duration_s)
    rows = [
        FileTiming(
            file=path,
            test_count=len(durs),
            total_s=round(sum(durs), 6),
            max_s=round(max(durs), 6),
            p95_s=round(percentile(durs, 0.95), 6),
        )
        for path, durs in grouped.items()
    ]
    rows.sort(key=lambda r: (-r.total_s, r.file))
    return rows


def build_timing_report(runner: str, tests: list[TestTiming]) -> TimingReport:
    ordered = sorted(tests, key=lambda t: (-t.duration_s, t.file, t.name))
    by_file = aggregate_by_file(ordered)
    return TimingReport(runner=runner, total_seconds=round(sum(t.duration_s for t in ordered), 6), tests=ordered, by_file=by_file)


def load_json_object(path: Path) -> dict[str, object]:
    data: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"expected JSON object in {path}")
    return cast("dict[str, object]", data)
