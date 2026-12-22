#!/usr/bin/env python3
"""Deterministic diff-stats, tier-selection, rule-pinning, and HEAD state harness for local-code-review."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

TIER_RANK: dict[str, int] = {"fast": 1, "standard": 2, "deep": 3, "frontier": 4}
VALID_SEVERITIES = frozenset({"Important", "Nit", "Pre-existing"})
VALID_STATUSES = frozenset({"open", "resolved", "dismissed"})
RULE_FILENAMES = ("REVIEW.md", "AGENTS.md", "CLAUDE.md")
EXTRA_RULE_PATTERNS = (
    re.compile(r"^\.github/workflows/"),
    re.compile(r"(?:^|/)agent-practice-sprawl\.toml$"),
    re.compile(r"(?:^|/)agent-verify\.toml$"),
)
SECURITY_PATH_RE = re.compile(
    r"(?:^|/)(?:auth|crypto|security|secrets?|tokens?|permissions?|polic(?:y|ies)|"
    r"install\.sh|hooks?/|migrations?/|\.github/workflows/)",
    re.IGNORECASE,
)
DEFAULT_BASE_REFS = ("origin/HEAD", "origin/master", "origin/main", "master", "main")
MAX_ROUNDS = 3


class HarnessError(Exception):
    """Raised when git metadata, arguments, or state files are invalid."""


@dataclass(frozen=True)
class DiffStats:
    files: tuple[str, ...]
    insertions: int
    deletions: int
    binary_files: int
    commit_count: int
    commits: tuple[str, ...]
    cross_module_count: int
    rules_files_touched: tuple[str, ...]
    security_sensitive_paths: tuple[str, ...]

    @property
    def total_lines(self) -> int:
        return self.insertions + self.deletions


@dataclass(frozen=True)
class PinnedRule:
    path: str
    source_ref: str
    blob_sha: str
    sha256: str
    size_bytes: int
    modified_in_branch: bool
    content: str | None = None


@dataclass(frozen=True)
class FindingRecord:
    id: str
    severity: str
    location: str
    summary: str
    status: str
    reason: str
    found_in_tier: str

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "severity": self.severity,
            "location": self.location,
            "summary": self.summary,
            "status": self.status,
            "reason": self.reason,
            "found_in_tier": self.found_in_tier,
        }


@dataclass(frozen=True)
class ClearedTier:
    tier: str
    model: str
    sha: str

    def to_dict(self) -> dict[str, str]:
        return {"tier": self.tier, "model": self.model, "sha": self.sha}


@dataclass(frozen=True)
class ReviewState:
    base_ref: str
    merge_base: str
    reviewed_sha: str
    tier: str
    model: str
    cleared_tiers: tuple[ClearedTier, ...]
    round: int
    findings: tuple[FindingRecord, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "base_ref": self.base_ref,
            "merge_base": self.merge_base,
            "reviewed_sha": self.reviewed_sha,
            "tier": self.tier,
            "model": self.model,
            "cleared_tiers": [item.to_dict() for item in self.cleared_tiers],
            "round": self.round,
            "findings": [item.to_dict() for item in self.findings],
        }


@dataclass(frozen=True)
class TransitionPlan:
    action: str
    next_round: int
    diff_range: str
    reason: str
    open_important: tuple[FindingRecord, ...]
    carried_findings: tuple[FindingRecord, ...]


def _run_git(repo: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", "-c", "core.quotepath=off", *args],
            cwd=repo,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise HarnessError(f"git command failed: {exc}") from exc


def _require_git(repo: Path, args: Sequence[str]) -> str:
    proc = _run_git(repo, args)
    if proc.returncode != 0:
        detail = proc.stderr.strip() or proc.stdout.strip()
        raise HarnessError(f"git {' '.join(args)} failed: {detail}")
    return proc.stdout.strip()


def resolve_base_ref(repo: Path, requested: str | None) -> str:
    if requested:
        _require_git(repo, ["rev-parse", "--verify", "--quiet", requested])
        return requested
    for candidate in DEFAULT_BASE_REFS:
        proc = _run_git(repo, ["rev-parse", "--verify", "--quiet", candidate])
        if proc.returncode == 0:
            if candidate == "origin/HEAD":
                sym = _run_git(repo, ["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"])
                if sym.returncode == 0 and sym.stdout.strip():
                    return sym.stdout.strip()
            return candidate
    raise HarnessError("could not resolve default base ref; pass --base <ref>")


def default_state_path(repo: Path) -> Path:
    branch = _run_git(repo, ["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
    if not branch or branch == "HEAD":
        short_sha = _require_git(repo, ["rev-parse", "--short", "HEAD"])
        slug = f"detached-{short_sha}"
    else:
        slug = re.sub(r"[^A-Za-z0-9._-]+", "_", branch).strip("_") or "head"
    rel_git_path = _require_git(repo, ["rev-parse", "--git-path", f"local-code-review/{slug}.json"])
    candidate = Path(rel_git_path)
    return candidate if candidate.is_absolute() else (repo / candidate).resolve()


def _is_rules_path(path: str) -> bool:
    name = Path(path).name
    if name in RULE_FILENAMES:
        return True
    return any(pattern.search(path) for pattern in EXTRA_RULE_PATTERNS)


def collect_diff_stats(repo: Path, merge_base: str) -> DiffStats:
    numstat = _require_git(repo, ["diff", "--no-ext-diff", "--numstat", f"{merge_base}...HEAD"])
    files: list[str] = []
    insertions = 0
    deletions = 0
    binary_files = 0
    for line in numstat.splitlines():
        parts = line.split("\t", 2)
        if len(parts) != 3:
            continue
        added, removed, raw_path = parts
        files.append(raw_path)
        if added == "-" or removed == "-":
            binary_files += 1
        else:
            insertions += int(added)
            deletions += int(removed)

    log_out = _run_git(repo, ["log", "--oneline", f"{merge_base}..HEAD"]).stdout.splitlines()
    modules = {Path(path).parts[0] if len(Path(path).parts) > 1 else "." for path in files}
    rules_touched = tuple(sorted(path for path in files if _is_rules_path(path)))
    security_paths = tuple(sorted(path for path in files if SECURITY_PATH_RE.search(path)))
    return DiffStats(
        files=tuple(sorted(files)),
        insertions=insertions,
        deletions=deletions,
        binary_files=binary_files,
        commit_count=len(log_out),
        commits=tuple(log_out[:50]),
        cross_module_count=len(modules),
        rules_files_touched=rules_touched,
        security_sensitive_paths=security_paths,
    )


def select_tier(stats: DiffStats, requested: str) -> tuple[str, str]:
    if requested != "auto":
        if requested not in TIER_RANK:
            raise HarnessError(f"unsupported tier: {requested}")
        return requested, f"explicitly requested tier {requested}"
    reasons: list[str] = []
    if stats.rules_files_touched:
        reasons.append(f"rules files touched ({', '.join(stats.rules_files_touched)})")
    if stats.security_sensitive_paths:
        reasons.append(f"security-sensitive paths ({len(stats.security_sensitive_paths)})")
    if stats.total_lines >= 500:
        reasons.append(f"diff size {stats.total_lines} lines >= 500")
    if len(stats.files) >= 15:
        reasons.append(f"{len(stats.files)} files changed >= 15")
    if reasons:
        return "deep", "; ".join(reasons)
    if stats.total_lines <= 80 and len(stats.files) <= 3 and stats.cross_module_count <= 1:
        return "fast", f"small localized diff ({len(stats.files)} file(s), {stats.total_lines} line(s))"
    return "standard", f"default pre-PR diff ({len(stats.files)} file(s), {stats.total_lines} line(s))"


def collect_pinned_rules(
    repo: Path,
    base_ref: str,
    changed_files: Sequence[str],
    *,
    include_text: bool,
) -> tuple[PinnedRule, ...]:
    candidates: set[str] = set(RULE_FILENAMES)
    for rel in changed_files:
        parent = Path(rel).parent
        while parent != Path():
            prefix = parent.as_posix()
            for fname in RULE_FILENAMES:
                candidates.add(f"{prefix}/{fname}")
            parent = parent.parent

    changed_set = set(changed_files)
    pinned: list[PinnedRule] = []
    for rel_path in sorted(candidates):
        spec = f"{base_ref}:{rel_path}"
        blob = _run_git(repo, ["rev-parse", "--verify", "--quiet", spec])
        if blob.returncode != 0:
            continue
        blob_sha = blob.stdout.strip()
        show_proc = _run_git(repo, ["show", spec])
        if show_proc.returncode != 0:
            raise HarnessError(f"git show {spec} failed: {show_proc.stderr.strip()}")
        show = show_proc.stdout
        raw_bytes = show.encode("utf-8")
        digest = hashlib.sha256(raw_bytes).hexdigest()
        pinned.append(
            PinnedRule(
                path=rel_path,
                source_ref=base_ref,
                blob_sha=blob_sha,
                sha256=digest,
                size_bytes=len(raw_bytes),
                modified_in_branch=rel_path in changed_set,
                content=show if include_text else None,
            )
        )
    return tuple(pinned)


def _as_dict(raw: object, label: str) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise HarnessError(f"{label} must be a JSON object")
    items = cast("dict[object, object]", raw).items()
    return {str(k): v for k, v in items}


def _as_list(raw: object, label: str) -> list[object]:
    if not isinstance(raw, list):
        raise HarnessError(f"{label} must be a list")
    return list(cast("list[object]", raw))


def _as_str(obj: dict[str, object], key: str, default: str = "") -> str:
    val = obj.get(key, default)
    if not isinstance(val, str):
        raise HarnessError(f"expected string for {key!r}")
    return val


def parse_finding(raw: object, default_tier: str) -> FindingRecord:
    entry = _as_dict(raw, "finding entry")
    fid = _as_str(entry, "id").strip()
    severity = _as_str(entry, "severity").strip()
    location = _as_str(entry, "location").strip()
    summary = _as_str(entry, "summary").strip()
    status = _as_str(entry, "status", "open").strip() or "open"
    reason = _as_str(entry, "reason", "").strip()
    found_in_tier = _as_str(entry, "found_in_tier", default_tier).strip() or default_tier
    if not fid or not location or not summary:
        raise HarnessError("finding requires non-empty id, location, and summary")
    if severity not in VALID_SEVERITIES:
        raise HarnessError(f"invalid severity {severity!r}")
    if status not in VALID_STATUSES:
        raise HarnessError(f"invalid status {status!r}")
    if status == "dismissed" and not reason:
        raise HarnessError(f"dismissed finding {fid!r} requires a non-empty reason")
    return FindingRecord(fid, severity, location, summary, status, reason, found_in_tier)


def load_state(path: Path) -> ReviewState | None:
    if not path.is_file():
        return None
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HarnessError(f"cannot read state file {path}: {exc}") from exc
    data = _as_dict(raw, f"state file {path}")
    tier = _as_str(data, "tier")
    if tier not in TIER_RANK:
        raise HarnessError(f"invalid tier {tier!r} in state file")
    round_val = data.get("round", 1)
    if not isinstance(round_val, int) or isinstance(round_val, bool) or round_val < 1:
        raise HarnessError("invalid round in state file")

    cleared: list[ClearedTier] = []
    for item in _as_list(data.get("cleared_tiers", []), "cleared_tiers"):
        cdict = _as_dict(item, "cleared_tiers entry")
        cleared.append(ClearedTier(_as_str(cdict, "tier"), _as_str(cdict, "model"), _as_str(cdict, "sha")))

    findings = tuple(parse_finding(item, tier) for item in _as_list(data.get("findings", []), "findings"))
    return ReviewState(
        base_ref=_as_str(data, "base_ref"),
        merge_base=_as_str(data, "merge_base"),
        reviewed_sha=_as_str(data, "reviewed_sha"),
        tier=tier,
        model=_as_str(data, "model"),
        cleared_tiers=tuple(cleared),
        round=round_val,
        findings=findings,
    )


def save_state(path: Path, state: ReviewState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".review-state-", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state.to_dict(), handle, indent=2)
            handle.write("\n")
        tmp_path.replace(path)
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        raise HarnessError(f"cannot write state file {path}: {exc}") from exc


def is_ancestor(repo: Path, older: str, newer: str) -> bool:
    return _run_git(repo, ["merge-base", "--is-ancestor", older, newer]).returncode == 0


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


def _merge_findings(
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


def _severity_counts(findings: Sequence[FindingRecord]) -> dict[str, int]:
    return {
        "Important": sum(1 for f in findings if f.severity == "Important" and f.status == "open"),
        "Nit": sum(1 for f in findings if f.severity == "Nit" and f.status == "open"),
        "Pre-existing": sum(1 for f in findings if f.severity == "Pre-existing" and f.status == "open"),
    }


def _load_findings_arg(source: str | None, tier: str) -> tuple[FindingRecord, ...]:
    if not source:
        return ()
    raw_text = sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    try:
        parsed: object = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise HarnessError(f"invalid findings JSON: {exc}") from exc
    return tuple(parse_finding(item, tier) for item in _as_list(parsed, "findings JSON"))


def cmd_prepare(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    base_ref = resolve_base_ref(repo, args.base)
    merge_base = _require_git(repo, ["merge-base", base_ref, "HEAD"])
    head_sha = _require_git(repo, ["rev-parse", "HEAD"])
    dirty = bool(_run_git(repo, ["status", "--porcelain"]).stdout.strip())
    stats = collect_diff_stats(repo, merge_base)
    tier, tier_reason = select_tier(stats, args.tier)
    pinned = collect_pinned_rules(repo, base_ref, stats.files, include_text=bool(args.include_rule_text))
    state_path = Path(args.state_file).resolve() if args.state_file else default_state_path(repo)
    state = load_state(state_path)
    ctx = TransitionContext(repo, base_ref, merge_base, head_sha, tier, bool(args.full))
    plan = plan_transition(state, ctx)

    payload: dict[str, object] = {
        "base_ref": base_ref,
        "merge_base": merge_base,
        "head_sha": head_sha,
        "dirty": dirty,
        "state_file": state_path.as_posix(),
        "tier": tier,
        "tier_reason": tier_reason,
        "action": plan.action,
        "next_round": plan.next_round,
        "max_rounds": MAX_ROUNDS,
        "diff_range": plan.diff_range,
        "transition_reason": plan.reason,
        "diff_stats": {
            "files": list(stats.files),
            "file_count": len(stats.files),
            "insertions": stats.insertions,
            "deletions": stats.deletions,
            "total_lines": stats.total_lines,
            "binary_files": stats.binary_files,
            "commit_count": stats.commit_count,
            "commits": list(stats.commits),
            "cross_module_count": stats.cross_module_count,
            "rules_files_touched": list(stats.rules_files_touched),
            "security_sensitive_paths": list(stats.security_sensitive_paths),
        },
        "pinned_rules": [
            {
                "path": r.path,
                "source_ref": r.source_ref,
                "blob_sha": r.blob_sha,
                "sha256": r.sha256,
                "size_bytes": r.size_bytes,
                "modified_in_branch": r.modified_in_branch,
                **({"content": r.content} if r.content is not None else {}),
            }
            for r in pinned
        ],
        "open_important": [f.to_dict() for f in plan.open_important],
        "carried_findings": [f.to_dict() for f in plan.carried_findings],
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        lines = [
            f"Base: {base_ref} (merge-base {merge_base[:12]})",
            f"HEAD: {head_sha} ({'dirty' if dirty else 'clean'})",
            f"Diff: {len(stats.files)} file(s), +{stats.insertions}/-{stats.deletions}, {stats.commit_count} commit(s)",
            f"Tier: {tier} ({tier_reason})",
            f"Action: {plan.action} (round {plan.next_round} of {MAX_ROUNDS}; {plan.reason})",
            f"Pinned rules ({len(pinned)}): {', '.join(r.path for r in pinned) if pinned else 'none'}",
            f"State file: {state_path.as_posix()}",
        ]
        if stats.rules_files_touched:
            lines.append(f"Warning: branch modifies rules files: {', '.join(stats.rules_files_touched)}")
        print("\n".join(lines))
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    base_ref = resolve_base_ref(repo, args.base)
    merge_base = _require_git(repo, ["merge-base", base_ref, "HEAD"])
    head_sha = _require_git(repo, ["rev-parse", "HEAD"])
    stats = collect_diff_stats(repo, merge_base)
    tier, _ = select_tier(stats, args.tier)
    state_path = Path(args.state_file).resolve() if args.state_file else default_state_path(repo)
    prior = load_state(state_path)
    ctx = TransitionContext(repo, base_ref, merge_base, head_sha, tier, bool(args.full))
    plan = plan_transition(prior, ctx)

    incoming = _load_findings_arg(args.findings_json, tier)
    merged = _merge_findings(plan.carried_findings, incoming, args.resolve, args.dismiss)
    counts = _severity_counts(merged)
    verdict = "PASS" if counts["Important"] == 0 else "BLOCKED"
    human_required = verdict == "BLOCKED" and plan.next_round >= MAX_ROUNDS

    kept_cleared = [c for c in (prior.cleared_tiers if prior else ()) if c.sha == head_sha and c.tier != tier]
    if verdict == "PASS":
        kept_cleared.append(ClearedTier(tier, args.model, head_sha))

    new_state = ReviewState(
        base_ref=base_ref,
        merge_base=merge_base,
        reviewed_sha=head_sha,
        tier=tier,
        model=args.model,
        cleared_tiers=tuple(kept_cleared),
        round=plan.next_round,
        findings=merged,
    )
    save_state(state_path, new_state)

    cleared_desc = ", ".join(f"{c.tier} ({c.model})" for c in new_state.cleared_tiers) or "none"
    summary_payload: dict[str, object] = {
        "reviewed_sha": head_sha,
        "tier": tier,
        "model": args.model,
        "round": new_state.round,
        "max_rounds": MAX_ROUNDS,
        "cleared_tiers": [c.to_dict() for c in new_state.cleared_tiers],
        "counts": counts,
        "verdict": verdict,
        "human_decision_required": human_required,
        "state_file": state_path.as_posix(),
    }
    if args.json:
        print(json.dumps(summary_payload, indent=2))
    else:
        print(
            "\n".join([
                f"Reviewed SHA: {head_sha}",
                f"Tier: {tier} ({args.model})",
                f"Round: {new_state.round} of {MAX_ROUNDS}",
                f"Cleared tiers: {cleared_desc}",
                f"Counts: Important: {counts['Important']}, Nit: {counts['Nit']}, Pre-existing: {counts['Pre-existing']}",
                f"Verdict: {verdict}",
            ])
        )
    return 0 if verdict == "PASS" else 1


def cmd_status(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    head_sha = _require_git(repo, ["rev-parse", "HEAD"])
    state_path = Path(args.state_file).resolve() if args.state_file else default_state_path(repo)
    state = load_state(state_path)
    if state is None:
        payload: dict[str, object] = {"state": "missing", "head_sha": head_sha, "state_file": state_path.as_posix(), "verdict": "BLOCKED"}
        print(json.dumps(payload, indent=2) if args.json else f"No review state at {state_path.as_posix()} (Verdict: BLOCKED)")
        return 1

    counts = _severity_counts(state.findings)
    head_matches = state.reviewed_sha == head_sha
    verdict = "PASS" if (head_matches and counts["Important"] == 0) else "BLOCKED"
    status_label = "current" if head_matches else "stale"
    payload = {
        "state": status_label,
        "head_sha": head_sha,
        "reviewed_sha": state.reviewed_sha,
        "tier": state.tier,
        "model": state.model,
        "round": state.round,
        "cleared_tiers": [c.to_dict() for c in state.cleared_tiers],
        "counts": counts,
        "verdict": verdict,
        "state_file": state_path.as_posix(),
    }
    if args.json:
        print(json.dumps(payload, indent=2))
    else:
        print(f"State: {status_label} | Tier: {state.tier} ({state.model}) | Round: {state.round}/{MAX_ROUNDS} | Important: {counts['Important']} | Verdict: {verdict}")
    return 0 if verdict == "PASS" else 1


def cmd_reset(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    state_path = Path(args.state_file).resolve() if args.state_file else default_state_path(repo)
    removed = False
    if state_path.exists():
        state_path.unlink()
        removed = True
    print(f"Removed {state_path.as_posix()}" if removed else f"No state file at {state_path.as_posix()}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic diff-stats, tier selection, base-branch rule pinning, and HEAD state machine for local-code-review.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_prep = sub.add_parser("prepare", help="Compute diff stats, tier, base-branch pinned rules, and next state transition.")
    p_prep.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_prep.add_argument("--base", help="Base ref (default: auto-detect origin/HEAD, master, or main)")
    p_prep.add_argument("--tier", default="auto", choices=("auto", "fast", "standard", "deep", "frontier"), help="Review tier or auto")
    p_prep.add_argument("--full", action="store_true", help="Force full-review reset")
    p_prep.add_argument("--include-rule-text", action="store_true", help="Include base-branch rule text in JSON output")
    p_prep.add_argument("--state-file", help="Override state file path")
    p_prep.add_argument("--json", action="store_true", help="Emit JSON output")

    p_rec = sub.add_parser("record", help="Record a review round and update HEAD-bound state.")
    p_rec.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_rec.add_argument("--base", help="Base ref (default: auto-detect)")
    p_rec.add_argument("--tier", default="auto", choices=("auto", "fast", "standard", "deep", "frontier"), help="Reviewed tier")
    p_rec.add_argument("--model", required=True, help="Model identifier(s) that executed this tier")
    p_rec.add_argument("--findings-json", help="JSON file (or '-' for stdin) with finding records")
    p_rec.add_argument("--resolve", action="append", default=[], help="Mark prior finding id as resolved")
    p_rec.add_argument("--dismiss", action="append", default=[], help="Mark prior finding as dismissed ('id=reason')")
    p_rec.add_argument("--full", action="store_true", help="Start a fresh round 1")
    p_rec.add_argument("--state-file", help="Override state file path")
    p_rec.add_argument("--json", action="store_true", help="Emit JSON output")

    p_st = sub.add_parser("status", help="Inspect current HEAD verdict against persisted review state.")
    p_st.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_st.add_argument("--state-file", help="Override state file path")
    p_st.add_argument("--json", action="store_true", help="Emit JSON output")

    p_rst = sub.add_parser("reset", help="Delete the persisted review state file for the current branch.")
    p_rst.add_argument("--repo", default=".", help="Repository path (default: .)")
    p_rst.add_argument("--state-file", help="Override state file path")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "prepare":
            return cmd_prepare(args)
        if args.command == "record":
            return cmd_record(args)
        if args.command == "status":
            return cmd_status(args)
        return cmd_reset(args)
    except HarnessError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
