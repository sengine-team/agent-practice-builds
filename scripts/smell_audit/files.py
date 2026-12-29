"""Find test files and name their language."""

from __future__ import annotations

import re
from pathlib import Path

SKIP_DIRS = frozenset({".git", ".hg", ".venv", "venv", "node_modules", "target", "dist", "build", "mutants", "__pycache__", ".worktrees", ".tox", ".mypy_cache", ".ruff_cache", ".pytest_cache"})
TS_SUFFIXES = (".test.ts", ".spec.ts", ".test.tsx", ".spec.tsx", ".test.js", ".spec.js", ".test.mjs", ".spec.mjs", ".test.cjs", ".spec.cjs")
TS_EXTS = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"})
BASH_EXTS = frozenset({".sh", ".bash", ".bats"})
RUST_TEST_MARKER_RE = re.compile(r"#\[\s*(?:cfg\(\s*test\s*\)|(?:[\w:]+::)?test\b|rstest\b)")


def _is_rust_test_file(path: Path, explicit: bool, in_tests: bool) -> bool:
    if explicit or in_tests:
        return True
    try:
        return bool(RUST_TEST_MARKER_RE.search(path.read_text(encoding="utf-8", errors="ignore")))
    except OSError:
        return False


def _is_bash_test_file(path: Path, explicit: bool, in_tests: bool) -> bool:
    return explicit or path.suffix.lower() == ".bats" or path.name.startswith("test_") or path.stem.endswith("_test") or in_tests


def classify_file(path: Path, explicit: bool) -> str | None:
    name, suffix = path.name, path.suffix.lower()
    in_tests = "tests" in path.parts or "test" in path.parts
    if suffix == ".py" and (explicit or name.startswith("test_") or name.endswith("_test.py")):
        return "python"
    if suffix in BASH_EXTS and _is_bash_test_file(path, explicit, in_tests):
        return "bash"
    if name.lower().endswith(TS_SUFFIXES) or (explicit and suffix in TS_EXTS):
        return "ts"
    if suffix == ".rs" and _is_rust_test_file(path, explicit, in_tests):
        return "rust"
    return None


def _walk_filtered(root: Path) -> list[tuple[Path, list[str]]]:
    entries: list[tuple[Path, list[str]]] = []
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            children = sorted(current.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        dirs = [c.name for c in children if not c.is_symlink() and c.is_dir() and c.name not in SKIP_DIRS]
        files = [c.name for c in children if not c.is_symlink() and c.is_file()]
        entries.append((current, files))
        stack.extend(current / dname for dname in reversed(dirs))
    return entries


def _maybe_add(candidate: Path, explicit: bool, langs: set[str] | None, seen: set[Path], found: list[tuple[Path, str]]) -> None:
    lang = classify_file(candidate, explicit=explicit)
    resolved = candidate.resolve()
    if lang and (not langs or lang in langs) and resolved not in seen:
        seen.add(resolved)
        found.append((candidate, lang))


def discover_test_files(targets: list[str], langs: set[str] | None) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    seen: set[Path] = set()
    for raw in targets or ["."]:
        target = Path(raw)
        if not target.exists():
            raise FileNotFoundError(f"path not found: {raw}")
        if target.is_file():
            _maybe_add(target, True, langs, seen, found)
            continue
        for current, files in _walk_filtered(target):
            for fname in files:
                _maybe_add(current / fname, False, langs, seen, found)
    return sorted(found, key=lambda pair: pair[0].as_posix())
