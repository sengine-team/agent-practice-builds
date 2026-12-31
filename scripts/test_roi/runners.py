"""Live test-runner timing adapters for pytest, unittest, vitest/jest, cargo, bats, and bash."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import cast

from . import parsers
from .model import TestTiming, TimingReport, build_timing_report

_BASH_SKIP_DIRS = frozenset({".git", ".hg", ".venv", "venv", "node_modules", "target", "dist", "build", "__pycache__", ".worktrees"})

_UNITTEST_HARNESS = """
import inspect, json, os, sys, time, unittest
start_dir = sys.argv[1]
repo = os.path.abspath(sys.argv[2])
loader = unittest.TestLoader()
suite = loader.discover(start_dir)
records = []

class TimedResult(unittest.TestResult):
    def startTest(self, test):
        super().startTest(test)
        self._t0 = time.perf_counter()
    def _record(self, test, outcome):
        dt = time.perf_counter() - getattr(self, "_t0", time.perf_counter())
        try:
            src = inspect.getsourcefile(test.__class__) or "<unknown>"
            rel = os.path.relpath(os.path.abspath(src), repo).replace("\\\\", "/")
        except Exception:
            rel = test.__class__.__module__.replace(".", "/") + ".py"
        records.append({"file": rel, "name": test.id(), "duration_s": round(dt, 6), "outcome": outcome})
    def addSuccess(self, test):
        super().addSuccess(test)
        self._record(test, "passed")
    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._record(test, "failed")
    def addError(self, test, err):
        super().addError(test, err)
        self._record(test, "failed")
    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._record(test, "skipped")

res = TimedResult()
suite.run(res)
print(json.dumps(records))
"""


def _run_unittest(repo: Path, extra_args: list[str], timeout: float) -> TimingReport:
    start_dir = extra_args[0] if extra_args else "tests"
    env = os.environ | {"PYTHONPATH": f"{repo}{os.pathsep}{os.environ.get('PYTHONPATH', '')}".rstrip(os.pathsep)}
    proc = subprocess.run([sys.executable, "-B", "-c", _UNITTEST_HARNESS, start_dir, str(repo)], cwd=repo, env=env, capture_output=True, text=True, timeout=timeout, check=False)
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        raise RuntimeError(f"unittest timing produced no output (rc={proc.returncode}): {proc.stderr.strip()}")
    raw = cast("list[dict[str, object]]", json.loads(lines[-1]))
    tests = [TestTiming(file=str(r.get("file", "<unknown>")), name=str(r.get("name", "<unnamed>")), duration_s=float(cast("float | int", r.get("duration_s", 0.0))), outcome=str(r.get("outcome", "passed")), call_s=float(cast("float | int", r.get("duration_s", 0.0)))) for r in raw]
    return build_timing_report("unittest", tests)


def _run_pytest(repo: Path, extra_args: list[str], cmd_override: str | None, timeout: float) -> TimingReport:
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        xml_path = Path(tmp) / "junit.xml"
        base = shlex.split(cmd_override) if cmd_override else [sys.executable, "-B", "-m", "pytest"]
        cmd = [*base, f"--junitxml={xml_path}", *extra_args]
        proc = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=timeout, check=False)
        if not xml_path.is_file():
            raise RuntimeError(f"pytest did not write JUnit XML (rc={proc.returncode}): {proc.stderr.strip()}")
        return parsers.parse_junit_xml(xml_path.read_text(encoding="utf-8", errors="replace"), runner="pytest")


def _run_js(runner: str, repo: Path, extra_args: list[str], cmd_override: str | None, timeout: float) -> TimingReport:
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as tmp:
        out_path = Path(tmp) / "results.json"
        if cmd_override:
            cmd = [*shlex.split(cmd_override), *extra_args]
        elif runner == "vitest":
            cmd = ["npx", "vitest", "run", "--reporter=json", f"--outputFile={out_path}", *extra_args]
        else:
            cmd = ["npx", "jest", "--json", f"--outputFile={out_path}", *extra_args]
        proc = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=timeout, check=False)
        raw_text = out_path.read_text(encoding="utf-8", errors="replace") if out_path.is_file() else proc.stdout
        if not raw_text.strip().startswith("{"):
            raise RuntimeError(f"{runner} did not emit JSON (rc={proc.returncode}): {proc.stderr.strip()}")
        return parsers.parse_vitest_json(cast("dict[str, object]", json.loads(raw_text)), runner=runner)


def _run_cargo(repo: Path, extra_args: list[str], cmd_override: str | None, timeout: float) -> TimingReport:
    cmd = [*shlex.split(cmd_override), *extra_args] if cmd_override else ["cargo", "test", *extra_args, "--", "-Z", "unstable-options", "--report-time"]
    proc = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=timeout, check=False)
    if proc.returncode != 0 and not cmd_override and "unstable" in proc.stderr:
        proc = subprocess.run(["cargo", "test", *extra_args], cwd=repo, capture_output=True, text=True, timeout=timeout, check=False)
    return parsers.parse_cargo_output(proc.stdout)


def _run_bats(repo: Path, extra_args: list[str], cmd_override: str | None, timeout: float) -> TimingReport:
    cmd = [*shlex.split(cmd_override), *extra_args] if cmd_override else ["bats", "--timing", *(extra_args or ["tests"])]
    proc = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=timeout, check=False)
    return parsers.parse_bats_output(proc.stdout)


def _is_bash_test_script(path: Path) -> bool:
    stem = path.stem.lower()
    return path.suffix.lower() in {".bash", ".sh"} and (stem.startswith(("test-", "test_")) or stem.endswith(("-test", "_test")))


def _expand_bash_target(target: Path) -> list[Path]:
    if not target.exists():
        raise RuntimeError(f"bash test path not found: {target}")
    if target.is_file():
        return [target]
    return sorted(p for p in target.rglob("*") if p.is_file() and not (set(p.parts) & _BASH_SKIP_DIRS) and _is_bash_test_script(p))


def _discover_bash_scripts(repo: Path, extra_args: list[str]) -> list[Path]:
    roots = [Path(arg) if Path(arg).is_absolute() else repo / arg for arg in extra_args] if extra_args else [repo / "tests" if (repo / "tests").is_dir() else repo]
    scripts: list[Path] = []
    seen: set[Path] = set()
    for target in roots:
        for script in _expand_bash_target(target):
            resolved = script.resolve()
            if resolved not in seen:
                seen.add(resolved)
                scripts.append(resolved)
    if not scripts:
        raise RuntimeError(f"bash timing found no test scripts under {', '.join(str(r) for r in roots)}")
    return scripts


def _run_bash(repo: Path, extra_args: list[str], cmd_override: str | None, timeout: float) -> TimingReport:
    repo_root = repo.resolve()
    prefix = shlex.split(cmd_override) if cmd_override else ["bash"]
    deadline = time.perf_counter() + timeout
    tests: list[TestTiming] = []
    for script in _discover_bash_scripts(repo_root, extra_args):
        remaining = deadline - time.perf_counter()
        if remaining <= 0:
            raise RuntimeError(f"bash timing exceeded timeout ({timeout}s) before {script.name}")
        t0 = time.perf_counter()
        proc = subprocess.run([*prefix, str(script)], cwd=repo_root, capture_output=True, text=True, timeout=remaining, check=False)
        dt = round(time.perf_counter() - t0, 6)
        rel = script.relative_to(repo_root).as_posix() if script.is_relative_to(repo_root) else script.as_posix()
        tests.append(TestTiming(file=rel, name=script.name, duration_s=dt, outcome="passed" if proc.returncode == 0 else "failed", call_s=dt))
    return build_timing_report("bash", tests)


def run_timing(runner: str, repo: Path, extra_args: list[str], cmd_override: str | None = None, timeout: float = 600.0) -> TimingReport:
    if runner == "unittest":
        return _run_unittest(repo, extra_args, timeout)
    if runner == "pytest":
        return _run_pytest(repo, extra_args, cmd_override, timeout)
    if runner in {"vitest", "jest"}:
        return _run_js(runner, repo, extra_args, cmd_override, timeout)
    if runner == "cargo":
        return _run_cargo(repo, extra_args, cmd_override, timeout)
    if runner == "bats":
        return _run_bats(repo, extra_args, cmd_override, timeout)
    if runner == "bash":
        return _run_bash(repo, extra_args, cmd_override, timeout)
    raise ValueError(f"unsupported runner: {runner}")
