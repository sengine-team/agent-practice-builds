"""Read the rule files that apply to a change from the base branch, so a branch cannot edit its own rules."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import TYPE_CHECKING

from .git_calls import run_git
from .model import HarnessError, PinnedRule

if TYPE_CHECKING:
    from collections.abc import Sequence

RULE_FILENAMES = ("REVIEW.md", "AGENTS.md", "CLAUDE.md")
EXTRA_RULE_PATTERNS = (
    re.compile(r"^\.github/workflows/"),
    re.compile(r"(?:^|/)agent-practice-sprawl\.toml$"),
    re.compile(r"(?:^|/)agent-verify\.toml$"),
)


def is_rules_path(path: str) -> bool:
    name = Path(path).name
    if name in RULE_FILENAMES:
        return True
    return any(pattern.search(path) for pattern in EXTRA_RULE_PATTERNS)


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
        blob = run_git(repo, ["rev-parse", "--verify", "--quiet", spec])
        if blob.returncode != 0:
            continue
        blob_sha = blob.stdout.strip()
        show_proc = run_git(repo, ["show", spec])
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
