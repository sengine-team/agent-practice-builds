#!/usr/bin/env python3
"""Deterministic statistical benchmark runner and git auto-revert harness for perf-hillclimb."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

VALID_DIRECTIONS = frozenset({"lower", "higher"})
VALID_MODES = frozenset({"wall", "regex", "json-key"})


class PerfError(Exception):
    """Raised on invalid arguments, missing state, or unparseable metrics."""


class BenchmarkRunError(Exception):
    """Raised when a benchmark iteration exits non-zero or fails metric extraction."""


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


def _json_dict(raw: object, label: str) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise PerfError(f"{label} must be a JSON object")
    return {str(k): v for k, v in cast("dict[object, object]", raw).items()}


def _json_list(raw: object) -> list[object]:
    if not isinstance(raw, list):
        return []
    return list(cast("list[object]", raw))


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


def _git_output(repo: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "core.quotepath=off", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def resolve_state_path(repo: Path, override: str | None) -> Path:
    if override:
        return Path(override).resolve()
    proc = _git_output(repo, ["rev-parse", "--git-path", "perf-hillclimb/state.json"])
    if proc.returncode != 0:
        raise PerfError("not a git repository and no --state-file supplied")
    raw = Path(proc.stdout.strip())
    return raw if raw.is_absolute() else (repo / raw).resolve()


def revert_tracked_changes(repo: Path, paths: Sequence[str]) -> list[str]:
    if paths:
        targets = list(paths)
    else:
        diff = _git_output(repo, ["diff", "--name-only", "HEAD"])
        if diff.returncode != 0:
            raise PerfError(f"git diff failed during auto-revert: {diff.stderr.strip()}")
        targets = [line.strip() for line in diff.stdout.splitlines() if line.strip()]
    if not targets:
        return []
    checkout = _git_output(repo, ["checkout", "HEAD", "--", *targets])
    if checkout.returncode != 0:
        raise PerfError(f"git checkout failed during auto-revert: {checkout.stderr.strip()}")
    return targets


def _write_json_atomic(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".perf-state-", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        tmp_path.replace(path)
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        raise PerfError(f"cannot save state file {path}: {exc}") from exc


def _read_state(path: Path) -> dict[str, object]:
    if not path.is_file():
        raise PerfError(f"no baseline state at {path}; run 'baseline' first")
    try:
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PerfError(f"cannot read state file {path}: {exc}") from exc
    return _json_dict(loaded, f"state file {path}")


def _stats_from_dict(raw: object) -> StatSummary:
    obj = _json_dict(raw, "stats object")
    def num(key: str) -> float:
        val = obj.get(key)
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise PerfError(f"invalid numeric field {key!r} in stats")
        return float(val)
    count_val = obj.get("count")
    if isinstance(count_val, bool) or not isinstance(count_val, int):
        raise PerfError("invalid count in stats")
    return StatSummary(count_val, num("min"), num("median"), num("mean"), num("p95"), num("max"), num("stdev"), num("mad"))


def _validate_spec(args: argparse.Namespace) -> MetricSpec:
    mode = str(args.metric_mode)
    direction = str(args.direction)
    regex = str(args.metric_regex or "")
    json_key = str(args.metric_key or "")
    if mode == "regex" and not regex:
        raise PerfError("--metric-regex is required when --metric-mode=regex")
    if mode == "json-key" and not json_key:
        raise PerfError("--metric-key is required when --metric-mode=json-key")
    return MetricSpec(str(args.metric_name), mode, direction, regex, json_key)


def _validate_counts(runs: int, warmup: int) -> None:
    if runs < 3:
        raise PerfError("--runs must be >= 3 for reliable median/p95 statistics")
    if warmup < 0:
        raise PerfError("--warmup must be >= 0")


def cmd_baseline(args: argparse.Namespace) -> int:
    _validate_counts(args.runs, args.warmup)
    spec = _validate_spec(args)
    repo = Path(args.repo).resolve()
    state_path = resolve_state_path(repo, args.state_file)
    try:
        samples = measure_series(repo, args.cmd, spec, args.runs, args.warmup)
    except BenchmarkRunError as exc:
        print(f"error: baseline benchmark failed: {exc}", file=sys.stderr)
        return 1
    stats = compute_stats(samples)
    head_proc = _git_output(repo, ["rev-parse", "HEAD"])
    head_sha = head_proc.stdout.strip() if head_proc.returncode == 0 else ""

    state: dict[str, object] = {
        "command": args.cmd,
        "runs": args.runs,
        "warmup": args.warmup,
        "metric": {"name": spec.name, "mode": spec.mode, "direction": spec.direction, "regex": spec.regex, "json_key": spec.json_key},
        "git_head": head_sha,
        "initial_baseline": stats.to_dict(),
        "current_baseline": stats.to_dict(),
        "baseline_samples": [round(s, 6) for s in samples],
        "history": [],
    }
    _write_json_atomic(state_path, state)
    output: dict[str, object] = {"status": "baseline_recorded", "state_file": state_path.as_posix(), "metric": spec.name, "stats": stats.to_dict()}
    if args.json:
        print(json.dumps(output, indent=2))
    else:
        print(f"Baseline ({spec.name}, n={stats.count}): median={stats.median:.6f} p95={stats.p95:.6f} mad={stats.mad:.6f} (state: {state_path.as_posix()})")
    return 0


def _spec_from_state(state: dict[str, object]) -> MetricSpec:
    m = _json_dict(state.get("metric"), "metric specification")
    return MetricSpec(
        name=str(m.get("name", "wall_seconds")),
        mode=str(m.get("mode", "wall")),
        direction=str(m.get("direction", "lower")),
        regex=str(m.get("regex", "")),
        json_key=str(m.get("json_key", "")),
    )


def _int_field(obj: dict[str, object], key: str, default: int) -> int:
    val = obj.get(key, default)
    if isinstance(val, bool) or not isinstance(val, int):
        raise PerfError(f"invalid integer field {key!r} in state file")
    return val


@dataclass(frozen=True)
class RunConfig:
    repo: Path
    spec: MetricSpec
    runs: int
    warmup: int


def _run_check_gate(repo: Path, check_cmd: str | None) -> str:
    if not check_cmd:
        return ""
    chk = subprocess.run(check_cmd, shell=True, cwd=repo, capture_output=True, text=True, check=False)
    return "" if chk.returncode == 0 else f"check command exited {chk.returncode}"


def _evaluate_candidate(
    cfg: RunConfig,
    cmd: str,
    baseline: StatSummary,
    thresholds: Thresholds,
) -> tuple[StatSummary | None, ComparisonResult | None, str]:
    try:
        samples = measure_series(cfg.repo, cmd, cfg.spec, cfg.runs, cfg.warmup)
        candidate = compute_stats(samples)
        return candidate, compare_stats(baseline, candidate, cfg.spec.direction, thresholds), ""
    except BenchmarkRunError as exc:
        return None, None, f"benchmark failed: {exc}"


@dataclass(frozen=True)
class EvalOutcome:
    hypothesis: str
    decision: str
    won: bool
    reason: str
    baseline: StatSummary
    candidate: StatSummary | None
    comparison: ComparisonResult | None
    reverted_files: list[str]

    def to_history_entry(self) -> dict[str, object]:
        return {
            "hypothesis": self.hypothesis,
            "decision": self.decision,
            "reason": self.reason,
            "baseline_median": round(self.baseline.median, 6),
            "candidate_median": round(self.candidate.median, 6) if self.candidate else None,
            "candidate_p95": round(self.candidate.p95, 6) if self.candidate else None,
            "delta": round(self.comparison.delta, 6) if self.comparison else None,
            "improvement_pct": round(self.comparison.improvement_pct, 3) if self.comparison else None,
            "reverted_files": self.reverted_files,
        }

    def to_result_payload(self) -> dict[str, object]:
        return {
            "decision": self.decision,
            "won": self.won,
            "hypothesis": self.hypothesis,
            "reason": self.reason,
            "baseline": self.baseline.to_dict(),
            "candidate": self.candidate.to_dict() if self.candidate else None,
            "comparison": self.comparison.to_dict() if self.comparison else None,
            "reverted_files": self.reverted_files,
        }

    def to_text(self) -> str:
        cand_med = f"{self.candidate.median:.6f}" if self.candidate else "n/a"
        cand_p95 = f"{self.candidate.p95:.6f}" if self.candidate else "n/a"
        rev_note = f" | reverted: {', '.join(self.reverted_files)}" if self.reverted_files else ""
        return f"Decision: {self.decision} | baseline={self.baseline.median:.6f} candidate={cand_med} (p95={cand_p95}) | {self.reason}{rev_note}"


def _persist_eval(state_path: Path, state: dict[str, object], outcome: EvalOutcome, promote: bool) -> None:
    history = _json_list(state.get("history", []))
    history.append(outcome.to_history_entry())
    state["history"] = history
    if promote and outcome.candidate is not None:
        state["current_baseline"] = outcome.candidate.to_dict()
    _write_json_atomic(state_path, state)


def _decide_outcome(
    args: argparse.Namespace,
    repo: Path,
    baseline: StatSummary,
    eval_result: tuple[StatSummary | None, ComparisonResult | None, str],
) -> EvalOutcome:
    candidate, comparison, failure_reason = eval_result
    won = bool(not failure_reason and comparison is not None and comparison.won)
    reason = comparison.reason if comparison is not None else failure_reason
    reverted_files = [] if (won or args.no_revert) else revert_tracked_changes(repo, args.revert_path)
    decision = "kept" if won else ("rejected_no_revert" if args.no_revert else "reverted")
    return EvalOutcome(args.hypothesis, decision, won, reason, baseline, candidate, comparison, reverted_files)


def cmd_evaluate(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    state_path = resolve_state_path(repo, args.state_file)
    state = _read_state(state_path)
    spec = _spec_from_state(state)
    cmd = str(args.cmd or state.get("command", ""))
    runs = args.runs if args.runs is not None else _int_field(state, "runs", 5)
    warmup = args.warmup if args.warmup is not None else _int_field(state, "warmup", 1)
    _validate_counts(runs, warmup)
    baseline = _stats_from_dict(state.get("current_baseline"))
    thresholds = Thresholds(args.min_improvement_pct, args.noise_multiplier, args.max_p95_regression_pct)

    failure_reason = _run_check_gate(repo, args.check_cmd)
    if failure_reason:
        eval_result: tuple[StatSummary | None, ComparisonResult | None, str] = (None, None, failure_reason)
    else:
        cfg = RunConfig(repo, spec, runs, warmup)
        eval_result = _evaluate_candidate(cfg, cmd, baseline, thresholds)

    outcome = _decide_outcome(args, repo, baseline, eval_result)
    _persist_eval(state_path, state, outcome, promote=bool(outcome.won and not args.no_promote))
    print(json.dumps(outcome.to_result_payload(), indent=2) if args.json else outcome.to_text())
    return 0 if outcome.won else 1


def _measure_interleaved(cfg: RunConfig, baseline_cmd: str, candidate_cmd: str) -> tuple[list[float], list[float]]:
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


def cmd_compare(args: argparse.Namespace) -> int:
    _validate_counts(args.runs, args.warmup)
    spec = _validate_spec(args)
    repo = Path(args.repo).resolve()
    thresholds = Thresholds(args.min_improvement_pct, args.noise_multiplier, args.max_p95_regression_pct)
    cfg = RunConfig(repo, spec, args.runs, args.warmup)
    try:
        if args.interleave:
            base_samples, cand_samples = _measure_interleaved(cfg, args.baseline_cmd, args.candidate_cmd)
        else:
            base_samples = measure_series(repo, args.baseline_cmd, spec, args.runs, args.warmup)
            cand_samples = measure_series(repo, args.candidate_cmd, spec, args.runs, args.warmup)
    except BenchmarkRunError as exc:
        print(f"error: compare benchmark failed: {exc}", file=sys.stderr)
        return 1

    base_stats = compute_stats(base_samples)
    cand_stats = compute_stats(cand_samples)
    comp = compare_stats(base_stats, cand_stats, spec.direction, thresholds)
    payload: dict[str, object] = {
        "metric": spec.name,
        "direction": spec.direction,
        "baseline": base_stats.to_dict(),
        "candidate": cand_stats.to_dict(),
        "comparison": comp.to_dict(),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        verdict = "WIN" if comp.won else "NO-WIN"
        print(
            f"{verdict} ({spec.name}): baseline median={base_stats.median:.6f} p95={base_stats.p95:.6f} | "
            f"candidate median={cand_stats.median:.6f} p95={cand_stats.p95:.6f} | "
            f"delta={comp.delta:+.6f} ({comp.improvement_pct:+.2f}%) | {comp.reason}"
        )
    return 0 if comp.won else 1


def cmd_report(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    state_path = resolve_state_path(repo, args.state_file)
    state = _read_state(state_path)
    if args.json:
        print(json.dumps(state, indent=2))
        return 0
    initial = _stats_from_dict(state.get("initial_baseline"))
    current = _stats_from_dict(state.get("current_baseline"))
    spec = _spec_from_state(state)
    total = compare_stats(initial, current, spec.direction, Thresholds(0.0, 0.0, 100.0))
    rows = _json_list(state.get("history", []))
    lines = [
        f"# Perf hillclimb report ({spec.name}, {spec.direction} is better)",
        f"- Initial baseline: median={initial.median:.6f}, p95={initial.p95:.6f}",
        f"- Current best: median={current.median:.6f}, p95={current.p95:.6f} ({total.improvement_pct:+.2f}%)",
        "",
        "| # | Hypothesis | Decision | Candidate median | Improvement | Notes |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for idx, raw_item in enumerate(rows, 1):
        try:
            item = _json_dict(raw_item, "history entry")
        except PerfError:
            continue
        hyp = str(item.get("hypothesis", ""))
        dec = str(item.get("decision", ""))
        cmed = item.get("candidate_median")
        imp = item.get("improvement_pct")
        note = str(item.get("reason", ""))
        cmed_s = f"{cmed:.6f}" if isinstance(cmed, (int, float)) else "n/a"
        imp_s = f"{imp:+.2f}%" if isinstance(imp, (int, float)) else "n/a"
        lines.append(f"| {idx} | {hyp} | {dec} | {cmed_s} | {imp_s} | {note} |")
    print("\n".join(lines))
    return 0


def _add_metric_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--metric-name", default="wall_seconds", help="Primary metric name (default: wall_seconds)")
    parser.add_argument("--metric-mode", default="wall", choices=sorted(VALID_MODES), help="Metric capture mode")
    parser.add_argument("--metric-regex", default="", help="Regex with numeric capture group when --metric-mode=regex")
    parser.add_argument("--metric-key", default="", help="JSON object key on last stdout line when --metric-mode=json-key")
    parser.add_argument("--direction", default="lower", choices=sorted(VALID_DIRECTIONS), help="Whether lower or higher is better")


def _add_threshold_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--min-improvement-pct", type=float, default=2.0, help="Minimum median improvement percentage to keep (default: 2.0)")
    parser.add_argument("--noise-multiplier", type=float, default=1.0, help="Required gain multiplier over max(baseline MAD, candidate MAD) (default: 1.0)")
    parser.add_argument("--max-p95-regression-pct", type=float, default=5.0, help="Maximum allowed p95 regression percentage (default: 5.0)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Statistical benchmark runner and git auto-revert harness for perf-hillclimb.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_base = sub.add_parser("baseline", help="Capture a clean N-run baseline and persist hillclimb state.")
    p_base.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_base.add_argument("--cmd", required=True, help="Shell command to benchmark")
    p_base.add_argument("--runs", type=int, default=5, help="Number of measured runs (default: 5, min: 3)")
    p_base.add_argument("--warmup", type=int, default=1, help="Warmup runs discarded before measuring (default: 1)")
    _add_metric_args(p_base)
    p_base.add_argument("--state-file", help="Override state file path")
    p_base.add_argument("--json", action="store_true", help="Emit JSON output")

    p_eval = sub.add_parser("evaluate", help="Benchmark candidate against baseline, keep winners, auto-revert non-winners.")
    p_eval.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_eval.add_argument("--hypothesis", required=True, help="One-sentence optimization hypothesis")
    p_eval.add_argument("--cmd", help="Override benchmark command (default: baseline command)")
    p_eval.add_argument("--check-cmd", help="Optional correctness check command (e.g. 'just test')")
    p_eval.add_argument("--runs", type=int, help="Override measured runs (default: baseline runs)")
    p_eval.add_argument("--warmup", type=int, help="Override warmup runs (default: baseline warmup)")
    _add_threshold_args(p_eval)
    p_eval.add_argument("--no-revert", action="store_true", help="Report rejection without reverting working tree")
    p_eval.add_argument("--revert-path", action="append", default=[], help="Restrict auto-revert to specific tracked path(s)")
    p_eval.add_argument("--no-promote", action="store_true", help="Do not advance current baseline after a win")
    p_eval.add_argument("--state-file", help="Override state file path")
    p_eval.add_argument("--json", action="store_true", help="Emit JSON output")

    p_cmp = sub.add_parser("compare", help="Run a one-shot N-run A/B comparison of two commands.")
    p_cmp.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_cmp.add_argument("--baseline-cmd", required=True, help="Baseline command")
    p_cmp.add_argument("--candidate-cmd", required=True, help="Candidate command")
    p_cmp.add_argument("--runs", type=int, default=5, help="Measured runs per command (default: 5, min: 3)")
    p_cmp.add_argument("--warmup", type=int, default=1, help="Warmup runs per command (default: 1)")
    p_cmp.add_argument("--interleave", action="store_true", help="Alternate baseline and candidate runs to reduce drift")
    _add_metric_args(p_cmp)
    _add_threshold_args(p_cmp)
    p_cmp.add_argument("--json", action="store_true", help="Emit JSON output")

    p_rep = sub.add_parser("report", help="Print a Markdown or JSON summary table of kept and reverted iterations.")
    p_rep.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_rep.add_argument("--state-file", help="Override state file path")
    p_rep.add_argument("--json", action="store_true", help="Emit JSON output")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "baseline":
            return cmd_baseline(args)
        if args.command == "evaluate":
            return cmd_evaluate(args)
        if args.command == "compare":
            return cmd_compare(args)
        return cmd_report(args)
    except PerfError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
