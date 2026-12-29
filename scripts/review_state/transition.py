"""Decide the next review step from the stored state and the current HEAD."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .git_calls import run_git
from .model import TIER_RANK, FindingRecord, HarnessError

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    from .model import ReviewState

MAX_ROUNDS = 3


@dataclass(frozen=True)
class TransitionPlan:
    action: str
    next_round: int
    diff_range: str
    reason: str
    open_important: tuple[FindingRecord, ...]
    carried_findings: tuple[FindingRecord, ...]


def is_ancestor(repo: Path, older: str, newer: str) -> bool:
    return run_git(repo, ["merge-base", "--is-ancestor", older, newer]).returncode == 0


def _open_important(findings: Sequence[FindingRecord]) -> tuple[FindingRecord, ...]:
    return tuple(f for f in findings if f.severity == "Important" and f.status == "open")


def _carried_on_escalation(findings: Sequence[FindingRecord]) -> tuple[FindingRecord, ...]:
    return tuple(f for f in findings if f.status == "dismissed" or f.severity == "Pre-existing")


@dataclass(frozen=True)
class TransitionContext:
    repo: Path
    base_ref: str
    merge_base: str
    head_sha: str
    requested_tier: str
    force_full: bool


def _plan_same_head(state: ReviewState, ctx: TransitionContext, open_imp: tuple[FindingRecord, ...]) -> TransitionPlan:
    cleared_here = any(c.sha == ctx.head_sha and c.tier == ctx.requested_tier for c in state.cleared_tiers)
    if cleared_here and not open_imp:
        return TransitionPlan("noop_pass", state.round, "", "HEAD already cleared at requested tier with 0 open Important findings", (), state.findings)
    if TIER_RANK[ctx.requested_tier] > TIER_RANK[state.tier]:
        return TransitionPlan("escalate", 1, f"{ctx.merge_base}...HEAD", f"escalating {state.tier} -> {ctx.requested_tier}", open_imp, _carried_on_escalation(state.findings))
    if state.round >= MAX_ROUNDS and open_imp:
        return TransitionPlan("human_escalation", state.round, "", f"round cap ({MAX_ROUNDS}) reached with open Important findings", open_imp, state.findings)
    return TransitionPlan("recheck_same_sha", state.round, "", "HEAD unchanged since prior review", open_imp, state.findings)


def _plan_moved_head(state: ReviewState, ctx: TransitionContext, open_imp: tuple[FindingRecord, ...]) -> TransitionPlan:
    full_range = f"{ctx.merge_base}...HEAD"
    if not is_ancestor(ctx.repo, state.reviewed_sha, ctx.head_sha):
        return TransitionPlan("full_review", 1, full_range, "branch history was rebased or rewritten", (), ())
    if TIER_RANK[ctx.requested_tier] > TIER_RANK[state.tier]:
        return TransitionPlan("escalate", 1, full_range, f"escalating {state.tier} -> {ctx.requested_tier} on updated HEAD", open_imp, _carried_on_escalation(state.findings))
    inc_range = f"{state.reviewed_sha}..HEAD"
    if state.round >= MAX_ROUNDS and open_imp:
        return TransitionPlan("human_escalation", state.round, inc_range, f"round cap ({MAX_ROUNDS}) reached with open Important findings", open_imp, state.findings)
    return TransitionPlan("incremental", state.round + 1, inc_range, f"incremental round {state.round + 1} of {MAX_ROUNDS}", open_imp, state.findings)


def plan_transition(state: ReviewState | None, ctx: TransitionContext) -> TransitionPlan:
    full_range = f"{ctx.merge_base}...HEAD"
    if ctx.force_full or state is None:
        reason = "explicit --full review requested" if ctx.force_full else "no prior review state"
        return TransitionPlan("full_review", 1, full_range, reason, (), ())
    if state.base_ref != ctx.base_ref or state.merge_base != ctx.merge_base:
        return TransitionPlan("full_review", 1, full_range, "base_ref or merge_base changed", (), ())
    open_imp = _open_important(state.findings)
    if state.reviewed_sha == ctx.head_sha:
        return _plan_same_head(state, ctx, open_imp)
    return _plan_moved_head(state, ctx, open_imp)


def merge_findings(
    base_findings: Sequence[FindingRecord],
    incoming: Sequence[FindingRecord],
    resolves: Sequence[str],
    dismissals: Sequence[str],
) -> tuple[FindingRecord, ...]:
    by_id: dict[str, FindingRecord] = {item.id: item for item in base_findings}
    for item in incoming:
        by_id[item.id] = item
    for fid in resolves:
        if fid not in by_id:
            raise HarnessError(f"cannot resolve unknown finding id {fid!r}")
        old = by_id[fid]
        by_id[fid] = FindingRecord(old.id, old.severity, old.location, old.summary, "resolved", old.reason, old.found_in_tier)
    for raw_dismiss in dismissals:
        fid, sep, reason = raw_dismiss.partition("=")
        fid = fid.strip()
        reason = reason.strip()
        if not sep or not fid or not reason:
            raise HarnessError(f"--dismiss requires '<id>=<reason>', got {raw_dismiss!r}")
        if fid not in by_id:
            raise HarnessError(f"cannot dismiss unknown finding id {fid!r}")
        old = by_id[fid]
        by_id[fid] = FindingRecord(old.id, old.severity, old.location, old.summary, "dismissed", reason, old.found_in_tier)
    return tuple(by_id.values())


def severity_counts(findings: Sequence[FindingRecord]) -> dict[str, int]:
    return {
        "Important": sum(1 for f in findings if f.severity == "Important" and f.status == "open"),
        "Nit": sum(1 for f in findings if f.severity == "Nit" and f.status == "open"),
        "Pre-existing": sum(1 for f in findings if f.severity == "Pre-existing" and f.status == "open"),
    }
