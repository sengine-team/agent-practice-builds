from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import unittest
from typing import TYPE_CHECKING

from scripts import clean_scratch

if TYPE_CHECKING:
    from pathlib import Path

if __package__:
    from .clean_scratch_fixture import (
        INSTALL,
        SCRIPT,
        WRAPPER,
        CleanScratchCase,
        age,
        write_toml,
    )
else:
    from clean_scratch_fixture import (
        INSTALL,
        SCRIPT,
        WRAPPER,
        CleanScratchCase,
        age,
        write_toml,
    )


class CleanScratchTests(CleanScratchCase):
    def test_help_and_unknown_flag(self) -> None:
        help_proc = subprocess.run(
            [sys.executable, "-B", str(SCRIPT), "--help"], capture_output=True, text=True, env=self.cli_env(), check=False
        )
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
            env=self.isolated_env(TMPDIR=str(env_fast), BUILD_SCRATCH_ROOT=str(env_disk)),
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
            env=self.isolated_env(XDG_CONFIG_HOME=str(xdg), HOME=str(self.root / "home")),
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
            env=self.isolated_env(HOME=str(home)),
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(stale_home.exists())
        if os.name == "posix":
            wrap = subprocess.run([str(WRAPPER), "--help"], capture_output=True, text=True, env=self.cli_env(), check=False)
            self.assertEqual(wrap.returncode, 0, wrap.stderr)
            self.assertIn("Usage: clean-scratch", wrap.stdout)

    def test_ignores_top_level_host_toml_keys_and_rejects_malformed_lines(self) -> None:
        stale = self.stale_dir(self.fast, "top-level-ok")
        write_toml(
            self.config,
            f'max_cpu_pct = 95\nmax_ram_pct = 90\nmax_gpu_pct = 90\n\n[fast_tmp]\npath = "{self.fast.as_posix()}"\nmax_age_hours = 1\n',
        )
        proc = self.run_cli("--apply")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(stale.exists())
        for bad_line in (
            "not-a-setting",
            "= 95",
            "max_cpu_pct =",
            'fast_tmp.path = "/tmp"',
            'fast_tmp = { path = "/tmp" }',
            '[fast_tmp] path = "/tmp"',
        ):
            write_toml(self.config, f'{bad_line}\n[fast_tmp]\npath = "{self.fast.as_posix()}"\n')
            bad = self.run_cli()
            self.assertEqual(bad.returncode, 1, bad_line)
            self.assertIn("invalid host.toml line", bad.stderr)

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

    def test_manifest_lockfiles_do_not_trigger_active_pid_skip(self) -> None:
        uv_dir = self.stale_dir(self.fast, "uv-repo")
        (uv_dir / "uv.lock").write_text("version = 1\nrevision = 3\n", encoding="utf-8")
        age(uv_dir, 3 * 3600)
        cargo_dir = self.stale_dir(self.fast, "cargo-repo")
        (cargo_dir / "Cargo.lock").write_text(f"# generated\nversion = {os.getpid()}\n", encoding="utf-8")
        age(cargo_dir, 3 * 3600)
        named_lock_dir = self.stale_dir(self.fast, "named-lock")
        (named_lock_dir / "worker.lock").write_text(f"{os.getpid()}\n", encoding="utf-8")
        age(named_lock_dir, 3 * 3600)
        non_pid_lock_dir = self.stale_dir(self.fast, "non-pid-lock")
        (non_pid_lock_dir / "lock").write_text(f"version = {os.getpid()}\n", encoding="utf-8")
        age(non_pid_lock_dir, 3 * 3600)
        top_uv = self.fast / "uv.lock"
        top_uv.write_text("version = 1\n", encoding="utf-8")
        age(top_uv, 3 * 3600)
        live_pid_dir = self.stale_dir(self.fast, "live-pidfile")
        (live_pid_dir / "worker.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")
        age(live_pid_dir, 3 * 3600)
        flocked_dir: Path | None = None
        if os.name == "posix":
            import fcntl

            flocked_dir = self.stale_dir(self.fast, "flocked-file")
            lock_file = flocked_dir / "worker.lock"
            lock_file.write_text("", encoding="utf-8")
            age(flocked_dir, 3 * 3600)
            fd = os.open(lock_file, os.O_RDONLY)
            self.addCleanup(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX)
        proc = self.run_cli("--apply", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        reasons = {item["path"]: item["reason"] for item in payload["skipped"]}
        for gone in (uv_dir, cargo_dir, named_lock_dir, non_pid_lock_dir, top_uv):
            self.assertFalse(gone.exists(), f"expected {gone.name} removed, skipped={reasons.get(str(gone))}")
        self.assertTrue(live_pid_dir.is_dir())
        self.assertEqual(reasons[str(live_pid_dir)], "active-pid")
        if flocked_dir is not None:
            self.assertTrue(flocked_dir.is_dir())
            self.assertIn(reasons[str(flocked_dir)], {"active-lock", "skipped-in-use"})
            self.assertEqual(clean_scratch.active_reason(flocked_dir), "active-lock")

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
        env = self.isolated_env(HOME=str(home), XDG_DATA_HOME=str(self.root / "data"))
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
        help_installed = subprocess.run(
            [str(dest / "clean-scratch"), "--help"], capture_output=True, text=True, env=env, check=False
        )
        self.assertEqual(help_installed.returncode, 0, help_installed.stderr)
        self.assertIn("Usage: clean-scratch", help_installed.stdout)
