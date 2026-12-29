#!/usr/bin/env python3
"""Deterministic diff-stats, tier-selection, rule-pinning, and HEAD state harness for local-code-review."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

if __package__:
    from .review_state.diff import (
        collect_diff_stats,
        default_state_path,
        require_git,
        resolve_base_ref,
        run_git,
        select_tier,
    )
    from .review_state.model import (
        ClearedTier,
        HarnessError,
        ReviewState,
        load_findings_arg,
        load_state,
        save_state,
    )
    from .review_state.rules import collect_pinned_rules
    from .review_state.transition import (
        MAX_ROUNDS,
        TransitionContext,
        merge_findings,
        plan_transition,
        severity_counts,
    )
else:
    from review_state.diff import (
        collect_diff_stats,
        default_state_path,
        require_git,
        resolve_base_ref,
        run_git,
        select_tier,
    )
    from review_state.model import (
        ClearedTier,
        HarnessError,
        ReviewState,
        load_findings_arg,
        load_state,
        save_state,
    )
    from review_state.rules import collect_pinned_rules
    from review_state.transition import (
        MAX_ROUNDS,
        TransitionContext,
        merge_findings,
        plan_transition,
        severity_counts,
    )


def cmd_prepare(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    base_ref = resolve_base_ref(repo, args.base)
    merge_base = require_git(repo, ["merge-base", base_ref, "HEAD"])
    head_sha = require_git(repo, ["rev-parse", "HEAD"])
    dirty = bool(run_git(repo, ["status", "--porcelain"]).stdout.strip())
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
    merge_base = require_git(repo, ["merge-base", base_ref, "HEAD"])
    head_sha = require_git(repo, ["rev-parse", "HEAD"])
    stats = collect_diff_stats(repo, merge_base)
    tier, _ = select_tier(stats, args.tier)
    state_path = Path(args.state_file).resolve() if args.state_file else default_state_path(repo)
    prior = load_state(state_path)
    ctx = TransitionContext(repo, base_ref, merge_base, head_sha, tier, bool(args.full))
    plan = plan_transition(prior, ctx)

    incoming = load_findings_arg(args.findings_json, tier)
    merged = merge_findings(plan.carried_findings, incoming, args.resolve, args.dismiss)
    counts = severity_counts(merged)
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
    head_sha = require_git(repo, ["rev-parse", "HEAD"])
    state_path = Path(args.state_file).resolve() if args.state_file else default_state_path(repo)
    state = load_state(state_path)
    if state is None:
        payload: dict[str, object] = {"state": "missing", "head_sha": head_sha, "state_file": state_path.as_posix(), "verdict": "BLOCKED"}
        print(json.dumps(payload, indent=2) if args.json else f"No review state at {state_path.as_posix()} (Verdict: BLOCKED)")
        return 1

    counts = severity_counts(state.findings)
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
