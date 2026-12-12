from __future__ import annotations

import json
import os
import socket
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


def age(path: Path, seconds: float) -> None:
    stamp = time.time() - seconds
    if path.is_dir() and not path.is_symlink():
        for child in path.rglob("*"):
            os.utime(child, (stamp, stamp), follow_symlinks=False)
    os.utime(path, (stamp, stamp), follow_symlinks=False)


def write_toml(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


class CleanScratchTests(unittest.TestCase):
    tmp: tempfile.TemporaryDirectory[str]
    root: Path
    fast: Path
    disk: Path
    config: Path

    @override
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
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
                    "max_age_hours = 1",
                    "[disk_scratch]",
                    f'path = "{self.disk.as_posix()}"',
                    "max_age_days = 1",
                    "max_size_gb = 100",
                    "",
                ]
            ),
        )

    def run_cli(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        merged = os.environ.copy()
        merged.pop("BUILD_SCRATCH_ROOT", None)
        merged["TMPDIR"] = str(self.root / "unused-tmp")
        Path(merged["TMPDIR"]).mkdir(exist_ok=True)
        if env:
            merged.update(env)
        return subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--config", str(self.config), *args],
            capture_output=True,
            text=True,
            env=merged,
            check=False,
        )

    def stale_dir(self, parent: Path, name: str, payload: bytes = b"payload") -> Path:
        path = parent / name
        path.mkdir()
        (path / "data.bin").write_bytes(payload)
        age(path / "data.bin", 3 * 3600)
        age(path, 3 * 3600)
        return path

    def test_help_and_unknown_flag(self) -> None:
        help_proc = subprocess.run([sys.executable, "-B", str(SCRIPT), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(help_proc.returncode, 0)
        self.assertIn("Usage: clean-scratch", help_proc.stdout + help_proc.stderr)
        for flag in ("--dry-run", "--apply", "--json", "--config"):
            self.assertIn(flag, help_proc.stdout)
        bad = self.run_cli("--nope")
        self.assertEqual(bad.returncode, 2)

    def test_dry_run_is_default_and_keeps_files(self) -> None:
        stale = self.stale_dir(self.fast, "old-run")
        proc = self.run_cli()
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(stale.is_dir())
        self.assertIn("dry-run", proc.stdout)
        self.assertRegex(proc.stdout, r"\d+ bytes")
        self.assertRegex(proc.stdout, r"\d+ inodes")

    def test_apply_removes_stale_dirs_and_reports_reclaimed(self) -> None:
        stale = self.stale_dir(self.disk, "old-build", b"x" * 64)
        age(stale, 2 * 86400)
        fresh = self.disk / "fresh-build"
        fresh.mkdir()
        (fresh / "keep.bin").write_bytes(b"keep")
        proc = self.run_cli("--apply")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(stale.exists())
        self.assertTrue(fresh.is_dir())
        self.assertIn("reclaimed", proc.stdout)
        self.assertNotIn("dry-run", proc.stdout)

    def test_host_toml_and_env_fallbacks(self) -> None:
        missing = self.root / "missing.toml"
        env_fast = self.root / "env-fast"
        env_disk = self.root / "env-disk"
        env_fast.mkdir()
        env_disk.mkdir()
        stale = self.stale_dir(env_fast, "from-env")
        stale_disk = self.stale_dir(env_disk, "from-disk")
        age(stale, 48 * 3600)
        age(stale / "data.bin", 48 * 3600)
        age(stale_disk, 8 * 86400)
        age(stale_disk / "data.bin", 8 * 86400)
        proc = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--config", str(missing), "--apply"],
            capture_output=True,
            text=True,
            env=os.environ | {"TMPDIR": str(env_fast), "BUILD_SCRATCH_ROOT": str(env_disk)},
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(stale.exists())
        self.assertFalse(stale_disk.exists())
        xdg = self.root / "xdg"
        write_toml(
            xdg / "agent-practice" / "host.toml",
            f'[fast_tmp]\npath = "{self.fast.as_posix()}"\nmax_age_hours = 1\n',
        )
        stale_xdg = self.stale_dir(self.fast, "from-xdg")
        proc = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--apply"],
            capture_output=True,
            text=True,
            env={k: v for k, v in os.environ.items() if k not in {"TMPDIR", "BUILD_SCRATCH_ROOT", "XDG_CONFIG_HOME"}}
            | {"XDG_CONFIG_HOME": str(xdg), "HOME": str(self.root / "home")},
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(stale_xdg.exists())
        home = self.root / "home-default"
        write_toml(
            home / ".config" / "agent-practice" / "host.toml",
            f'[fast_tmp]\npath = "{self.fast.as_posix()}"\nmax_age_hours = 1\n',
        )
        stale_home = self.stale_dir(self.fast, "from-home")
        proc = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--apply"],
            capture_output=True,
            text=True,
            env={k: v for k, v in os.environ.items() if k not in {"TMPDIR", "BUILD_SCRATCH_ROOT", "XDG_CONFIG_HOME"}}
            | {"HOME": str(home)},
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(stale_home.exists())
        wrap = subprocess.run([str(WRAPPER), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(wrap.returncode, 0, wrap.stderr)
        self.assertIn("Usage: clean-scratch", wrap.stdout)

    def test_active_pid_lock_is_refused(self) -> None:
        live = self.stale_dir(self.fast, "live-run")
        (live / "lock").write_text(f"{os.getpid()}\n", encoding="utf-8")
        age(live, 3 * 3600)
        proc = self.run_cli("--apply")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(live.is_dir())
        self.assertIn("active", proc.stdout.lower() + proc.stderr.lower())
        if os.name == "posix":
            import fcntl

            locked = self.stale_dir(self.fast, "flock-run")
            fd = os.open(locked, os.O_RDONLY)
            self.addCleanup(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX)
            proc = self.run_cli("--apply")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(locked.is_dir())
            held_root = self.root / "held-root"
            held_root.mkdir()
            nested = self.stale_dir(held_root, "inside-run")
            write_toml(self.config, f'[fast_tmp]\npath = "{held_root.as_posix()}"\nmax_age_hours = 1\n')
            root_fd = os.open(held_root, os.O_RDONLY)
            self.addCleanup(os.close, root_fd)
            fcntl.flock(root_fd, fcntl.LOCK_EX)
            proc = self.run_cli("--apply")
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(nested.is_dir())

    def test_stale_lock_and_socket_from_dead_process_are_removed(self) -> None:
        dead = subprocess.Popen([sys.executable, "-c", "raise SystemExit(0)"])
        dead.wait()
        stale = self.stale_dir(self.fast, "dead-run")
        (stale / "lock").write_text(f"{dead.pid}\n", encoding="utf-8")
        sock_path = stale / "sock"
        if hasattr(socket, "AF_UNIX"):
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.bind(str(sock_path))
            sock.close()
        age(stale, 3 * 3600)
        proc = self.run_cli("--apply")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(stale.exists())

    def test_json_output_reports_bytes_and_inodes(self) -> None:
        self.stale_dir(self.fast, "json-run", b"abcd")
        proc = self.run_cli("--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["dry_run"])
        self.assertGreater(payload["reclaimed_bytes"], 0)
        self.assertGreater(payload["reclaimed_inodes"], 0)
        apply_proc = self.run_cli("--apply", "--json")
        applied = json.loads(apply_proc.stdout)
        self.assertFalse(applied["dry_run"])
        self.assertGreater(applied["reclaimed_bytes"], 0)

    def test_size_pressure_keeps_newer_child_after_oldest_drop(self) -> None:
        older = self.stale_dir(self.disk, "older-build", b"x" * 4096)
        newer = self.stale_dir(self.disk, "newer-build", b"y" * 64)
        age(older, 3 * 86400)
        age(newer, 2 * 86400)
        write_toml(
            self.config,
            "\n".join(
                [
                    "[disk_scratch]",
                    f'path = "{self.disk.as_posix()}"',
                    "max_age_days = 30",
                    "max_size_gb = 0.000001",
                    "",
                ]
            ),
        )
        proc = self.run_cli("--apply")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(older.exists())
        self.assertTrue(newer.exists())

    def test_source_has_no_machine_paths(self) -> None:
        text = SCRIPT.read_text(encoding="utf-8") + WRAPPER.read_text(encoding="utf-8")
        for banned in ("/mnt/build-scratch", "omarchy-main", "/mnt/scratch"):
            self.assertNotIn(banned, text)

    @unittest.skipIf(os.name == "nt", "install.sh needs a POSIX shell")
    def test_install_places_clean_scratch_beside_wait_for_cpu(self) -> None:
        home = self.root / "home"
        env = os.environ | {"HOME": str(home), "XDG_DATA_HOME": str(self.root / "data")}
        dry = subprocess.run(["/bin/sh", str(INSTALL), "--dry-run", "--host", "none"], capture_output=True, text=True, env=env, check=False)
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("clean-scratch", dry.stdout)
        self.assertIn("wait-for-cpu", dry.stdout)
        self.assertFalse((home / ".local/bin/clean-scratch").exists())
        installed = subprocess.run(["/bin/sh", str(INSTALL), "--host", "none"], capture_output=True, text=True, env=env, check=False)
        self.assertEqual(installed.returncode, 0, installed.stderr)
        dest = home / ".local/bin"
        self.assertTrue((dest / "clean-scratch").is_file())
        self.assertTrue((dest / "clean_scratch.py").is_file())
        self.assertTrue((dest / "wait-for-cpu").is_file())
        self.assertTrue(os.access(dest / "clean-scratch", os.X_OK))
        help_installed = subprocess.run([str(dest / "clean-scratch"), "--help"], capture_output=True, text=True, check=False)
        self.assertEqual(help_installed.returncode, 0, help_installed.stderr)
        self.assertIn("Usage: clean-scratch", help_installed.stdout)
