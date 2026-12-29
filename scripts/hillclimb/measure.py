"""Run benchmark commands and read their metric."""

from __future__ import annotations

import json
import re
import subprocess
import time
from typing import TYPE_CHECKING, cast

from .stats import MetricSpec, PerfError

if TYPE_CHECKING:
    import argparse
    from pathlib import Path

    from .evaluate import RunConfig


class BenchmarkRunError(Exception):
    """Raised when a benchmark iteration exits non-zero or fails metric extraction."""


def _extract_regex_metric(combined: str, pattern: str) -> float:
    match = re.search(pattern, combined)
    if not match:
        raise BenchmarkRunError(f"metric regex {pattern!r} did not match output")
    raw_val = match.group(1) if match.lastindex and match.lastindex >= 1 else match.group(0)
    try:
        return float(raw_val)
    except ValueError as exc:
        raise BenchmarkRunError(f"metric regex captured non-numeric value {raw_val!r}") from exc


def _extract_json_metric(stdout: str, key: str) -> float:
    non_empty = [line.strip() for line in stdout.splitlines() if line.strip()]
    if not non_empty:
        raise BenchmarkRunError("benchmark produced no stdout for json-key extraction")
    try:
        parsed: object = json.loads(non_empty[-1])
    except json.JSONDecodeError as exc:
        raise BenchmarkRunError(f"last stdout line is not valid JSON: {exc}") from exc
    if not isinstance(parsed, dict):
        raise BenchmarkRunError("last stdout line is not a JSON object")
    obj = {str(k): v for k, v in cast("dict[object, object]", parsed).items()}
    if key not in obj:
        raise BenchmarkRunError(f"JSON output missing key {key!r}")
    val = obj[key]
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        raise BenchmarkRunError(f"JSON key {key!r} is not numeric")
    return float(val)


def _extract_metric(stdout: str, stderr: str, elapsed: float, spec: MetricSpec) -> float:
    if spec.mode == "wall":
        return elapsed
    if spec.mode == "regex":
        return _extract_regex_metric(f"{stdout}\n{stderr}", spec.regex)
    return _extract_json_metric(stdout, spec.json_key)


def run_single(repo: Path, cmd: str, spec: MetricSpec) -> float:
    start = time.perf_counter()
    proc = subprocess.run(cmd, shell=True, cwd=repo, capture_output=True, text=True, check=False)
    elapsed = time.perf_counter() - start
    if proc.returncode != 0:
        snippet = (proc.stderr.strip() or proc.stdout.strip())[:240]
        raise BenchmarkRunError(f"command exited {proc.returncode}: {snippet}")
    return _extract_metric(proc.stdout, proc.stderr, elapsed, spec)


def measure_series(repo: Path, cmd: str, spec: MetricSpec, runs: int, warmup: int) -> list[float]:
    for _ in range(warmup):
        run_single(repo, cmd, spec)
    return [run_single(repo, cmd, spec) for _ in range(runs)]


def validate_spec(args: argparse.Namespace) -> MetricSpec:
    mode = str(args.metric_mode)
    direction = str(args.direction)
    regex = str(args.metric_regex or "")
    json_key = str(args.metric_key or "")
    if mode == "regex" and not regex:
        raise PerfError("--metric-regex is required when --metric-mode=regex")
    if mode == "json-key" and not json_key:
        raise PerfError("--metric-key is required when --metric-mode=json-key")
    return MetricSpec(str(args.metric_name), mode, direction, regex, json_key)


def validate_counts(runs: int, warmup: int) -> None:
    if runs < 3:
        raise PerfError("--runs must be >= 3 for reliable median/p95 statistics")
    if warmup < 0:
        raise PerfError("--warmup must be >= 0")


def measure_interleaved(cfg: RunConfig, baseline_cmd: str, candidate_cmd: str) -> tuple[list[float], list[float]]:
    for _ in range(cfg.warmup):
        run_single(cfg.repo, baseline_cmd, cfg.spec)
        run_single(cfg.repo, candidate_cmd, cfg.spec)
    base_samples: list[float] = []
    cand_samples: list[float] = []
    for idx in range(cfg.runs):
        if idx % 2 == 0:
            base_samples.append(run_single(cfg.repo, baseline_cmd, cfg.spec))
            cand_samples.append(run_single(cfg.repo, candidate_cmd, cfg.spec))
        else:
            cand_samples.append(run_single(cfg.repo, candidate_cmd, cfg.spec))
            base_samples.append(run_single(cfg.repo, baseline_cmd, cfg.spec))
    return base_samples, cand_samples
