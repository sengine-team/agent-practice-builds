from __future__ import annotations

import hashlib
import shutil
import subprocess
import unittest

from tests.install_fixture import INSTALL, InstallFixture

SCRIPTS = INSTALL.parent / "scripts"


class DroppedHelperTests(InstallFixture):
    def test_dropped_helpers_go_only_when_their_content_is_known(self) -> None:
        shutil.copytree(SCRIPTS, scripts := self.root / "scripts")
        known = b"print('installed by an earlier version')\n"
        names = ("heavy_lane.py", "clean_scratch_cli.py", "clean_scratch_tmp.py", "clean_scratch_mounts.py")
        with (scripts / "dropped-helpers.sha256").open("a", encoding="utf-8") as listed:
            listed.writelines(f"{hashlib.sha256(known).hexdigest()}  {name}\n" for name in names)
        (dest := self.root / "bin with space").mkdir()
        removed, edited, linked, folder = (dest / name for name in names)
        removed.write_bytes(known)
        edited.write_bytes(known + b"# mine\n")
        (own := self.root / "own.py").write_bytes(known)
        linked.symlink_to(own)
        folder.mkdir()
        (stranger := dest / "clean_scratch_extra.py").write_bytes(known)
        result = subprocess.run(["sh", str(scripts / "install-helper-package"), "--remove-dropped", str(dest)], capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(removed.exists())
        self.assertEqual((edited.read_bytes(), linked.is_symlink(), own.read_bytes(), folder.is_dir(), stranger.read_bytes()), (known + b"# mine\n", True, known, True, known))
        for kept in (edited, linked, folder):
            self.assertEqual(result.stderr.count(f"left in place: {kept}"), 1, result.stderr)
        self.assertNotIn(str(stranger), result.stderr)

    def test_both_installers_check_for_dropped_helpers(self) -> None:
        (dest := self.root / "home/.local/bin").mkdir(parents=True)
        (kept := dest / "heavy_lane.py").write_text("not from this package\n")
        for command in (["./install.sh", "--host", "none"], ["just", "install-cpu-gate"]):
            result = self.run_installer(command)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"left in place: {kept}", result.stderr)
            self.assertEqual(kept.read_text(), "not from this package\n")


if __name__ == "__main__":
    unittest.main()
