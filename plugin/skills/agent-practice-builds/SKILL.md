---
name: agent-practice-builds
description: Use when planning or running repository verification, handing checks to an implementer, adopting just, routing builds and tests to scratch, gating parallel builds on CPU load, or defining cleanup and agent reminders. Not for writing application code (use writing-*), configuring language linters (use setup-strict-checks), or performance budgets (use performance-budgets).
---

# Agent Practice Builds

## Hand off repository verification

Use the repository's existing checks when planning or verifying a change. Put the handoff below in the planning steps, plan, or task brief.

1. Read repository instructions, contributor docs, and CI definitions. When a relevant justfile exists, run `just --list` (or `just --justfile <path> --list`), inspect recipe dependencies, and reuse the declared gate by its actual names.
2. For checks without a recipe, use the existing native command or CI step with its working directory, arguments, and environment. Mark absent checks explicitly; if discovery fails, record the error and leave that item unresolved.
3. Include Agent Practice Docs (`AGENT-PRACTICE-DOCS.md` or `agent-practice-docs.toml`) or Agent Practice Sprawl (`agent-practice-sprawl.toml`) only when adopted. Use the repository's documented command (e.g. `just agent-practice-sprawl` or `just sprawl` for the baseline gate, `just sprawl-audit` for the read-only standards audit) and note whether findings block completion.
4. Record each command's working directory, environment, source path, required/advisory status, and expected result. Mark discovery-only entries as planned. After execution, record exit status and relevant output, distinguishing passed, failed, unavailable, and absent checks. Completion remains unverified until every required gate passes.

## Set up build and test recipes

Trace existing contributor and CI commands; preserve tools, inputs, exit codes, and recipe names (`check`, `test`, `build`, `install`). Give standalone operations named recipes wrapped in the project's environment so they work from a fresh shell. Keep setup, verification, source edits, and installation separate, and compose checks into the local/CI gate. Pick matching [project examples](references/recipes.md).

### Specialist skill routing

- **Deterministic performance tests & budgets:** Use `performance-budgets` (in `agent-practice-perf`) for seeded fixtures, work counters, memory bounds, and `just test-perf` CI wiring.
- **Strict linters, formatters, and typecheckers:** Use `setup-strict-checks`, which routes to `strict-python-checks`, `strict-typescript-checks`, `strict-js-checks`, `strict-html-checks`, `strict-css-checks`, `strict-cpp-checks`, `strict-rust-checks`, `strict-shell-checks`, `strict-qml-checks`, `strict-lua-checks`, and `strict-config-checks`.
- **Behavioral test verification:** Use `mutation-testing` (diff-scoped `mutate-*`), `fuzz-testing` (bounded `just fuzz` outside `check`/`test`, crash seeds replayed in `test`), and `property-ui-testing` (bounded `just test-ui-properties` depending on `_wait-cpu`, outside `check`/`test`).
- **Suite triage & cleanup:** Use `test-audit` (read-only Q1–Q4 ROI triage) and `test-cleanup` (splitting/pruning with before/after fault proof).
- **Pre-PR code review:** Use `local-code-review` after deterministic checks pass.
- **Dependency upgrades:** Use `upgrade-deps` for `just upgrade-deps` (kept outside `check`/`ci`).
- **Layer 3 runtime verification & routing:** Expose `just smoke` for CLIs, services, or UIs ([Layer 3 smoke recipes](references/recipes.md#layer-3-runtime-smoke-recipes-just-smoke)) and compose it into `just ci` when fast and hermetic. For single-session interactive work, start with `route-task` (routes to `bug-fix`, `investigate`, `perf-analysis`/`perf-hillclimb`, `kill-comments`, `test-audit`, `test-cleanup`, feature, refactor, or `start-project-run`).

When proposing agent permissions, start from verified `just` entry points and inspect their forwarded arguments.

## Scratch routing, cleanup, and CPU gating

Let an ignored `.env.just` select a writable `BUILD_SCRATCH_ROOT`, failing with an actionable error if configured but unavailable, and keeping portable defaults when unset. Give each invocation a private `TMPDIR` (and unique pytest `--basetemp`), keep reusable compiler output in a checkout-specific directory that survives temp sweeps, and leave dependency caches to their owning tool.

Wherever a project reads `BUILD_SCRATCH_ROOT` from `.env.just`, also add `scripts/copy-build-scratch-env` and `install-worktree-hook` so new git worktrees inherit `.env.just` ([worktree hook case](references/recipes.md#why-does-a-new-worktree-write-to-the-system-temp-directory)). Document what `just clean` removes, mark and lock owned runs on shared scratch disks, verify repeat cleanup and concurrent builds, and check free inodes as well as bytes on full-disk failures.

Add `_wait-cpu` to every managed justfile and make `test`, `typecheck` (and language-suffixed `typecheck-*`), `check`, `ci`, plus `fuzz` and `test-ui-properties` when present, depend on it:

```just
_wait-cpu:
    @if command -v wait-for-cpu >/dev/null 2>&1; then wait-for-cpu; fi

test *args: _wait-cpu
typecheck: _wait-cpu
check: _wait-cpu
ci: _wait-cpu
fuzz *args: _wait-cpu
test-ui-properties *args: _wait-cpu
```

Missing `wait-for-cpu` is the one allowed no-op; other missing check tools must fail. Install the host helper CLIs (`wait-for-cpu`, `build-queue`, `clean-scratch`, `init-sidecar`, `audit-tests`, `test-roi`, `review-harness`, `audit-comments`, `verify-features`, `feature-drift`, `verification-receipt`, `check-live-links`) as explicit copies into `~/.local/bin` via `./install.sh` or `just install-cpu-gate`. Use `wait-for-cpu --lane heavy` (or `--heavy`) for host-wide heavy-suite serialization and `build-queue status` to inspect holders ([CPU-load gating](references/recipes.md#gate-parallel-builds-on-cpu-load-wait-for-cpu)).

Use `clean-scratch` (`--dry-run` default, `--apply`, `--json`, `--owner KIND:ID`) to reclaim stale temp/scratch entries safely under `${XDG_CONFIG_HOME:-$HOME/.config}/agent-practice/host.toml`; see [clean-scratch and sidecar reference](references/clean-scratch-and-sidecar.md).

For the optional pytest reminder hook, place `# agent-practice-builds: pytest` above a single variadic-parameter recipe (`test *args:`), putting its description in `[doc(...)]` between the comment and recipe:

```just
# agent-practice-builds: pytest
[doc("Run pytest. Pass options or paths.")]
test *args: _wait-cpu
```

## Install explicit copies

Deploy built artifacts or copies — never symlinks into a Git worktree (even indirectly) and never editable installs (`uv tool install --editable`, `pip install -e`, `npm link`). Point runtime links only to versioned copies outside Git (`~/.local/share/<tool>/<sha>/`) and record the source commit in install state.

Run `check-live-links home <scratch-home>` (adding `--repo <repo>` for plugins) after isolated install tests and stop on any nonzero exit ([install verification recipes](references/recipes.md#verify-an-installed-copy-just-verify-install)).

### Isolate installer and uninstall tests

- Redirect `HOME`, all `XDG_*` variables, `UV_TOOL_DIR`, `UV_TOOL_BIN_DIR`, `UV_CACHE_DIR`, systemd/Quickshell paths, and the user session bus into scratch; clear inherited `UV_*` overrides.
- Give stubs absolute interpreters (`#!/bin/sh`), write run markers, and guard against real host `uv`, `systemctl --user`, `quickshell`, or `HOME` mutations.
- Record before/after listings of the live uv, systemd user, and Quickshell directories in the gate log, even on failure.

## Sidecar build path

Use a sidecar when building and testing a third-party or unowned app so the upstream checkout (`APP_ROOT`) stays clean (`git -C "$APP_ROOT" status --porcelain` empty after the gate). Run `init-sidecar <upstream_repo> <sidecar_dir>` to scaffold `sidecar.toml`, a sidecar `justfile` (`APP_ROOT`, `_wait-cpu`, `BUILD_SCRATCH_ROOT`), strict-check overlays, `docs/features/`, `.agents/skills/verify-app/SKILL.md`, and the shared `<git-common-dir>/info/agent-practice-sidecar` pointer.

`verify-features`, `feature-drift`, `audit-tests`, and the reminder hook resolve sidecars through the 4-tier contract (`--sidecar`/`AGENT_PRACTICE_SIDECAR` → `<git-common-dir>/info/agent-practice-sidecar` → `sidecar.toml` → `~/.config/agent-ops/config.toml`). See [clean-scratch and sidecar reference](references/clean-scratch-and-sidecar.md) for the full resolution rules, hook behavior, and sidecar `justfile` template.

## Decide what belongs in the build interface

See [worked build decisions](references/recipes.md#worked-build-decisions) for gate selection, cleanup during builds, and hook-suggestion boundaries.

- When one repository names a capability shipped by another, compare the referenced name against the provider's actual shipped entry and report consumer gate and provider match separately ([Architecture and Diagramming example](references/recipes.md#does-a-passing-consumer-test-prove-the-provider-ships-the-named-skill)).
- For independently migrated callers, test both mixed-version pairs alongside both matching pairs so missing hints stay distinguishable from broken builds ([worked reminder migration](references/recipes.md#can-a-host-and-its-project-migrate-on-different-days)).
