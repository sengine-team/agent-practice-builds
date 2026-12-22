from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts import clean_scratch_policy

if __package__:
    from .clean_scratch_fixture import CleanScratchCase, write_toml
else:
    from clean_scratch_fixture import CleanScratchCase, write_toml


class CleanScratchPolicyTests(CleanScratchCase):
    def test_as_names_and_validate_allow(self) -> None:
        self.assertEqual(clean_scratch_policy.as_names(None, "x"), ())
        self.assertEqual(clean_scratch_policy.as_names('["aoci.*", "aobase.*"]', "x"), ("aoci.*", "aobase.*"))
        with self.assertRaises(clean_scratch_policy.CleanError):
            clean_scratch_policy.as_names("aoci", "x")
        self.assertEqual(clean_scratch_policy.validate_allow(("aoci.*",), "--allow"), ("aoci.*",))
        for bad in ("*", "??", "a/b", "a\\b"):
            with self.assertRaises(clean_scratch_policy.CleanError):
                clean_scratch_policy.validate_allow((bad,), "--allow")

    def test_matches_and_shared_root(self) -> None:
        self.assertTrue(clean_scratch_policy.matches("aoci.123", ("aoci.*",)))
        self.assertFalse(clean_scratch_policy.matches("claude-1000", ("aoci.*",)))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shared = root / "aoci"
            shared.mkdir()
            link = root / "apd-ci"
            link.symlink_to(shared)
            layout = clean_scratch_policy.Layout(descend=clean_scratch_policy.DEFAULT_FAST_DESCEND)
            self.assertTrue(clean_scratch_policy.shared_root(shared, layout, lambda _p: True))
            self.assertFalse(clean_scratch_policy.shared_root(shared, layout, lambda _p: False))
            self.assertFalse(clean_scratch_policy.shared_root(link, layout, lambda _p: True))

    def test_allow_list_and_refuse_broad_tmp_apply(self) -> None:
        named = self.stale_dir(self.fast, "aoci.named")
        other = self.stale_dir(self.fast, "claude-1000")
        proc = self.run_cli("--allow", "aoci.*", "--allow", "aobase.*", "--json")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertIn(str(named), payload["removed"])
        self.assertNotIn(str(other), payload["removed"])
        self.assertIn({"path": str(other), "reason": "not-allowed"}, payload["skipped"])
        broad = self.run_cli("--allow", "*")
        self.assertEqual(broad.returncode, 1)
        if Path("/tmp").is_dir():
            write_toml(self.config, '[fast_tmp]\npath = "/tmp"\nmax_age_hours = 24\n')
            refused = self.run_cli("--apply")
            self.assertEqual(refused.returncode, 1)
            self.assertIn("refusing broad --apply on /tmp", refused.stderr)


if __name__ == "__main__":
    unittest.main()
