from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import final, override

ROOT = Path(__file__).resolve().parents[1]
INIT_SCRIPT = ROOT / "scripts/init_sidecar.py"
INIT_WRAPPER = ROOT / "scripts/init-sidecar"
VERIFY_SCRIPT = ROOT / "scripts/verify_features.py"
DRIFT_SCRIPT = ROOT / "scripts/feature_drift.py"
AUDIT_SCRIPT = ROOT / "scripts/audit_tests.py"
INSTALL = ROOT / "install.sh"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


def _seed_upstream_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "user.name", "Test User")
    (path / "app.py").write_text("def greet() -> str:\n    return 'hello'\n", encoding="utf-8")
    tests_dir = path / "tests"
    tests_dir.mkdir()
    (tests_dir / "test_app.py").write_text(
        "import unittest\nfrom app import greet\n\n\nclass AppTests(unittest.TestCase):\n    def test_greet(self) -> None:\n        self.assertEqual(greet(), 'hello')\n",
        encoding="utf-8",
    )
    cli = path / "demo-cli"
    cli.write_text("#!/bin/sh\nprintf 'Usage: demo-cli [--verbose]\\n'\n", encoding="utf-8")
    cli.chmod(0o755)
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "initial upstream commit")
    return path


def _clean_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in {"AGENT_PRACTICE_SIDECAR", "GIT_DIR", "GIT_COMMON_DIR", "BUILD_SCRATCH_ROOT"}}
    if extra:
        env.update(extra)
    return env


@final
class SidecarBuildTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self.addCleanup((temp := tempfile.TemporaryDirectory()).cleanup)
        self.tmp = Path(temp.name).resolve()
        self.upstream = _seed_upstream_repo(self.tmp / "vendor-app")
        self.sidecar = self.tmp / "vendor-app-build"

    def _run(self, cmd: list[str], *, cwd: Path | None = None, extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(cmd, cwd=cwd or self.tmp, env=_clean_env(extra), capture_output=True, text=True, check=False)

    def test_init_sidecar_layout_and_empty_upstream_status(self) -> None:
        proc = self._run(["python3", "-B", str(INIT_SCRIPT), str(self.upstream), str(self.sidecar), "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(Path(data["upstream_repo"]), self.upstream)
        self.assertEqual(Path(data["sidecar_dir"]), self.sidecar)
        pointer = self.upstream / ".git" / "info" / "agent-practice-sidecar"
        self.assertTrue(pointer.is_file())
        self.assertEqual(pointer.read_text(encoding="utf-8").strip(), str(self.sidecar))
        self.assertTrue((self.sidecar / "sidecar.toml").is_file())
        self.assertTrue((self.sidecar / "justfile").is_file())
        self.assertTrue((self.sidecar / "scripts/with-build-scratch").is_file())
        self.assertTrue((self.sidecar / "scripts/clean-build-scratch").is_file())
        self.assertTrue((self.sidecar / "docs/features/README.md").is_file())
        self.assertTrue((self.sidecar / ".agents/skills/verify-app/SKILL.md").is_file())
        self.assertEqual(_git(self.upstream, "status", "--porcelain").stdout, "")

    def test_init_sidecar_validation_and_dirty_refusal(self) -> None:
        missing = self._run(["python3", "-B", str(INIT_SCRIPT), str(self.tmp / "absent"), str(self.sidecar)])
        self.assertEqual(missing.returncode, 2)
        self.assertIn("missing APP_ROOT", missing.stderr)

        not_dir = self.tmp / "a-file"
        not_dir.write_text("x\n", encoding="utf-8")
        bad_dir = self._run(["python3", "-B", str(INIT_SCRIPT), str(not_dir), str(self.sidecar)])
        self.assertEqual(bad_dir.returncode, 2)
        self.assertIn("APP_ROOT is not a directory", bad_dir.stderr)

        inside = self._run(["python3", "-B", str(INIT_SCRIPT), str(self.upstream), str(self.upstream / "nested")])
        self.assertEqual(inside.returncode, 2)
        self.assertIn("must be outside APP_ROOT", inside.stderr)

        enclosing = self._run(["python3", "-B", str(INIT_SCRIPT), str(self.upstream), str(self.tmp)])
        self.assertEqual(enclosing.returncode, 2)
        self.assertIn("must not enclose APP_ROOT", enclosing.stderr)

        file_sc = self._run(["python3", "-B", str(INIT_SCRIPT), str(self.upstream), str(not_dir)])
        self.assertEqual(file_sc.returncode, 2)
        self.assertIn("sidecar_dir is not a directory", file_sc.stderr)

        (self.upstream / "untracked.txt").write_text("dirty\n", encoding="utf-8")
        dirty = self._run(["python3", "-B", str(INIT_SCRIPT), str(self.upstream), str(self.sidecar), "--require-clean"])
        self.assertEqual(dirty.returncode, 1)
        self.assertIn("dirty", dirty.stderr)
        (self.upstream / "untracked.txt").unlink()

        ok = self._run(["python3", "-B", str(INIT_SCRIPT), str(self.upstream), str(self.sidecar)])
        self.assertEqual(ok.returncode, 0, ok.stderr)
        dup = self._run(["python3", "-B", str(INIT_SCRIPT), str(self.upstream), str(self.sidecar)])
        self.assertEqual(dup.returncode, 1)
        self.assertIn("already initialized", dup.stderr)
        forced = self._run(["python3", "-B", str(INIT_SCRIPT), str(self.upstream), str(self.sidecar), "--force"])
        self.assertEqual(forced.returncode, 0, forced.stderr)

    def test_paired_fixture_just_ci_cpu_gate_scratch_and_clean_upstream(self) -> None:
        if os.name == "nt" or shutil.which("just") is None:
            self.skipTest("requires POSIX sh and just")
        init = self._run([str(INIT_WRAPPER), str(self.upstream), str(self.sidecar), "--project-name", "vendor-demo"])
        self.assertEqual(init.returncode, 0, init.stderr)

        cpu_marker = self.tmp / "cpu-gate-ran"
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        stub_cpu = bin_dir / "wait-for-cpu"
        stub_cpu.write_text(f"#!/bin/sh\nprintf 'ran\\n' >> '{cpu_marker}'\n", encoding="utf-8")
        stub_cpu.chmod(0o755)
        scratch_root = self.tmp / "scratch-disk"
        scratch_root.mkdir()

        env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}", "BUILD_SCRATCH_ROOT": str(scratch_root)}
        ci = self._run(["just", "--justfile", str(self.sidecar / "justfile"), "ci"], extra=env)
        self.assertEqual(ci.returncode, 0, ci.stdout + ci.stderr)
        self.assertTrue(cpu_marker.is_file(), "CPU gate was skipped")
        self.assertTrue(any(p.name.startswith("vendor-demo.") for p in scratch_root.iterdir()))

        perf = self.sidecar / "perf"
        perf.mkdir()
        fixture = perf / "test_budget.py"
        fixture.write_text("import unittest\nclass Budget(unittest.TestCase):\n    def test_budget(self): self.fail('budget exceeded')\n", encoding="utf-8")
        rejected = self._run(["just", "--justfile", str(self.sidecar / "justfile"), "ci"], extra=env)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn("budget exceeded", rejected.stderr)

        clean = self._run(["just", "--justfile", str(self.sidecar / "justfile"), "clean"], extra=env)
        self.assertEqual(clean.returncode, 0, clean.stderr)
        self.assertFalse(any(p.name.startswith("vendor-demo.") for p in scratch_root.iterdir()))

        bad_app = self._run(["just", "--justfile", str(self.sidecar / "justfile"), "ci"], extra=env | {"APP_ROOT": str(self.tmp / "nope")})
        self.assertNotEqual(bad_app.returncode, 0)
        self.assertIn("APP_ROOT is not a directory", bad_app.stderr)

        empty_app = self._run(["just", "--justfile", str(self.sidecar / "justfile"), "ci"], extra=env | {"APP_ROOT": ""})
        self.assertNotEqual(empty_app.returncode, 0)
        self.assertIn("missing APP_ROOT", empty_app.stderr)
        self.assertEqual(_git(self.upstream, "status", "--porcelain").stdout, "")

    def test_verify_features_drift_and_audit_resolve_sidecar_and_keep_upstream_clean(self) -> None:
        if os.name == "nt" or shutil.which("just") is None:
            self.skipTest("requires POSIX sh and just")
        init = self._run(["python3", "-B", str(INIT_SCRIPT), str(self.upstream), str(self.sidecar)])
        self.assertEqual(init.returncode, 0, init.stderr)
        feature_doc = self.sidecar / "docs/features/demo.md"
        feature_doc.write_text(
            "---\nkind: feature\nstatus: active\n---\n\n# Demo\n\n## Sub-features\n\n"
            "- `feat.demo-greet` (`human` / `cli`) Run `just ci`, `just test`, `just check`, `just clean`, `just default`, and `./demo-cli --verbose`. Run `just test-perf` when perf tests exist.\n\n"
            "```sh verify feat.demo-greet\n"
            'test -f "$REPO_ROOT/app.py"\n'
            'test -f "$SIDECAR_ROOT/sidecar.toml"\n'
            'python3 -B -c "import sys; sys.path.insert(0, sys.argv[1]); import app; assert app.greet() == \'hello\'" "$REPO_ROOT"\n'
            "```\n",
            encoding="utf-8",
        )
        # Invoke verify_features from upstream (resolving via .git/info/agent-practice-sidecar)
        vf = self._run(["python3", "-B", str(VERIFY_SCRIPT), "--repo-root", str(self.upstream), "--strict-coverage", "--json"])
        self.assertEqual(vf.returncode, 0, vf.stdout + vf.stderr)
        vf_data = json.loads(vf.stdout)
        self.assertEqual(vf_data["summary"]["passed"], 1)
        self.assertEqual(Path(vf_data["repo_root"]), self.upstream)

        # Invoke feature_drift from upstream (reads sidecar docs + sidecar justfile, runs CLI in APP_ROOT)
        fd = self._run(["python3", "-B", str(DRIFT_SCRIPT), str(self.upstream), "--command", "./demo-cli", "--strict"])
        self.assertEqual(fd.returncode, 0, fd.stdout + fd.stderr)

        # Invoke audit_tests from sidecar (resolving sidecar.toml) and from upstream (pointer)
        at = self._run(["python3", "-B", str(AUDIT_SCRIPT), "--json"], cwd=self.sidecar)
        self.assertEqual(at.returncode, 0, at.stdout + at.stderr)
        at_data = json.loads(at.stdout)
        self.assertEqual(at_data["files_scanned"], 1)
        self.assertEqual(at_data["summary"]["total"], 0)

        # Missing configured sidecar path fails non-zero and names the configured path
        missing_sc = self.tmp / "missing-sidecar"
        bad_vf = self._run(["python3", "-B", str(VERIFY_SCRIPT), "--repo-root", str(self.upstream), "--sidecar", str(missing_sc)])
        self.assertEqual(bad_vf.returncode, 2)
        self.assertIn(str(missing_sc), bad_vf.stderr)
        bad_fd = self._run(["python3", "-B", str(DRIFT_SCRIPT), str(self.upstream), "--sidecar", str(missing_sc)])
        self.assertEqual(bad_fd.returncode, 2)
        self.assertIn(str(missing_sc), bad_fd.stderr)
        bad_at = self._run(["python3", "-B", str(AUDIT_SCRIPT), "--sidecar", str(missing_sc)], cwd=self.upstream)
        self.assertEqual(bad_at.returncode, 2)
        self.assertIn(str(missing_sc), bad_at.stderr)

        # Path traversal outside allowed roots fails non-zero
        outside = self.tmp / "outside.py"
        outside.write_text("def test_x():\n    assert True\n", encoding="utf-8")
        esc = self._run(["python3", "-B", str(AUDIT_SCRIPT), "--sidecar", str(self.sidecar), str(outside)], cwd=self.upstream)
        self.assertEqual(esc.returncode, 2)
        self.assertIn("escapes", esc.stderr)
        outside_md = self.tmp / "outside.md"
        outside_md.write_text("---\nkind: feature\n---\n# Out\n", encoding="utf-8")
        escaped_link = self.sidecar / "docs/features/escaped.md"
        escaped_link.symlink_to(outside_md)
        esc_vf = self._run(["python3", "-B", str(VERIFY_SCRIPT), "--repo-root", str(self.upstream)])
        escaped_link.unlink()
        self.assertEqual(esc_vf.returncode, 2)
        self.assertIn("escapes", esc_vf.stderr)
        self.assertEqual(_git(self.upstream, "status", "--porcelain").stdout, "")

    def test_worktree_inherits_git_common_dir_pointer(self) -> None:
        init = self._run(["python3", "-B", str(INIT_SCRIPT), str(self.upstream), str(self.sidecar)])
        self.assertEqual(init.returncode, 0, init.stderr)
        wt = self.tmp / "vendor-app-wt"
        _git(self.upstream, "worktree", "add", "-q", "--detach", str(wt), "HEAD")
        feature_doc = self.sidecar / "docs/features/wt.md"
        feature_doc.write_text(
            "---\nkind: feature\nstatus: active\n---\n\n# WT\n\n## Sub-features\n\n- `feat.wt` (`human` / `cli`) Check.\n\n"
            '```sh verify feat.wt\ntest -f "$REPO_ROOT/app.py"\n```\n',
            encoding="utf-8",
        )
        vf = self._run(["python3", "-B", str(VERIFY_SCRIPT), "--repo-root", str(wt), "--strict-coverage", "--json"])
        self.assertEqual(vf.returncode, 0, vf.stdout + vf.stderr)
        vf_data = json.loads(vf.stdout)
        self.assertEqual(vf_data["summary"]["passed"], 1)
        self.assertEqual(Path(vf_data["repo_root"]), wt)
        at_wt = self._run(["python3", "-B", str(AUDIT_SCRIPT), "tests/test_app.py", "--json"], cwd=wt)
        self.assertEqual(at_wt.returncode, 0, at_wt.stderr)
        self.assertEqual(json.loads(at_wt.stdout)["files_scanned"], 1)
        self.assertEqual(_git(self.upstream, "status", "--porcelain").stdout, "")
        self.assertEqual(_git(wt, "status", "--porcelain").stdout, "")

    def test_installer_stages_and_installs_init_sidecar(self) -> None:
        if os.name == "nt":
            self.skipTest("install.sh requires POSIX sh")
        home = self.tmp / "home"
        home.mkdir()
        env = {"HOME": str(home), "XDG_DATA_HOME": str(self.tmp / "xdg-data")}
        dry = self._run([str(INSTALL), "--dry-run", "--host", "none"], extra=env)
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("init-sidecar", dry.stdout)
        self.assertFalse((home / ".local/bin/init-sidecar").exists())

        real = self._run([str(INSTALL), "--host", "none"], extra=env)
        self.assertEqual(real.returncode, 0, real.stderr)
        installed = home / ".local/bin/init-sidecar"
        self.assertTrue(installed.is_file())
        self.assertTrue(os.access(installed, os.X_OK))
        help_out = self._run([str(installed), "--help"], extra=env)
        self.assertEqual(help_out.returncode, 0, help_out.stderr)
        self.assertIn("usage: init-sidecar", help_out.stdout)


if __name__ == "__main__":
    unittest.main()
