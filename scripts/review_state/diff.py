"""Measure a branch diff with Git, and pick its review tier and base-branch rules."""

from __future__ import annotations

import re
from pathlib import Path

from .git_calls import require_git, run_git
from .model import TIER_RANK, DiffStats, HarnessError
from .rules import is_rules_path

SECURITY_PATH_RE = re.compile(
    r"(?:^|/)(?:auth|crypto|security|secrets?|tokens?|permissions?|polic(?:y|ies)|"
    r"install\.sh|hooks?/|migrations?/|\.github/workflows/)",
    re.IGNORECASE,
)
DEFAULT_BASE_REFS = ("origin/HEAD", "origin/master", "origin/main", "master", "main")


def resolve_base_ref(repo: Path, requested: str | None) -> str:
    if requested:
        require_git(repo, ["rev-parse", "--verify", "--quiet", requested])
        return requested
    for candidate in DEFAULT_BASE_REFS:
        proc = run_git(repo, ["rev-parse", "--verify", "--quiet", candidate])
        if proc.returncode == 0:
            if candidate == "origin/HEAD":
                sym = run_git(repo, ["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"])
                if sym.returncode == 0 and sym.stdout.strip():
                    return sym.stdout.strip()
            return candidate
    raise HarnessError("could not resolve default base ref; pass --base <ref>")


def default_state_path(repo: Path) -> Path:
    branch = run_git(repo, ["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip()
    if not branch or branch == "HEAD":
        short_sha = require_git(repo, ["rev-parse", "--short", "HEAD"])
        slug = f"detached-{short_sha}"
    else:
        slug = re.sub(r"[^A-Za-z0-9._-]+", "_", branch).strip("_") or "head"
    rel_git_path = require_git(repo, ["rev-parse", "--git-path", f"local-code-review/{slug}.json"])
    candidate = Path(rel_git_path)
    return candidate if candidate.is_absolute() else (repo / candidate).resolve()


def collect_diff_stats(repo: Path, merge_base: str) -> DiffStats:
    numstat = require_git(repo, ["diff", "--no-ext-diff", "--numstat", f"{merge_base}...HEAD"])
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

    log_out = run_git(repo, ["log", "--oneline", f"{merge_base}..HEAD"]).stdout.splitlines()
    modules = {Path(path).parts[0] if len(Path(path).parts) > 1 else "." for path in files}
    rules_touched = tuple(sorted(path for path in files if is_rules_path(path)))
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
