"""Keep the baseline and history file, and revert losing changes with Git."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, cast

from .stats import MetricSpec, PerfError, StatSummary

if TYPE_CHECKING:
    from collections.abc import Sequence


def json_dict(raw: object, label: str) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise PerfError(f"{label} must be a JSON object")
    return {str(k): v for k, v in cast("dict[object, object]", raw).items()}


def json_list(raw: object) -> list[object]:
    if not isinstance(raw, list):
        return []
    return list(cast("list[object]", raw))


def git_output(repo: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-c", "core.quotepath=off", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )


def resolve_state_path(repo: Path, override: str | None) -> Path:
    if override:
        return Path(override).resolve()
    proc = git_output(repo, ["rev-parse", "--git-path", "perf-hillclimb/state.json"])
    if proc.returncode != 0:
        raise PerfError("not a git repository and no --state-file supplied")
    raw = Path(proc.stdout.strip())
    return raw if raw.is_absolute() else (repo / raw).resolve()


def revert_tracked_changes(repo: Path, paths: Sequence[str]) -> list[str]:
    if paths:
        targets = list(paths)
    else:
        diff = git_output(repo, ["diff", "--name-only", "HEAD"])
        if diff.returncode != 0:
            raise PerfError(f"git diff failed during auto-revert: {diff.stderr.strip()}")
        targets = [line.strip() for line in diff.stdout.splitlines() if line.strip()]
    if not targets:
        return []
    checkout = git_output(repo, ["checkout", "HEAD", "--", *targets])
    if checkout.returncode != 0:
        raise PerfError(f"git checkout failed during auto-revert: {checkout.stderr.strip()}")
    return targets


def write_json_atomic(path: Path, payload: dict[str, object]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".perf-state-", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        tmp_path.replace(path)
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        raise PerfError(f"cannot save state file {path}: {exc}") from exc


def read_state(path: Path) -> dict[str, object]:
    if not path.is_file():
        raise PerfError(f"no baseline state at {path}; run 'baseline' first")
    try:
        loaded: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PerfError(f"cannot read state file {path}: {exc}") from exc
    return json_dict(loaded, f"state file {path}")


def stats_from_dict(raw: object) -> StatSummary:
    obj = json_dict(raw, "stats object")
    def num(key: str) -> float:
        val = obj.get(key)
        if isinstance(val, bool) or not isinstance(val, (int, float)):
            raise PerfError(f"invalid numeric field {key!r} in stats")
        return float(val)
    count_val = obj.get("count")
    if isinstance(count_val, bool) or not isinstance(count_val, int):
        raise PerfError("invalid count in stats")
    return StatSummary(count_val, num("min"), num("median"), num("mean"), num("p95"), num("max"), num("stdev"), num("mad"))


def spec_from_state(state: dict[str, object]) -> MetricSpec:
    m = json_dict(state.get("metric"), "metric specification")
    return MetricSpec(
        name=str(m.get("name", "wall_seconds")),
        mode=str(m.get("mode", "wall")),
        direction=str(m.get("direction", "lower")),
        regex=str(m.get("regex", "")),
        json_key=str(m.get("json_key", "")),
    )


def int_field(obj: dict[str, object], key: str, default: int) -> int:
    val = obj.get(key, default)
    if isinstance(val, bool) or not isinstance(val, int):
        raise PerfError(f"invalid integer field {key!r} in state file")
    return val
