"""Run one proof block in a private scratch directory."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:

    from .parsing import ProofBlock


@dataclass(frozen=True)
class BlockResult:
    block: ProofBlock
    status: str
    returncode: int | None
    duration_s: float
    stdout: str
    stderr: str
    scratch_dir: str | None


def resolve_scratch_base(scratch_root: Path | None) -> Path | None:
    if scratch_root is not None:
        scratch_root.mkdir(parents=True, exist_ok=True)
        return scratch_root
    env_root = os.environ.get("BUILD_SCRATCH_ROOT")
    return Path(env_root) if env_root and Path(env_root).is_dir() else None


def _decode_stream(data: bytes | str | None) -> str:
    return data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data or ""


def _physical(path: Path) -> str:
    if os.name == "posix":
        return os.path.realpath(path)
    return subprocess.run(["sh", "-c", 'CDPATH=; cd -- "$1" && pwd -P', "sh", str(path)], capture_output=True, text=True, check=True).stdout.strip()


@dataclass(frozen=True)
class ProofSettings:
    """What every proof block of one run shares."""

    repo_root: Path
    timeout: float
    scratch_base: Path | None
    keep_scratch: bool
    sidecar_root: Path | None = None


def _proof_command(block: ProofBlock, script: Path) -> list[str]:
    if block.lang.lower() != "bash":
        return ["sh", "-eu", str(script)]
    # Windows searches System32 (WSL) before PATH when given a bare bash name.
    return [shutil.which("bash") or "bash", "-euo", "pipefail", str(script)]


def _proof_environment(block: ProofBlock, settings: ProofSettings, scratch: Path) -> dict[str, str]:
    repo = _physical(settings.repo_root)
    env = os.environ | {
        "REPO_ROOT": repo,
        "SCRATCH_DIR": _physical(scratch),
        "EVIDENCE_DIR": _physical(scratch / "evidence"),
        "TMPDIR": _physical(scratch / "tmp"),
        "FEATURE_FILE": block.path,
        "FEATURE_IDS": ",".join(block.feature_ids),
    }
    if settings.sidecar_root is not None:
        env |= {"APP_ROOT": repo, "SIDECAR_ROOT": _physical(settings.sidecar_root)}
    return env


def execute_proof_block(block: ProofBlock, settings: ProofSettings) -> BlockResult:
    scratch = Path(tempfile.mkdtemp(prefix="verify-feature-", dir=settings.scratch_base))
    started, kept = time.monotonic(), str(scratch) if settings.keep_scratch else None
    try:
        for name in ("tmp", "evidence"):
            (scratch / name).mkdir()
        script = scratch / ".proof.sh"
        script.write_text(block.body.removesuffix("\n") + "\n", encoding="utf-8", newline="\n")
        command, env = _proof_command(block, script), _proof_environment(block, settings, scratch)
        try:
            proc = subprocess.run(command, cwd=scratch, env=env, capture_output=True, text=True, timeout=settings.timeout)
            return BlockResult(block, "pass" if proc.returncode == 0 else "fail", proc.returncode, time.monotonic() - started, proc.stdout, proc.stderr, kept)
        except subprocess.TimeoutExpired as exc:
            return BlockResult(block, "fail", 124, time.monotonic() - started, _decode_stream(exc.stdout), f"timed out after {settings.timeout}s\n{_decode_stream(exc.stderr)}".strip(), kept)
    finally:
        if not settings.keep_scratch:
            shutil.rmtree(scratch, ignore_errors=True)
