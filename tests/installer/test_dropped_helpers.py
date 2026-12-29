from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import unittest
from typing import TYPE_CHECKING

from tests.install_fixture import INSTALL, InstallFixture

if TYPE_CHECKING:
    from pathlib import Path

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

    def remove_known(self, scripts: Path, dest: Path, known: bytes, path: str = "") -> str:
        shutil.copytree(SCRIPTS, scripts)
        with (scripts / "dropped-helpers.sha256").open("a", encoding="utf-8") as listed:
            listed.write(f"{hashlib.sha256(known).hexdigest()}  heavy_lane.py\n")
        env = os.environ | {"PATH": f"{path}{os.pathsep}{os.environ['PATH']}"}
        result = subprocess.run(["sh", str(scripts / "install-helper-package"), "--remove-dropped", str(dest)], env=env, capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stderr

    def test_an_edit_made_after_the_check_is_kept(self) -> None:
        (dest := self.root / "dest").mkdir()
        (helper := dest / "heavy_lane.py").write_bytes(known := b"old\n")
        (fake := self.root / "fake").mkdir()
        wrapper = fake / "python3"
        wrapper.write_text(f'#!/bin/sh\n"{sys.executable}" "$@"\n[ -e "{fake}/done" ] || {{ : >"{fake}/done"; echo mine >>"{helper}"; }}\n')
        wrapper.chmod(0o755)
        stderr = self.remove_known(self.root / "scripts", dest, known, str(fake))
        self.assertEqual({path.name: path.read_bytes() for path in dest.iterdir()}, {"heavy_lane.py": b"old\nmine\n"})
        self.assertIn(f"left in place: {helper}", stderr)

    def test_a_killed_run_loses_nothing(self) -> None:
        known, held = b"old\n", ".heavy_lane.py.removing"
        cases: tuple[tuple[dict[str, bytes], dict[str, bytes]], ...] = (
            ({held: known}, {}),
            ({held: known, "heavy_lane.py": b"newer"}, {"heavy_lane.py": b"newer"}),
            ({held: b"mine"}, {"heavy_lane.py": b"mine"}),
            ({held: b"mine", "heavy_lane.py": b"mine"}, {"heavy_lane.py": b"mine"}),
            ({held: b"mine", "heavy_lane.py": b"newer"}, {held: b"mine", "heavy_lane.py": b"newer"}),
        )
        for index, (before, after) in enumerate(cases):
            with self.subTest(before=before):
                (dest := self.root / f"bin{index}").mkdir()
                for name, content in before.items():
                    (dest / name).write_bytes(content)
                stderr = self.remove_known(self.root / f"scripts{index}", dest, known)
                self.assertEqual({path.name: path.read_bytes() for path in dest.iterdir()}, after)
                for name in after:
                    self.assertIn(f"left in place: {dest / name}\n", stderr)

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
