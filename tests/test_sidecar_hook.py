from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any, final, override

from plugin.hooks import builds_sidecar

if TYPE_CHECKING:
    from collections.abc import Mapping

ROOT = Path(__file__).resolve().parents[1]
HOOK = ROOT / "plugin/hooks/remind.py"
INIT_SCRIPT = ROOT / "scripts/init_sidecar.py"
def _toml(path: Path) -> str:
    return json.dumps(str(path))


MAPPING_ONLY = '# agent-practice-builds: pytest\nverify-tests *args:\n    pytest "$@"\n'


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True)


def _make_git_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "user.name", "Test User")
    (path / "README.md").write_text("# Upstream\n", encoding="utf-8")
    _git(path, "add", ".")
    _git(path, "commit", "-q", "-m", "seed")
    return path


@final
class SidecarHookTests(unittest.TestCase):
    @override
    def setUp(self) -> None:
        self.addCleanup((temp := tempfile.TemporaryDirectory()).cleanup)
        self.tmp = Path(temp.name).resolve()
        self.upstream = _make_git_repo(self.tmp / "upstream")
        self.sidecar = self.tmp / "upstream-sidecar"
        self.sidecar.mkdir()

    def _invoke(self, event: Mapping[str, object], *, cwd: Path, extra: Mapping[str, str] | None = None, options: tuple[str, ...] = ()) -> Any:
        base_env = {k: v for k, v in os.environ.items() if k not in {"AGENT_PRACTICE_SIDECAR", "GIT_DIR", "GIT_COMMON_DIR", "XDG_CONFIG_HOME", "XDG_STATE_HOME"}}
        env = base_env | {"PLUGIN_DATA": str(self.tmp / "plugin-data"), "XDG_CONFIG_HOME": str(self.tmp / "xdg-cfg"), "XDG_STATE_HOME": str(self.tmp / "xdg-state")} | dict(extra or {})
        proc = subprocess.run(["python3", "-I", str(HOOK), *options], input=json.dumps(event), capture_output=True, text=True, check=True, cwd=cwd, env=env)
        return json.loads(proc.stdout or "{}")

    def test_four_tier_resolution_priority_order(self) -> None:
        s_flag = self.tmp / "s-flag"
        s_env = self.tmp / "s-env"
        s_ptr = self.tmp / "s-ptr"
        s_cfg = self.tmp / "s-cfg"
        for d in (s_flag, s_env, s_ptr, s_cfg):
            d.mkdir()
        (s_flag / "sidecar.toml").write_text(f'app_root = {_toml(self.upstream)}\n', encoding="utf-8")
        (s_env / "sidecar.toml").write_text(f'app_root = {_toml(self.upstream)}\n', encoding="utf-8")
        (s_ptr / "sidecar.toml").write_text(f'app_root = {_toml(self.upstream)}\n', encoding="utf-8")
        (s_cfg / "sidecar.toml").write_text(f'app_root = {_toml(self.upstream)}\n', encoding="utf-8")

        cfg = self.tmp / "xdg-cfg/agent-ops/config.toml"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(
            '[divisions.books]\nrepos = [\n  "/tmp/other-a",\n  "/tmp/other-b",\n]\n\n'
            f'[sidecars.upstream]\nrepo = {_toml(self.upstream)}\ndir = {_toml(s_cfg)}\n',
            encoding="utf-8",
        )
        base_env = {"XDG_CONFIG_HOME": str(self.tmp / "xdg-cfg"), "XDG_STATE_HOME": str(self.tmp / "xdg-state")}

        # Tier 4: agent-ops config fallback
        ctx4 = builds_sidecar.resolve_sidecar(self.upstream, environ=base_env)
        self.assertIsNotNone(ctx4)
        assert ctx4 is not None
        self.assertEqual((ctx4.sidecar_root, ctx4.source), (s_cfg, "agent-ops-config"))

        # Tier 3: sidecar.toml from inside sidecar directory
        sub_sc = s_cfg / "docs"
        sub_sc.mkdir()
        ctx3 = builds_sidecar.resolve_sidecar(sub_sc, environ=base_env)
        self.assertIsNotNone(ctx3)
        assert ctx3 is not None
        self.assertEqual((ctx3.sidecar_root, ctx3.app_root, ctx3.source), (s_cfg, self.upstream, "sidecar-toml"))

        # Tier 2: <git-common-dir>/info/agent-practice-sidecar beats tier 4
        ptr = self.upstream / ".git/info/agent-practice-sidecar"
        ptr.parent.mkdir(parents=True, exist_ok=True)
        ptr.write_text(f"{s_ptr}\n", encoding="utf-8")
        ctx2 = builds_sidecar.resolve_sidecar(self.upstream, environ=base_env)
        self.assertIsNotNone(ctx2)
        assert ctx2 is not None
        self.assertEqual((ctx2.sidecar_root, ctx2.source), (s_ptr, "git-pointer"))

        # Tier 1b: AGENT_PRACTICE_SIDECAR env var beats tier 2
        ctx1b = builds_sidecar.resolve_sidecar(self.upstream, environ=base_env | {"AGENT_PRACTICE_SIDECAR": str(s_env)})
        self.assertIsNotNone(ctx1b)
        assert ctx1b is not None
        self.assertEqual((ctx1b.sidecar_root, ctx1b.source), (s_env, "env"))

        # Tier 1a: explicit --sidecar flag beats env var
        ctx1a = builds_sidecar.resolve_sidecar(self.upstream, explicit=s_flag, environ=base_env | {"AGENT_PRACTICE_SIDECAR": str(s_env)})
        self.assertIsNotNone(ctx1a)
        assert ctx1a is not None
        self.assertEqual((ctx1a.sidecar_root, ctx1a.source), (s_flag, "flag"))

    def test_hook_redirects_raw_runners_to_sidecar_justfile_across_all_four_hosts(self) -> None:
        subprocess.run(["python3", "-B", str(INIT_SCRIPT), str(self.upstream), str(self.sidecar), "--force"], check=True, capture_output=True, text=True)
        want_jf = (self.sidecar / "justfile").as_posix()
        payloads: tuple[dict[str, object], ...] = (
            {"tool_input": {"command": "pytest"}},
            {"tool_input": {"cmd": "cargo test"}},
            {"toolInput": {"command": "npm test"}},
            {"toolCall": {"args": {"CommandLine": "uv run pytest", "Cwd": str(self.upstream)}}},
        )
        for payload in payloads:
            reply = self._invoke(payload, cwd=self.upstream)
            if "toolCall" in payload:
                self.assertEqual(reply["decision"], "deny")
                reason = str(reply["reason"])
            else:
                self.assertEqual(reply["hookSpecificOutput"]["permissionDecision"], "deny")
                reason = str(reply["hookSpecificOutput"]["permissionDecisionReason"])
            self.assertIn(f"just --justfile {want_jf} test", reason)
            self.assertIn(f"just --justfile {want_jf} ci", reason)

        # Subdirectory and linked worktree both inherit via --git-common-dir!
        sub = self.upstream / "pkg/sub"
        sub.mkdir(parents=True)
        wt = self.tmp / "upstream-wt"
        _git(self.upstream, "worktree", "add", "-q", "--detach", str(wt), "HEAD")
        for location in (sub, wt):
            reply = self._invoke({"tool_input": {"cmd": "go test ./..."}}, cwd=location)
            self.assertEqual(reply["hookSpecificOutput"]["permissionDecision"], "deny")
            self.assertIn(f"just --justfile {want_jf}", reply["hookSpecificOutput"]["permissionDecisionReason"])

    def test_hook_suggests_annotated_pytest_recipe_from_sidecar_across_hosts(self) -> None:
        (self.sidecar / "justfile").write_text(MAPPING_ONLY, encoding="utf-8")
        ptr = self.upstream / ".git/info/agent-practice-sidecar"
        ptr.parent.mkdir(parents=True, exist_ok=True)
        ptr.write_text(f"{self.sidecar}\n", encoding="utf-8")
        want_jf = (self.sidecar / "justfile").as_posix()
        want_suffix = f"just --justfile {want_jf} verify-tests -k 'one or two' -v"

        for payload in (
            {"tool_input": {"command": "pytest -k 'one or two' -v"}},
            {"tool_input": {"cmd": "uv run python3 -m pytest -k 'one or two' -v"}},
            {"toolInput": {"command": "pytest -k 'one or two' -v"}},
        ):
            reply = self._invoke(payload, cwd=self.upstream)
            self.assertTrue(str(reply["hookSpecificOutput"]["additionalContext"]).endswith(want_suffix))

        conv = {"conversationId": "10000000-0000-4000-8000-000000000009"}
        agy_reply = self._invoke(conv | {"toolCall": {"args": {"CommandLine": "pytest -k 'one or two' -v"}}}, cwd=self.upstream)
        self.assertEqual(agy_reply["decision"], "allow")
        self.assertTrue(str(agy_reply["reason"]).endswith(want_suffix))
        delivered = self._invoke(conv, cwd=self.upstream, options=("--deliver",))
        self.assertTrue(delivered["injectSteps"][0]["systemMessage"]["systemMessage"].endswith(want_suffix))

    def test_hook_resolves_env_and_agent_ops_fallback_and_respects_local_justfile(self) -> None:
        (self.sidecar / "justfile").write_text("test *args:\nci:\n", encoding="utf-8")
        want_jf = (self.sidecar / "justfile").as_posix()

        # Via AGENT_PRACTICE_SIDECAR env var
        env_reply = self._invoke({"tool_input": {"cmd": "pytest"}}, cwd=self.upstream, extra={"AGENT_PRACTICE_SIDECAR": str(self.sidecar)})
        self.assertIn(f"just --justfile {want_jf}", env_reply["hookSpecificOutput"]["permissionDecisionReason"])

        # Via ~/.config/agent-ops/config.toml [sidecars.*]
        cfg = self.tmp / "xdg-cfg/agent-ops/config.toml"
        cfg.parent.mkdir(parents=True, exist_ok=True)
        cfg.write_text(f'[sidecars.upstream]\nrepo = {_toml(self.upstream)}\ndir = {_toml(self.sidecar)}\n', encoding="utf-8")
        cfg_reply = self._invoke({"tool_input": {"cmd": "pytest"}}, cwd=self.upstream)
        self.assertIn(f"just --justfile {want_jf}", cfg_reply["hookSpecificOutput"]["permissionDecisionReason"])

        # Local justfile in upstream wins over sidecar (owned repo behavior preserved)
        (self.upstream / "justfile").write_text("test *args:\nci:\n", encoding="utf-8")
        local_reply = self._invoke({"tool_input": {"cmd": "pytest"}}, cwd=self.upstream, extra={"AGENT_PRACTICE_SIDECAR": str(self.sidecar)})
        self.assertEqual(local_reply["hookSpecificOutput"]["permissionDecisionReason"], "Run just test or just ci; prefix a targeted run with wait-for-cpu.")

    def test_hook_fails_open_when_configured_sidecar_is_missing(self) -> None:
        ptr = self.upstream / ".git/info/agent-practice-sidecar"
        ptr.parent.mkdir(parents=True, exist_ok=True)
        ptr.write_text(f"{self.tmp / 'nonexistent-sidecar'}\n", encoding="utf-8")
        reply = self._invoke({"tool_input": {"cmd": "pytest tests/test_one.py"}}, cwd=self.upstream)
        self.assertEqual(reply, {})


if __name__ == "__main__":
    unittest.main()
