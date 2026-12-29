"""Evaluate one candidate against the stored baseline and keep or revert it."""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from .measure import BenchmarkRunError, measure_series, validate_counts
from .state import (
    int_field,
    json_list,
    read_state,
    resolve_state_path,
    revert_tracked_changes,
    spec_from_state,
    stats_from_dict,
    write_json_atomic,
)
from .stats import Thresholds, compare_stats, compute_stats

if TYPE_CHECKING:
    import argparse

    from .stats import ComparisonResult, MetricSpec, StatSummary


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
    history = json_list(state.get("history", []))
    history.append(outcome.to_history_entry())
    state["history"] = history
    if promote and outcome.candidate is not None:
        state["current_baseline"] = outcome.candidate.to_dict()
    write_json_atomic(state_path, state)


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
    state = read_state(state_path)
    spec = spec_from_state(state)
    cmd = str(args.cmd or state.get("command", ""))
    runs = args.runs if args.runs is not None else int_field(state, "runs", 5)
    warmup = args.warmup if args.warmup is not None else int_field(state, "warmup", 1)
    validate_counts(runs, warmup)
    baseline = stats_from_dict(state.get("current_baseline"))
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
