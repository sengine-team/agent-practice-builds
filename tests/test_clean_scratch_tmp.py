from __future__ import annotations

import os
import subprocess
import sys
import unittest
from typing import TYPE_CHECKING
from unittest import mock

from scripts import clean_scratch
from scripts.practice_builds.scratch_cleanup import config as clean_scratch_config
from scripts.practice_builds.scratch_cleanup import tmp as clean_scratch_tmp
from scripts.practice_builds.scratch_cleanup.owner import OWNER_MARKER
from scripts.practice_builds.scratch_cleanup.policy import Layout
from scripts.practice_builds.scratch_cleanup.sweep import clean_root

if TYPE_CHECKING:
    from pathlib import Path

if __package__:
    from .clean_scratch_fixture import SCRIPT, CleanScratchCase, write_toml
else:
    from clean_scratch_fixture import SCRIPT, CleanScratchCase, write_toml


@unittest.skipUnless(sys.platform == "linux", "requires Linux process and mount evidence")
class TempRootTests(CleanScratchCase):
    def assert_passes_in_mount_namespace(self, script: str, *args: str | Path) -> None:
        if subprocess.run(["unshare", "-Urm", "true"], capture_output=True, check=False).returncode:
            self.skipTest("no unprivileged mount namespace")
        result = subprocess.run(["unshare", "-Urm", "sh", "-c", script, "mount-test", *args], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_temp_aliases_are_refused_on_every_route(self) -> None:
        # A tmpfs hides the real /tmp inside this namespace before anything is created there.
        script = """
set -eu
mount --make-rprivate /
mount -t tmpfs tmpfs /tmp
mkdir -m 700 /tmp/aoci.box "$1/alias" "$1/inner" "$1/disk/control"
mount --bind /tmp "$1/alias"
mount --bind /tmp/aoci.box "$1/inner"
exec "$2" -B - "$1" "$3" <<'PY'
import contextlib, io, os, subprocess, sys
from pathlib import Path
root, script, kept, failed = Path(sys.argv[1]), Path(sys.argv[2]), Path("/tmp/aoci.box/test_x"), []
sys.path.insert(0, str(Path(script).parents[1]))
from scripts import clean_scratch


def run(fast, disk, *args, subproc=False, **env):
    (root / "alias.toml").write_text(f"[fast_tmp]\\nmax_age_hours = 0\\n{fast}\\n[disk_scratch]\\nmax_age_days = 0\\n{disk}\\n")
    full_env = {"HOME": str(root), **env}
    if subproc:
        subprocess.run([sys.executable, "-B", str(script), "--config", str(root / "alias.toml"), "--apply", *args], env=full_env)
        return
    saved = os.environ.copy()
    os.environ.clear()
    os.environ.update(full_env)
    try:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            clean_scratch.main(["--config", str(root / "alias.toml"), "--apply", *args])
    finally:
        os.environ.clear()
        os.environ.update(saved)
for path in map(str, (root / "inner", root / "alias/aoci.box", root / "alias", "/proc/self/root/tmp", "/tmp")):
    for idx, (args, env) in enumerate((
        (("", ""), {"TMPDIR": path}), (("", "", "--owner", "pane:1"), {"TMPDIR": path}),
        ((f'path = "{path}"', ""), {}), (("", f'path = "{path}"'), {}), (("", ""), {"BUILD_SCRATCH_ROOT": path}),
        (("", "", "--allow", "aoci.*", "--allow", "test_*"), {"TMPDIR": path}),
    )):
        kept.mkdir(parents=True, exist_ok=True)
        for tree in (kept, kept.parent):
            (tree / ".build-scratch-owner").write_text("pane:1")
        run(*args, subproc=(path == "/tmp" and idx == 0), **env)
        if not (kept / ".build-scratch-owner").exists():
            failed.append((args, env))
run("", f'path = "{root}/disk"')
if failed or (root / "disk/control").exists():
    sys.exit(f"DELETED {failed}, or the ordinary control directory was kept")
PY
"""
        self.assert_passes_in_mount_namespace(script, self.root, sys.executable, SCRIPT)

    def test_unreadable_temp_identity_is_refused(self) -> None:
        self.assertFalse(any(map(clean_scratch_tmp.overlaps_tmp, (self.disk, self.disk / "missing"))))
        for owner, name in ((os, "open"), (os.path, "samestat"), (type(self.fast), "stat")):
            with self.subTest(name=name), mock.patch.object(owner, name, side_effect=PermissionError):
                self.assertTrue(clean_scratch_tmp.aliases_tmp(self.disk, self.fast, containing=True))

    def test_temp_root_is_skipped_whole_without_failing(self) -> None:
        candidate = self.stale_dir(self.fast, "aoci.old")
        with mock.patch.object(clean_scratch_tmp, "TMP_ROOT", self.fast), mock.patch.object(clean_scratch, "emit") as emit:
            for args in (["--dry-run"], ["--apply"], ["--apply", "--allow", "aoci.*"]):
                self.assertEqual(clean_scratch.main(["--config", str(self.config), *args]), 0)
                report = emit.call_args.args[0]
                self.assertEqual((report.removed, report.skipped), ([], [{"path": str(self.fast), "reason": "protected-temp-root"}]))
        self.assertTrue(candidate.is_dir())

    def test_root_preflight_before_either_profile_or_owner(self) -> None:
        candidate = self.stale_dir(self.disk, "normal")
        nested = self.fast / "nested"
        nested.mkdir()
        alias = self.root / "tmp-alias"
        alias.symlink_to(nested)
        with mock.patch.object(clean_scratch_tmp, "TMP_ROOT", self.fast), mock.patch("sys.stderr"):
            for args in (("--dry-run",), ("--apply",), ("--apply", "--owner", "dispatch:test")):
                for path in (self.fast, nested, alias):
                    write_toml(self.config, f'[fast_tmp]\npath = "{self.disk}"\nmax_age_hours = 0\n[disk_scratch]\npath = "{path}"\n')
                    self.assertEqual(clean_scratch.main(["--config", str(self.config), *args]), 1)
                    self.assertTrue(candidate.is_dir())
            write_toml(self.config, f'[fast_tmp]\npath = "{nested}"\n[disk_scratch]\npath = "{self.disk}"\n')
            self.assertEqual(clean_scratch.main(["--config", str(self.config), "--apply"]), 1)
            clean_scratch.clean_disk(clean_scratch_config.DiskScratch(self.disk, 0, None), clean_scratch.Report(False))
        self.assertFalse(candidate.exists())

    def test_ancestor_descent_and_owner_markers_cannot_approve_temp(self) -> None:
        candidate = self.fast / "aoci.owner"
        candidate.mkdir(mode=0o700)
        (candidate / OWNER_MARKER).write_text("dispatch:test", encoding="utf-8")
        ancestor = clean_scratch_config.DiskScratch(self.root, 0, None)
        settings = clean_scratch_config.Settings(clean_scratch_config.FastTmp(self.fast, None, None, 0), ancestor)
        with mock.patch.object(clean_scratch_tmp, "TMP_ROOT", self.fast):
            report = clean_scratch.Report(False)
            clean_scratch.clean_owner(settings, "dispatch:test", report)
            clean_root(self.root, 0, None, report, Layout(descend=("fast",)))
        self.assertTrue(candidate.is_dir())
        self.assertIn({"path": str(self.fast), "reason": "protected-temp-root"}, report.skipped)
