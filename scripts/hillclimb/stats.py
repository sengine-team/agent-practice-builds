"""Summarise benchmark samples and compare two summaries."""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Sequence


class PerfError(Exception):
    """Raised on invalid arguments, missing state, or unparseable metrics."""


@dataclass(frozen=True)
class StatSummary:
    count: int
    minimum: float
    median: float
    mean: float
    p95: float
    maximum: float
    stdev: float
    mad: float

    def to_dict(self) -> dict[str, object]:
        return {
            "count": self.count,
            "min": round(self.minimum, 6),
            "median": round(self.median, 6),
            "mean": round(self.mean, 6),
            "p95": round(self.p95, 6),
            "max": round(self.maximum, 6),
            "stdev": round(self.stdev, 6),
            "mad": round(self.mad, 6),
        }


@dataclass(frozen=True)
class MetricSpec:
    name: str
    mode: str
    direction: str
    regex: str = ""
    json_key: str = ""


@dataclass(frozen=True)
class Thresholds:
    min_improvement_pct: float = 2.0
    noise_multiplier: float = 1.0
    max_p95_regression_pct: float = 5.0


@dataclass(frozen=True)
class ComparisonResult:
    won: bool
    reason: str
    delta: float
    p95_delta: float
    improvement_pct: float
    p95_regression_pct: float
    noise_floor: float

    def to_dict(self) -> dict[str, object]:
        return {
            "won": self.won,
            "reason": self.reason,
            "delta": round(self.delta, 6),
            "p95_delta": round(self.p95_delta, 6),
            "improvement_pct": round(self.improvement_pct, 3),
            "p95_regression_pct": round(self.p95_regression_pct, 3),
            "noise_floor": round(self.noise_floor, 6),
        }


def percentile(ordered: Sequence[float], pct: float) -> float:
    if not ordered:
        raise PerfError("cannot compute percentile of empty sample list")
    if len(ordered) == 1:
        return ordered[0]
    pos = (pct / 100.0) * (len(ordered) - 1)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return ordered[lo]
    return ordered[lo] + (ordered[hi] - ordered[lo]) * (pos - lo)


def compute_stats(samples: Sequence[float]) -> StatSummary:
    if not samples:
        raise PerfError("no benchmark samples collected")
    ordered = sorted(samples)
    med = float(statistics.median(ordered))
    mad = float(statistics.median([abs(x - med) for x in ordered]))
    stdev = float(statistics.stdev(ordered)) if len(ordered) >= 2 else 0.0
    return StatSummary(
        count=len(ordered),
        minimum=ordered[0],
        median=med,
        mean=float(statistics.fmean(ordered)),
        p95=percentile(ordered, 95.0),
        maximum=ordered[-1],
        stdev=stdev,
        mad=mad,
    )


def compare_stats(
    baseline: StatSummary,
    candidate: StatSummary,
    direction: str,
    thresholds: Thresholds,
) -> ComparisonResult:
    delta = candidate.median - baseline.median
    p95_delta = candidate.p95 - baseline.p95
    raw_gain = -delta if direction == "lower" else delta
    if baseline.median != 0.0:
        improvement_pct = (raw_gain / abs(baseline.median)) * 100.0
    elif raw_gain > 0.0:
        improvement_pct = 100.0
    elif raw_gain < 0.0:
        improvement_pct = -100.0
    else:
        improvement_pct = 0.0

    p95_worse = p95_delta if direction == "lower" else -p95_delta
    p95_reg_pct = (p95_worse / abs(baseline.p95)) * 100.0 if baseline.p95 != 0.0 else 0.0
    noise_floor = max(baseline.mad, candidate.mad)

    if raw_gain <= 0.0:
        reason = f"median regressed or unchanged ({improvement_pct:+.2f}%)"
        return ComparisonResult(False, reason, delta, p95_delta, improvement_pct, p95_reg_pct, noise_floor)
    if improvement_pct < thresholds.min_improvement_pct:
        reason = f"improvement {improvement_pct:.2f}% below threshold {thresholds.min_improvement_pct:.2f}%"
        return ComparisonResult(False, reason, delta, p95_delta, improvement_pct, p95_reg_pct, noise_floor)
    if thresholds.noise_multiplier > 0.0 and noise_floor > 0.0 and raw_gain <= thresholds.noise_multiplier * noise_floor:
        reason = f"gain {raw_gain:.6f} within noise band {thresholds.noise_multiplier * noise_floor:.6f}"
        return ComparisonResult(False, reason, delta, p95_delta, improvement_pct, p95_reg_pct, noise_floor)
    if p95_reg_pct > thresholds.max_p95_regression_pct:
        reason = f"p95 regressed {p95_reg_pct:.2f}% > max {thresholds.max_p95_regression_pct:.2f}%"
        return ComparisonResult(False, reason, delta, p95_delta, improvement_pct, p95_reg_pct, noise_floor)
    reason = f"median improved {improvement_pct:.2f}% (p95 delta {p95_delta:+.6f})"
    return ComparisonResult(True, reason, delta, p95_delta, improvement_pct, p95_reg_pct, noise_floor)
