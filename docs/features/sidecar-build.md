---
kind: feature
status: active
last_verified: 2026-12-12
actors: [human, llm]
surfaces: [cli, hook]
source_paths:
  - scripts/init-sidecar
  - scripts/init_sidecar.py
  - scripts/practice_builds/sidecar_init/**
  - plugin/hooks/builds_sidecar.py
  - plugin/hooks/sidecar/**
---

# Build and verify an unowned app from a sidecar

## Agent Index

- **Kind:** feature
- **Status:** active
- **Read when:** Initializing a sidecar build for an unowned upstream repo, resolving sidecar paths across worktrees, or testing PreToolUse hook redirects.

## Sub-features

- `feat.sidecar-init` (`human` / `cli`) Initialize a sidecar directory with `sidecar.toml`, working `justfile`, scratch wrappers, `docs/features/`, `verify-app` skill, and `<git-common-dir>/info/agent-practice-sidecar` while keeping upstream `git status --porcelain` empty.
- `feat.sidecar-resolution` (`llm` / `cli`) Resolve a sidecar via the 4-tier contract (`--sidecar` / `AGENT_PRACTICE_SIDECAR`, `<git-common-dir>/info/agent-practice-sidecar`, `sidecar.toml`, or `[sidecars.*]` in `~/.config/agent-ops/config.toml`) in `verify_features.py`, `feature_drift.py`, and `audit_tests.py`.
- `feat.sidecar-hook` (`llm` / `hook`) Redirect raw test or build commands in an upstream repo or linked worktree with no local justfile to `just --justfile <sidecar>/justfile ...` across all four hosts.

## How to get to it

Run `scripts/init-sidecar <upstream_repo> <sidecar_dir>` from this checkout, or `init-sidecar` after `./install.sh` or `just install-cpu-gate`. Options: `--test-cmd`, `--project-name`, `--require-clean`, `--pytest-marker`, `--force`, and `--json`. Pass `--sidecar <dir>` to `scripts/verify_features.py`, `scripts/feature_drift.py`, or `scripts/audit_tests.py`, or let them auto-resolve through the 4-tier contract.

## Driving it

Initialize a sidecar beside an untouched upstream Git checkout, run `just --justfile <sidecar>/justfile ci`, confirm `git -C <upstream> status --porcelain` stays empty, verify worktree inheritance, and send a raw test call through `plugin/hooks/remind.py`.

```sh verify feat.sidecar-init feat.sidecar-resolution feat.sidecar-hook
git init -q "$SCRATCH_DIR/upstream"
git -C "$SCRATCH_DIR/upstream" config user.email "test@example.com"
git -C "$SCRATCH_DIR/upstream" config user.name "Test"
mkdir -p "$SCRATCH_DIR/upstream/tests" "$SCRATCH_DIR/bin"
printf 'import unittest\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertEqual(1 + 1, 2)\n' > "$SCRATCH_DIR/upstream/tests/test_ok.py"
git -C "$SCRATCH_DIR/upstream" add .
git -C "$SCRATCH_DIR/upstream" commit -q -m "seed"
printf '#!/bin/sh\nprintf ok > "%s/cpu-ran"\n' "$SCRATCH_DIR" > "$SCRATCH_DIR/bin/wait-for-cpu"
chmod +x "$SCRATCH_DIR/bin/wait-for-cpu"
"$REPO_ROOT/scripts/init-sidecar" "$SCRATCH_DIR/upstream" "$SCRATCH_DIR/sidecar" --require-clean --json > "$EVIDENCE_DIR/init.json"
test -z "$(git -C "$SCRATCH_DIR/upstream" status --porcelain)"
PATH="$SCRATCH_DIR/bin:$PATH" just --justfile "$SCRATCH_DIR/sidecar/justfile" ci
test -f "$SCRATCH_DIR/cpu-ran"
test -z "$(git -C "$SCRATCH_DIR/upstream" status --porcelain)"
git -C "$SCRATCH_DIR/upstream" worktree add -q --detach "$SCRATCH_DIR/upstream-wt" HEAD
fid="feat.sample-ok"
printf '%s\n' '---' 'kind: feature' 'status: active' '---' '# App' '## Sub-features' "- \`$fid\` (\`human\` / \`cli\`) Check upstream." "~~~sh verify $fid" 'test -f "$REPO_ROOT/tests/test_ok.py"' '~~~' > "$SCRATCH_DIR/sidecar/docs/features/app.md"
python3 -B "$REPO_ROOT/scripts/verify_features.py" --repo-root "$SCRATCH_DIR/upstream-wt" --strict-coverage --json > "$EVIDENCE_DIR/vf.json"
python3 -c 'import json, sys; assert json.load(open(sys.argv[1]))["summary"]["passed"] == 1' "$EVIDENCE_DIR/vf.json"
printf '%s\n' '{"tool_input":{"cmd":"pytest"}}' | (cd "$SCRATCH_DIR/upstream-wt" && python3 -I "$REPO_ROOT/plugin/hooks/remind.py") > "$EVIDENCE_DIR/hook.json"
python3 -c 'import json, sys; r=json.load(open(sys.argv[1])); assert "just --justfile" in r["hookSpecificOutput"]["permissionDecisionReason"]' "$EVIDENCE_DIR/hook.json"
test -z "$(git -C "$SCRATCH_DIR/upstream" status --porcelain)"
```

## Gotchas

- `init-sidecar` fails with a named error when `APP_ROOT` is missing, not a directory, not a Git repository, inside `sidecar_dir`, or dirty with `--require-clean`.
- Repositories that already own a local justfile keep their in-repo behavior; the hook only redirects to a sidecar when no local justfile exists inside the repository.
- A missing or unreadable configured sidecar path fails non-zero in CLI tools and names that path; the PreToolUse hook fails open so agent sessions stay unblocked.
