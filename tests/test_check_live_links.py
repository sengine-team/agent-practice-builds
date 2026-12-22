from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import override

ROOT = Path(__file__).resolve().parents[1]
WRAPPER = ROOT / "scripts/check-live-links"


class CheckLiveLinksTests(unittest.TestCase):
    """Fixture homes with links, units and uv tools pointing into a fake work tree and into plain copies."""

    home: Path
    tree: Path
    copy: Path

    @override
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR"))
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.home = root / "home"
        self.tree = root / "checkout"
        self.copy = root / "copies/plugin/0d758ba"
        for path in (self.home, self.tree / ".git", self.tree / "plugin", self.copy):
            path.mkdir(parents=True)

    def link(self, rel: str, target: Path) -> Path:
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(target)
        return path

    def write(self, rel: str, text: str) -> Path:
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def run_cli(self, *args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        base = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(self.tree.parent / "elsewhere")}
        return subprocess.run([str(WRAPPER), *args], capture_output=True, text=True, check=False, env={**base, **(env or {})})

    def test_clean_home_and_copied_links_exit_zero(self) -> None:
        self.link(".config/omarchy/plugins/example.copied", self.copy)
        self.link(".local/bin/tool", Path("/usr/bin/env"))
        self.write(".config/systemd/user/copy.service", f"[Service]\nExecStart={self.copy}/run\n")
        proc = self.run_cli("home", str(self.home))
        self.assertEqual((proc.returncode, proc.stdout), (0, ""), proc.stderr)

    def test_reports_links_units_and_editable_uv_tools(self) -> None:
        plugin = self.link(".config/omarchy/plugins/example.linked", self.tree / "plugin")
        nested = self.link(".claude/skills/setup-repo/SKILL.md", self.tree / "SKILL.md")
        unit = self.write(".config/systemd/user/tick.service", "[Service]\nExecStart=-/usr/bin/python3 %h/../checkout/run.py --once\n")
        receipt_tool = self.write(".local/share/uv/tools/aq/uv-receipt.toml", f'[tool]\nrequirements = [{{ name = "aq", editable = "{self.tree}" }}]\n').parent
        direct = '{"url": "file://' + str(self.tree) + '/sub%20dir", "dir_info": {"editable": true}}'
        url_tool = self.write(".local/share/uv/tools/bq/lib/python3.12/site-packages/bq-1.dist-info/direct_url.json", direct).parents[4]
        proc = self.run_cli("home", str(self.home))
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(
            sorted(proc.stdout.splitlines()),
            sorted(
                [
                    f"{plugin} -> {self.tree}/plugin (symlink)",
                    f"{nested} -> {self.tree}/SKILL.md (symlink)",
                    f"{unit} -> {self.tree}/run.py (unit ExecStart)",
                    f"{receipt_tool} -> {self.tree} (editable uv tool)",
                    f"{url_tool} -> {self.tree}/sub dir (editable uv tool)",
                ]
            ),
        )

    def test_repo_filter_reports_only_targets_inside_that_repo(self) -> None:
        other = self.tree.parent / "other"
        (other / ".git").mkdir(parents=True)
        self.link(".local/bin/a", self.tree / "a")
        b = self.link(".local/bin/b", other / "b")
        proc = self.run_cli("home", str(self.home), "--repo", str(other))
        self.assertEqual((proc.returncode, proc.stdout), (1, f"{b} -> {other}/b (symlink)\n"), proc.stderr)

    def test_allow_file_excuses_only_listed_paths_and_needs_a_reason(self) -> None:
        a = self.link(".local/bin/a", self.tree / "a")
        b = self.link(".local/bin/b", self.tree / "b")
        allow = self.write("allow.toml", f'["{a}"]\nreason = "rollout gates changes"\n')
        proc = self.run_cli("home", str(self.home), "--allow-file", str(allow))
        self.assertEqual((proc.returncode, proc.stdout), (1, f"{b} -> {self.tree}/b (symlink)\n"), proc.stderr)
        allow.write_text(f'["{a}"]\n["{b}"]\nreason = "x"\n', encoding="utf-8")
        proc = self.run_cli("home", str(self.home), "--allow-file", str(allow))
        self.assertEqual((proc.returncode, proc.stdout), (2, ""))
        self.assertIn("needs an absolute path key and a reason", proc.stderr)

    def test_default_allow_file_applies_only_to_the_real_home(self) -> None:
        a = self.link(".local/bin/a", self.tree / "a")
        self.write(".config/agent-practice/live-links-allow.toml", f'["{a}"]\nreason = "migrating"\n')
        real = self.run_cli("home", str(self.home), "--repo", str(self.tree), env={"HOME": str(self.home)})
        self.assertEqual((real.returncode, real.stdout), (0, ""), real.stderr)
        other = self.run_cli("home", str(self.home), env={"XDG_CONFIG_HOME": str(self.home / ".config")})
        self.assertEqual((other.returncode, other.stdout), (1, f"{a} -> {self.tree}/a (symlink)\n"), other.stderr)

    @unittest.skipUnless(sys.platform == "linux", "needs Linux procfs")
    def test_real_home_checks_path_and_own_quickshell_processes(self) -> None:
        shell = self.tree / "shell"
        shell.mkdir()
        argv = ["quickshell", "-c", "import sys; sys.stdin.read()", "-n", "-p", str(shell)]
        with subprocess.Popen(argv, executable=sys.executable, stdin=subprocess.PIPE) as fake:
            env = {"HOME": str(self.home), "PATH": f"{self.tree}/bin:{os.environ.get('PATH', '/usr/bin')}"}
            proc = self.run_cli("home", str(self.home), "--repo", str(self.tree), env=env)
            elsewhere = self.run_cli("home", str(self.home), env={"PATH": env["PATH"]})
            fake.communicate(b"")
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn(f"{self.tree}/bin -> {self.tree}/bin (PATH entry)", proc.stdout)
        self.assertIn(f"{shell} -> {shell} (quickshell process {fake.pid})", proc.stdout)
        self.assertEqual((elsewhere.returncode, elsewhere.stdout), (0, ""), elsewhere.stderr)

    def test_usage_errors_exit_two(self) -> None:
        missing = str(self.home / "missing")
        for args in (("home", missing), ("home", str(self.home), "--repo", missing), ("home", str(self.home), "--allow-file", missing), ("away",)):
            with self.subTest(args=args):
                self.assertEqual(self.run_cli(*args).returncode, 2)


if __name__ == "__main__":
    unittest.main()
