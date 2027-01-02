"""Deterministic work-count budget for scripts/audit_tests.py."""

from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import tempfile
from pathlib import Path
from typing import cast
from unittest.mock import patch

from scripts import audit_tests
from tests.perf.support import WorkCounters

SKIPPED_DIRS = ("node_modules/pkg", ".venv/lib", "__pycache__", ".git/hooks")
PY_FILES = 40
TS_FILES = 5
BASH_FILES = 5
TOTAL_TEST_FILES = PY_FILES + TS_FILES + BASH_FILES


def _seed_fixture(repo: Path) -> int:
    tests_dir = repo / "tests"
    tests_dir.mkdir(parents=True)
    expected_bytes = 0
    for idx in range(PY_FILES):
        body = (
            f"def test_case_{idx:02d}():\n"
            f"    assert {idx} + 1 == {idx + 1}\n"
            if idx % 10 != 0
            else f"def test_weak_{idx:02d}():\n    assert check({idx}) is not None\n"
        )
        path = tests_dir / f"test_mod_{idx:02d}.py"
        path.write_text(body, encoding="utf-8")
        expected_bytes += len(body.encode("utf-8"))
    for idx in range(TS_FILES):
        body = f'test("case {idx}", () => {{ expect({idx} + 1).toBe({idx + 1}); }});\n'
        (tests_dir / f"widget_{idx:02d}.test.ts").write_text(body, encoding="utf-8")
        expected_bytes += len(body.encode("utf-8"))
    for idx in range(BASH_FILES):
        body = f'@test "case {idx}" {{\n  run true\n  [ "$status" -eq 0 ]\n}}\n'
        (tests_dir / f"cli_{idx:02d}.bats").write_text(body, encoding="utf-8")
        expected_bytes += len(body.encode("utf-8"))
    (tests_dir / "notes.txt").write_text("ignored non-test text\n", encoding="utf-8")
    (tests_dir / "helper_lib.py").write_text("def helper():\n    return 1\n", encoding="utf-8")
    for rel in SKIPPED_DIRS:
        decoy = repo / rel
        decoy.mkdir(parents=True)
        (decoy / "test_decoy.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    return expected_bytes


def _isolated_env(home: Path) -> dict[str, str]:
    drop = {"AGENT_PRACTICE_SIDECAR", "XDG_CONFIG_HOME", "XDG_STATE_HOME"}
    base = {k: v for k, v in os.environ.items() if k not in drop}
    return base | {"HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_STATE_HOME": str(home / ".state")}


def _verify_and_summarize(rc: int, raw_json: str, counters: WorkCounters, expected_bytes: int) -> dict[str, int]:
    if rc != 0:
        raise AssertionError(f"audit_tests exited with {rc}")
    payload = cast("dict[str, object]", json.loads(raw_json))
    if payload.get("files_scanned") != TOTAL_TEST_FILES:
        raise AssertionError(f"expected {TOTAL_TEST_FILES} files scanned, got {payload.get('files_scanned')!r}")
    summary = cast("dict[str, object]", payload["summary"])
    if cast("int", summary["total"]) <= 0:
        raise AssertionError("expected seeded findings in audit_tests output")
    counters.assert_seen("listings:.", "listings:tests", "reads:tests/test_mod_00.py", "ast_parses:python")
    snap = counters.snapshot().counts
    for forbidden in ("node_modules", ".venv", "__pycache__", ".git", "notes.txt", "helper_lib.py"):
        if any(forbidden in key for key in snap):
            raise AssertionError(f"scanner touched forbidden path matching {forbidden!r}: {sorted(snap)}")
    bytes_read = sum(v for k, v in snap.items() if k.startswith("bytes_read:"))
    if bytes_read != expected_bytes:
        raise AssertionError(f"expected {expected_bytes} bytes read, got {bytes_read}")
    return {
        "ast.parses": snap.get("ast_parses:python", 0),
        "bytes.read": bytes_read,
        "dirs.listed": sum(v for k, v in snap.items() if k.startswith("listings:")),
        "files.read": sum(v for k, v in snap.items() if k.startswith("reads:")),
    }


def measure() -> dict[str, int]:
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        base = Path(tmp).resolve()
        repo, home = base / "repo", base / "home"
        home.mkdir()
        expected_bytes = _seed_fixture(repo)
        counters = WorkCounters(root=repo)
        real_iterdir, real_read_text, real_ast_parse = Path.iterdir, Path.read_text, ast.parse

        def counted_iterdir(path: Path) -> list[Path]:
            resolved = path.resolve()
            if resolved == repo or repo in resolved.parents:
                counters.record("listings", str(resolved.relative_to(repo)) if resolved != repo else ".")
            return list(real_iterdir(path))

        def counted_read_text(path: Path, encoding: str | None = None, errors: str | None = None, newline: str | None = None) -> str:
            text = real_read_text(path, encoding=encoding, errors=errors, newline=newline)
            resolved = path.resolve()
            if resolved == repo or repo in resolved.parents:
                rel = resolved.relative_to(repo).as_posix()
                counters.record("reads", rel)
                counters.record("bytes_read", rel, len(text.encode("utf-8")))
            return text

        def counted_ast_parse(source: str | bytes, filename: str = "<unknown>", mode: str = "exec") -> ast.AST:
            counters.record("ast_parses", "python")
            return real_ast_parse(source, filename=filename, mode=mode)

        stdout = io.StringIO()
        with (
            patch.dict(os.environ, _isolated_env(home), clear=True),
            patch.object(Path, "iterdir", counted_iterdir),
            patch.object(Path, "read_text", counted_read_text),
            patch.object(ast, "parse", counted_ast_parse),
            contextlib.redirect_stdout(stdout),
        ):
            rc = audit_tests.main(["--profile", "audit", "--metrics", "--json", "--exit-zero", str(repo)])
        return _verify_and_summarize(rc, stdout.getvalue(), counters, expected_bytes)


if __name__ == "__main__":
    print(json.dumps(measure(), sort_keys=True))
