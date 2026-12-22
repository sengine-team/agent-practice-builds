from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import override

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/clean_scratch.py"
WRAPPER = ROOT / "scripts/clean-scratch"
INSTALL = ROOT / "install.sh"
HOST_ENV = frozenset({"TMPDIR", "TEMP", "TMP", "BUILD_SCRATCH_ROOT", "XDG_CONFIG_HOME", "HOME"})


def _set_times(path: Path, stamp: float) -> None:
    if os.utime in os.supports_follow_symlinks:
        os.utime(path, (stamp, stamp), follow_symlinks=False)
    elif not path.is_symlink():
        os.utime(path, (stamp, stamp))


def age(path: Path, seconds: float) -> None:
    stamp = time.time() - seconds
    if path.is_dir() and not path.is_symlink():
        for child in path.rglob("*"):
            _set_times(child, stamp)
    _set_times(path, stamp)


def write_toml(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


class CleanScratchCase(unittest.TestCase):
    """Disposable fast and disk roots plus a host.toml that names only them."""

    tmp: tempfile.TemporaryDirectory[str]
    root: Path
    fast: Path
    disk: Path
    config: Path

    @override
    def setUp(self) -> None:
        base = Path(tempfile.gettempdir()).resolve()
        if base.is_relative_to(Path("/tmp").resolve()):
            base = Path.home()
        self.tmp = tempfile.TemporaryDirectory(dir=base)
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.fast = self.root / "fast"
        self.disk = self.root / "disk"
        self.fast.mkdir()
        self.disk.mkdir()
        self.config = self.root / "host.toml"
        write_toml(
            self.config,
            "\n".join(
                [
                    "[fast_tmp]",
                    f'path = "{self.fast.as_posix()}"',
                    "byte_watermark_pct = 100",
                    "inode_watermark_pct = 100",
                    "max_age_hours = 0",
                    "[disk_scratch]",
                    f'path = "{self.disk.as_posix()}"',
                    "max_age_days = 0",
                    "max_size_gb = 100",
                    "",
                ]
            ),
        )

    def isolated_env(self, **overrides: str) -> dict[str, str]:
        """Environment with every host temp, scratch and config root replaced by one under self.root.

        Without this, a fallback to TMPDIR or BUILD_SCRATCH_ROOT would point the cleaner at the
        machine's real /tmp or build scratch, and HOME would point it at the real host.toml.
        """
        merged = {key: value for key, value in os.environ.items() if key not in HOST_ENV}
        merged["HOME"] = str(self.root / "unused-home")
        merged["TMPDIR"] = str(self.root / "unused-tmp")
        merged.update(overrides)
        for key in ("HOME", "TMPDIR"):
            Path(merged[key]).mkdir(exist_ok=True)
        return merged

    def cli_env(self) -> dict[str, str]:
        return self.isolated_env()

    def run_cli(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--config", str(self.config), *args],
            capture_output=True,
            text=True,
            env=self.cli_env(),
            check=False,
        )

    def stale_dir(self, parent: Path, name: str, payload: bytes = b"payload") -> Path:
        path = parent / name
        path.mkdir()
        (path / "data.bin").write_bytes(payload)
        age(path / "data.bin", 3 * 3600)
        age(path, 3 * 3600)
        return path

    def fast_only(self, *lines: str) -> None:
        write_toml(self.config, "\n".join(["[fast_tmp]", f'path = "{self.fast.as_posix()}"', *lines, ""]))
