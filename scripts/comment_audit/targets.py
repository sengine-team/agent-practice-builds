"""Choose the files and changed lines whose comments are audited."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .extract import AuditError

SKIP_DIRS = frozenset({
    "__pycache__", ".git", ".hg", ".mypy_cache", ".pytest_cache", ".ruff_cache",
    ".tox", ".venv", ".worktrees", "build", "dist", "mutants", "node_modules", "target", "venv",
})
LANG_BY_SUFFIX: dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".sh": "shell",
    ".bash": "shell",
    ".bats": "shell",
    ".zsh": "shell",
    ".ts": "cfamily",
    ".tsx": "cfamily",
    ".js": "cfamily",
    ".jsx": "cfamily",
    ".mjs": "cfamily",
    ".cjs": "cfamily",
    ".rs": "cfamily",
    ".go": "cfamily",
    ".c": "cfamily",
    ".cc": "cfamily",
    ".cpp": "cfamily",
    ".h": "cfamily",
    ".hpp": "cfamily",
    ".qml": "cfamily",
    ".lua": "lua",
}
TEST_SUFFIXES = (".test.ts", ".spec.ts", ".test.tsx", ".spec.tsx", ".test.js", ".spec.js", ".bats")
HUNK_RE = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def is_test_path(path: Path) -> bool:
    name = path.name
    if any(name.endswith(suffix) for suffix in TEST_SUFFIXES):
        return True
    if name.startswith("test_") or path.stem.endswith("_test"):
        return True
    return any(part in {"tests", "test", "__tests__"} for part in path.parts[:-1])


def detect_lang(path: Path) -> str | None:
    return LANG_BY_SUFFIX.get(path.suffix.lower())


def _run_git(repo: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    argv = ["git", "-c", "core.quotepath=off", *args]
    try:
        return subprocess.run(argv, cwd=repo, capture_output=True, text=True, check=False)
    except OSError as exc:
        raise AuditError(f"git failed ({' '.join(args[:2])}): {exc}") from exc


def parse_diff_changed_lines(diff_text: str) -> dict[str, set[int]]:
    changed: dict[str, set[int]] = {}
    current_file: str | None = None
    for raw_line in diff_text.splitlines():
        if raw_line.startswith("+++ "):
            target = raw_line[4:].split("\t", 1)[0].strip()
            if target == "/dev/null":
                current_file = None
            else:
                current_file = target
                changed.setdefault(current_file, set())
            continue
        if current_file is None:
            continue
        match = HUNK_RE.match(raw_line)
        if not match:
            continue
        start = int(match.group(1))
        count = int(match.group(2)) if match.group(2) is not None else 1
        if count > 0:
            changed[current_file].update(range(start, start + count))
    return changed


def _diff_against_repo(repo: Path, base: str | None, *, committed_only: bool) -> str:
    base_diff_args = ["diff", "--no-ext-diff", "--no-prefix", "-U0", "--diff-filter=ACMR"]
    if base:
        mb = _run_git(repo, ["merge-base", base, "HEAD"])
        if mb.returncode != 0:
            raise AuditError(f"cannot compute merge-base for {base!r}: {mb.stderr.strip()}")
        merge_base = mb.stdout.strip()
        diff_range = [f"{merge_base}...HEAD"] if committed_only else [merge_base]
        diff = _run_git(repo, [*base_diff_args, *diff_range])
    else:
        diff = _run_git(repo, [*base_diff_args, "HEAD"])
        if diff.returncode != 0:
            diff = _run_git(repo, [*base_diff_args, "--cached"])
    if diff.returncode != 0:
        raise AuditError(f"git diff failed: {diff.stderr.strip()}")
    return diff.stdout


def _collect_untracked(repo: Path, existing: dict[Path, set[int] | None]) -> None:
    untracked = _run_git(repo, ["ls-files", "--others", "--exclude-standard"])
    if untracked.returncode != 0:
        raise AuditError(f"git ls-files failed: {untracked.stderr.strip()}")
    for rel in untracked.stdout.splitlines():
        full = (repo / rel.strip()).resolve()
        if full.is_file() and full not in existing:
            existing[full] = None


def discover_diff_files(
    repo: Path,
    base: str | None,
    *,
    committed_only: bool,
    include_untracked: bool,
) -> dict[Path, set[int] | None]:
    diff_stdout = _diff_against_repo(repo, base, committed_only=committed_only)
    result: dict[Path, set[int] | None] = {}
    for rel, lines in parse_diff_changed_lines(diff_stdout).items():
        full = (repo / rel).resolve()
        if full.is_file():
            result[full] = lines
    if include_untracked:
        _collect_untracked(repo, result)
    return result


def _walk_directory(root: Path, found: dict[Path, set[int] | None]) -> None:
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            children = sorted(current.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for child in children:
            if child.is_symlink():
                continue
            if child.is_dir() and child.name not in SKIP_DIRS:
                stack.append(child)
            elif child.is_file():
                found[child.resolve()] = None


def discover_path_files(targets: list[str]) -> dict[Path, set[int] | None]:
    found: dict[Path, set[int] | None] = {}
    for raw in targets:
        path = Path(raw)
        if not path.exists():
            raise AuditError(f"path not found: {raw}")
        if path.is_file():
            found[path.resolve()] = None
        else:
            _walk_directory(path, found)
    return found
