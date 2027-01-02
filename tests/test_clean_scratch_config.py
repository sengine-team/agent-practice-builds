from __future__ import annotations

import os
import subprocess
import sys
import time
from unittest import mock

from scripts import clean_scratch
from scripts.practice_builds.scratch_cleanup import config as clean_scratch_config

if __package__:
    from .clean_scratch_fixture import (
        SCRIPT,
        WRAPPER,
        CleanScratchCase,
        age,
        write_toml,
    )
else:
    from clean_scratch_fixture import SCRIPT, WRAPPER, CleanScratchCase, age, write_toml


class CleanScratchConfigTests(CleanScratchCase):
    def test_rejects_nonfinite_limits(self) -> None:
        for raw in ("nan", "inf", "-inf", "1e999"):
            with self.subTest(raw=raw), self.assertRaises(clean_scratch_config.CleanError):
                clean_scratch_config.as_float(raw, "disk_scratch.max_age_days")

    def test_host_toml_and_env_fallbacks(self) -> None:
        missing = self.root / "missing.toml"
        env_fast = self.root / "env-fast"
        env_disk = self.root / "env-disk"
        env_fast.mkdir()
        env_disk.mkdir()
        stale = self.stale_dir(env_fast, "from-env")
        stale_disk = self.stale_dir(env_disk, "from-disk")
        kept_disk = self.stale_dir(env_disk, "ten-days")
        age(kept_disk, -10 * 86400)
        with (
            mock.patch.dict(os.environ, self.isolated_env(TMPDIR=str(env_fast), BUILD_SCRATCH_ROOT=str(env_disk)), clear=True),
            mock.patch.object(time, "time", return_value=time.time() + 15 * 86400),
        ):
            settings = clean_scratch_config.load_settings(missing)
            report = clean_scratch.Report(dry_run=False)
            clean_scratch.clean_fast(settings.fast_tmp, report)
            clean_scratch.clean_disk(settings.disk_scratch, report)
        self.assertFalse(stale.exists())
        self.assertTrue(kept_disk.is_dir())
        self.assertFalse(stale_disk.exists())
        xdg = self.root / "xdg"
        write_toml(
            xdg / "agent-practice" / "host.toml",
            f'[fast_tmp]\npath = "{self.fast.as_posix()}"\nmax_age_hours = 0\n',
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
            f'[fast_tmp]\npath = "{self.fast.as_posix()}"\nmax_age_hours = 0\n',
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
            f'max_cpu_pct = 95\nmax_ram_pct = 90\nmax_gpu_pct = 90\n\n[fast_tmp]\npath = "{self.fast.as_posix()}"\nmax_age_hours = 0\n',
        )
        proc = self.run_cli("--apply")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertFalse(stale.exists())
        for idx, bad_line in enumerate((
            "not-a-setting",
            "= 95",
            "max_cpu_pct =",
            'fast_tmp.path = "/tmp"',
            'fast_tmp = { path = "/tmp" }',
            '[fast_tmp] path = "/tmp"',
        )):
            write_toml(self.config, f'{bad_line}\n[fast_tmp]\npath = "{self.fast.as_posix()}"\n')
            if idx == 0:
                bad = self.run_cli()
                self.assertEqual(bad.returncode, 1, bad_line)
                self.assertIn("invalid host.toml line", bad.stderr)
            else:
                with self.assertRaisesRegex(clean_scratch_config.CleanError, "invalid host.toml line"):
                    clean_scratch_config.load_settings(self.config)
        write_toml(self.config, '[[offload]]\nname = "peer"\n[[\tdisk_scratch ]]\npath = "/unused"\n')
        self.assertIn("only one [disk_scratch] table is supported", self.run_cli().stderr)
