---
name: verify-app
description: Use when checking the shipped Agent Practice Builds skills, shell reminder or local build helpers in this checkout.
---

# Verify Agent Practice Builds

## Launch

Run the blocks in order in a fresh shell from the repository root. Set TMPDIR to writable scratch space if the host limits temporary storage. The hook reads one event from standard input and exits.

```sh
set -eu
repo=$(pwd -P)
scratch=$(mktemp -d)
evidence=$(mktemp -d)
mkdir "$scratch/project"
export PLUGIN_DATA="$scratch/plugin-data"
cd "$scratch/project"
cat > justfile <<'EOF'
# agent-practice-builds: pytest
verify-tests *args:
    pytest {{args}}
EOF
printf '%s\n' '{"tool_input":{"cmd":"pytest -k smoke -v"}}' > event.json
```

## Doctor

Check the runtime and driver prerequisites.

```sh
python3 -c 'import sys; assert sys.version_info >= (3, 10)'
test -r "$repo/plugin/hooks/remind.py"
command -v just
just --show verify-tests
```

## Drive

Run all deterministic fenced proof blocks across `docs/features/*.md` in isolated scratch directories with:

```sh
just verify-features --strict-coverage
```

Use `--feature feat.<id>` to target one feature, `--list` to inspect automated versus `manual` / `judgment` blocks without executing, or `--json` for machine-readable output. The runner executes only `verify` / `proof` shell blocks and reports `manual` / `judgment` blocks separately without running them.

For manual hook inspection of `feat.pytest-reminder` and `feat.pytest-opt-out`, send the same Codex shell event twice. Remove the marker between calls. Compare the replies with [the expected outcomes](../../../docs/features/pytest-reminders.md).

```sh
python3 -I "$repo/plugin/hooks/remind.py" < event.json > "$evidence/marked.json"
python3 -c 'import json, sys; r=json.load(open(sys.argv[1])); assert r["hookSpecificOutput"]["additionalContext"].endswith("just verify-tests -k smoke -v")' "$evidence/marked.json"
sed '1d' justfile > unmarked
mv unmarked justfile
python3 -I "$repo/plugin/hooks/remind.py" < event.json > "$evidence/unmarked.out"
test ! -s "$evidence/unmarked.out"
```

For `judgment` entries, choose a prompt from [development playbooks](../../../docs/features/task-playbooks.md#driving-it), [strict checks](../../../docs/features/strict-checks.md#driving-it) or [project verification](../../../docs/features/project-verification.md#driving-it). Run the prompt in a disposable target checkout with the plugin loaded and compare the agent's result with the feature doc. The package inventory test checks all 26 skill names and their metadata separately.

## Evidence

Keep the `just verify-features` summary (or `--json` report) plus any marked JSON reply and empty unmarked reply. Record Pass for each observed expected result, Fail for a mismatch, or Unrun with the reason. For a skill prompt, retain the prompt and the resulting diff or transcript. Record actual host installation separately from tests using host substitutes.

## Cleanup

```sh
cd "$repo"
rm -r -- "${scratch:?}"
test -s "$evidence/marked.json"
test -f "$evidence/unmarked.out"
printf 'Hook evidence: %s\n' "$evidence"
```

## Helpers

From the repository root, run `just verify-features` (`scripts/verify_features.py`) for deterministic feature proofs and `just test-audit` (`scripts/audit_tests.py`) for static test smell triage. Run `just test discover -s tests -p test_hook.py` for the four host event shapes and Antigravity delivery. Use `test_skills.py` for the package inventory, `test_install_stage.py` and `test_install_hosts.py` for the unified installer with host substitutes, `test_worktree_hook.py` and `test_worktree_hook_guards.py` for disposable worktrees, `test_wait_for_cpu.py` for controlled load samples, `test_clean_scratch.py` for stale temp and scratch cleanup, `test_sidecar_build.py` and `test_sidecar_hook.py` for sidecar build initialization, worktree inheritance and hook redirects, `test_custom_lint_replay.py` for the fail-closed custom lint, `test_verify_features.py` for the feature proof runner, `test_audit_tests.py` for the static test auditor, and `test_feature_drift.py` for the drift checker.

## Feature-to-Source Map

Paths start at the repository root. Each named skill directory contributes its `SKILL.md`.

| Feature | Source paths |
| --- | --- |
| [Choose and run a development playbook](../../../docs/features/task-playbooks.md) | Under `plugin/skills/`: `route-task/`, `bug-fix/`, `investigate/`, `perf-hillclimb/`, `kill-comments/`, `local-code-review/`. |
| [Set up strict repository checks](../../../docs/features/strict-checks.md) | Under `plugin/skills/`: `setup-strict-checks/`, `strict-python-checks/`, `strict-typescript-checks/`, `strict-js-checks/`, `strict-html-checks/`, `strict-css-checks/`, `strict-cpp-checks/`, `strict-rust-checks/`, `strict-shell-checks/`, `strict-qml-checks/`, `strict-lua-checks/`, `strict-config-checks/`. The custom-lint replay fixture is `plugin/skills/setup-strict-checks/fixtures/custom-lint-replay/`. |
| [Verify changes and maintain project recipes](../../../docs/features/project-verification.md) | Under `plugin/skills/`: `agent-practice-builds/`, `mutation-testing/`, `fuzz-testing/`, `property-ui-testing/`, `test-cleanup/`, `upgrade-deps/`, `create-verification-skill/`, `migrate-features/`. |
| [Pytest reminders](../../../docs/features/pytest-reminders.md) | `plugin/hooks/remind.py`, `plugin/hooks/guidance.py`, `plugin/hooks/raw_commands.py`, `plugin/hooks/hooks.json`, `plugin/hooks.json` |
| [Build tools](../../../docs/features/build-tools.md) | `install.sh` (one entry for Claude Code, Codex, Grok and Antigravity), `justfile`, `scripts/with-build-scratch`, `scripts/clean-build-scratch`, `scripts/clean-scratch`, `scripts/clean_scratch.py`, `scripts/practice_builds/`, `scripts/install-helper-package`, `scripts/copy-build-scratch-env`, `scripts/wait-for-cpu`, `scripts/verify_features.py`, `scripts/feature_proofs/`, `scripts/audit_tests.py`, `scripts/smell_audit/`, host and marketplace manifests under `plugin/`, `.agents/` and `.claude-plugin/` |
| [Sidecar build path](../../../docs/features/sidecar-build.md) | `scripts/init-sidecar`, `scripts/init_sidecar.py`, `scripts/practice_builds/sidecar_init/`, `plugin/hooks/builds_sidecar.py`, `plugin/hooks/sidecar/`, `plugin/hooks/remind.py`, `scripts/verify_features.py`, `scripts/feature_drift.py`, `scripts/audit_tests.py`, `tests/test_sidecar_build.py`, `tests/test_sidecar_hook.py` |
| [Compare command help and just recipes with feature docs](../../../docs/features/feature-drift.md) | `scripts/feature_drift.py`, `scripts/feature_drift_parse.py`, `tests/test_feature_drift.py`, and the `feature-drift` recipe in `justfile` |
