---
name: agent-practice-builds
description: Use when planning or running repository verification, handing checks to an implementer, adopting just, routing builds and tests to scratch, gating parallel builds on CPU load, or defining cleanup and agent reminders.
---

# Agent Practice Builds

## Hand off repository verification

Use the repository's existing checks when planning or verifying a change. With a planning plugin, put the handoff below in its verification steps. When using this skill on its own, put the same handoff in the plan or task brief.

1. Read the repository and package instructions, contributor docs, and CI definitions for the required checks. When a relevant justfile exists in the checkout, run `just --list` in its directory or use `just --justfile <path> --list`. Inspect the selected recipes and their dependencies to see what they cover. Prefer the declared gate and reuse relevant recipes by their actual names.
2. For checks without a suitable recipe, use the existing native command or the applicable verification step from CI. Keep its working directory, arguments, and environment. Mark a check absent if you find no command for it. If discovery fails, record the error and leave that part of the handoff unresolved.
3. Include Agent Practice Docs or Agent Practice Sprawl only when repository guidance, configuration, recipes, or CI show adoption. Look for `AGENT-PRACTICE-DOCS.md` or `agent-practice-docs.toml` for Agent Practice Docs and `DOCGRAPH.md` or `docgraph.toml` for separate DocGraph setups, and `agent-practice-sprawl.toml` for Agent Practice Sprawl. Use the repository's documented command (e.g. `just sprawl` for the baseline gate and `just sprawl-audit` for the read-only standards and complexity audit). Record whether the check must run and which findings can block completion. If a selected gate already runs either check, list it under that gate.
4. Hand off each command with its working directory, setup or environment, source path, required or advisory status, and expected result. Mark discovery-only entries as planned. After execution, record the exit status and relevant output. Distinguish passed, failed, unavailable, and absent checks. Completion remains unverified whenever a required gate has no passing result. Use narrower checks to diagnose the problem, then rerun the required gate.

## Set up build and test recipes

Trace the commands contributors and CI use today. Keep the tools, inputs, exit status, and output paths. Expose the operations the project supports and preserve recipe names that callers already use. Common names include `check` for full local verification, `test` for tests, `build` for producing an artifact, and `install` for installation. Forward arguments separately and run each recipe from a fresh checkout before documenting it.

Give each operation people run on its own a named recipe. Run it through the project's existing environment wrapper so it works in a fresh shell. Keep setup, verification, source edits, and installation as separate operations. Compose the existing checks into the local or CI gate. Pick the matching [project examples](references/recipes.md) and keep the project's native tools and conventions.

### Deterministic performance tests

Inventory input, scanning, streaming, cache and retention paths in tools, daemons and collectors. For each applicable path, use seeded fixtures and exact work counters at injected boundaries. Count actual bytes read, opens, stats, listings, decompressions, parses, SQLite queries, subprocesses and network calls as applicable. Prove each instrumented path is observed before relying on a zero count. Check complete, correct output on cold and incremental runs.

At two fixture scales, warm the system and require zero content reads, decompressions and parses on an unchanged scan. Change one file and require only its expected content work, with no unrelated file or archive work. Test additions, deletions and invalidation separately. Content processing and other specified incremental work must scale with changed input; metadata stats and listings may still scale with all inputs. Use explicit per-operation formulas and assertions, including absent paths.

For Python streaming paths, set up fixtures before tracing in an isolated process, collect garbage, and measure `tracemalloc` peak at both scales against a calibrated fixed bound. Exclude or explicitly bound output consumption. After warmup, compare post-collection current traced memory and cache cardinality across many unchanged and changed ticks, with project-specific retained-growth bounds. Tracing does not cover all native allocations or RSS. Use runtime-appropriate tools for other processes; evaluate memray for native-heavy Python and DHAT, Callgrind or gungraun for Rust and C++. Lock workloads and toolchains and establish stable bounds before making them required. Optional tools are diagnostic until adopted; a missing required tool fails clearly.

Count SQLite queries for named operations and check indexed plans for identified hot queries, allowing appropriate scans and accounting for SQLite version differences. For Linux daemons, collect controlled post-startup and repeated-tick `/proc/PID/io` `rchar` deltas and record child scope, permissions, filesystem and kernel conditions. `rchar` includes cached and unrelated reads, not just disk I/O. Use smaps and isolated cgroup `memory.stat` file and anon values to diagnose cache versus process memory. These environment-sensitive diagnostics do not replace deterministic counters.

Record an inapplicable metric, its reason and an applicable substitute; never silently skip it. Pilot the tests and show the working proof before enforcing a new gate. After that proof, expose a language-appropriate `just test-perf` and compose it into `just ci` and every direct CI test path. Record fixture seeds, versions, bounds and evidence in the project verification skill.

To add strict linters, formatters, or typecheckers, or to tighten existing ones, use `setup-strict-checks`. It wires the tools into the justfile and `just ci` and routes to the matching skills: `strict-python-checks`, `strict-typescript-checks`, `strict-js-checks`, `strict-html-checks`, `strict-css-checks`, `strict-cpp-checks`, `strict-rust-checks`, `strict-shell-checks`, `strict-qml-checks`, `strict-lua-checks`, and `strict-config-checks` for justfiles, workflows, Markdown, YAML, TOML, and Dockerfiles.

When writing or changing tests for behavioral logic, use `mutation-testing` to run diff-scoped mutation testing (or targeted semantic mutants when no tool is configured) so the new tests are proven to detect bugs rather than merely execute lines.

When a parser, decoder, CLI, MCP/stdio server, or unsafe boundary needs generated inputs, use `fuzz-testing` to add a bounded `just fuzz` recipe kept outside `just check` and `just test`, and to replay minimized crash seeds in the normal test recipe.

When a web, desktop, or terminal UI needs random valid action sequences to find invariant violations, use `property-ui-testing`. Keep that work on the bounded `just test-ui-properties` recipe. That recipe depends on `_wait-cpu` and stays outside `just check` and `just test`. Web UI runs use Playwright or Bombadil. TUI runs use a PTY and virtual terminal. Desktop Qt runs use offscreen plus accessibility, or `gui-sandbox` when a compositor is required. `gui-sandbox` also covers GTK and compositor TUI runs.

When auditing a test suite for usefulness, speed, or return on investment before deciding what to delete, strengthen, or optimize, use `test-audit` for a read-only 4-phase diagnostic and Q1–Q4 triage. When cleaning up, splitting, or deleting tests, use `test-cleanup` to compare collected cases and verify that retained tests still detect the sampled faults.

After deterministic checks pass and before opening or updating a pull request, use `local-code-review` to run a repo-aware, two-stage pre-PR code review with base-branch rule pinning and a bounded incremental fix-and-re-review loop.

To add a repeatable `just upgrade-deps` recipe (kept outside `just check` and `just ci`) for previewing outdated packages and safely upgrading lockfiles or pinned tools, use `upgrade-deps`.

For Layer 3 runtime verification, expose a `just smoke` recipe whenever a repo ships a CLI, service, or UI (running an end-to-end CLI smoke script, headless Playwright check, or `gui-sandbox` check against the real artifact — see [Layer 3 smoke recipes](references/recipes.md#layer-3-runtime-smoke-recipes-just-smoke)) and compose it into `just ci` when it is fast and hermetic. For single-session interactive work, use `route-task` to route requests into `bug-fix` (repro-first), `investigate` (read-only), `perf-analysis`/`perf-hillclimb` (in `agent-practice-perf`), `kill-comments` (comment-slop cleanup), `test-audit` (read-only test ROI triage), `test-cleanup`, feature, refactor, or `start-project-run`.

When asked to propose agent permissions, start with the project's verified `just` entry points. Inspect each recipe and its forwarded arguments so the proposal reflects what the command can do.

For disk-heavy work, let an ignored `.env.just` select a writable `BUILD_SCRATCH_ROOT`. A configured but unavailable location should produce an actionable error. Keep ordinary defaults portable when no root is configured. Give each invocation a private temp directory. Export TMPDIR before starting child processes. Pass pytest a unique child directory if using --basetemp. Put reusable compiler output in a checkout-specific directory that survives the temp sweep. Leave dependency cache maintenance to the owning tool.

Git does not copy the ignored `.env.just` into a new worktree, so builds there fall back to the system temp directory without warning. Wherever a project reads `BUILD_SCRATCH_ROOT` from `.env.just`, also add `scripts/copy-build-scratch-env` and the `install-worktree-hook` recipe, and run the recipe once in each clone. If the project already has `.env.just` but no hook, add them. See [the worktree hook case](references/recipes.md#why-does-a-new-worktree-write-to-the-system-temp-directory).

Document what `just clean` removes. For a shared scratch disk, mark each owned run and hold a lock for its lifetime. Clean only marked, unlocked runs for the project. Verify repeat cleanup, concurrent sibling builds, and the resulting artifact. When storage fills, check free inodes as well as bytes on the failing path.

When setting up or upgrading any repository to these build standards, add this justfile recipe and make `test`, `typecheck`, `check`, and `ci` depend on it. If the public typecheck recipe is language-suffixed, such as `typecheck-py`, that recipe depends on `_wait-cpu` as well. When the justfile has `fuzz` or `test-ui-properties`, those recipes depend on `_wait-cpu` too. Keep each recipe's existing body and other dependencies. `just` runs `_wait-cpu` once per invocation even when several recipes list it.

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

If `wait-for-cpu` is absent from `PATH`, the recipe does nothing. That is the one missing-tool exception: other missing check tools still fail. `_wait-cpu` writes no files in the repository, so it can sit on `check`. Install `wait-for-cpu`, `build-queue`, `build_queue.py`, and `heavy_lane.py` into `~/.local/bin` with `just install-cpu-gate`. The same recipe also installs `clean-scratch` and `init-sidecar`, and `./install.sh` installs them all beside each other. `wait-for-cpu` is a host-wide build queue: at most N heavy runs at once (default 3), ordered by priority then arrival, each started only when RAM covers its learned peak. Pass `--lane heavy` (or `--heavy`) to serialize full suites behind a single host-wide heavy-check lock before taking a normal slot. Under `just`, the slot stays held until the outermost `just` exits. No timeout runs a job early. `--fail-on-timeout` with `--max-wait` exits 124 instead, and `build-queue status` shows who holds and who waits (including `heavy_lane`). See [CPU-load gating for parallel builds](references/recipes.md#gate-parallel-builds-on-cpu-load-wait-for-cpu).

`clean-scratch` reclaims stale temp and scratch files and directories. It reads optional `${XDG_CONFIG_HOME:-$HOME/.config}/agent-practice/host.toml`. `[fast_tmp]` accepts `path`, `byte_watermark_pct` and `inode_watermark_pct` eviction limits (unset means no pressure eviction; `warn_bytes_pct` and `warn_inodes_pct` are spill warnings and are ignored), `max_age_hours` (default 24), and `skip` and `descend` name lists. `/tmp` itself is skipped whole. Under `[fast_tmp]`, `agent-ops` is never touched, and `pytest-of-*`, `aoci` and `apd-ci` are shared roots whose children age separately. `[disk_scratch]` accepts `path`, `max_age_days` (default 14) and `max_size_gb`. Omitted paths fall back to `TMPDIR` and `BUILD_SCRATCH_ROOT` when those variables name directories. A configured path must already be a directory. Keep machine paths in that local file. Do not put them in shared defaults. The command defaults to `--dry-run`. Pass `--apply` to delete, and `--json` for a machine report of reclaimed bytes and inodes. It skips a directory whose lock PID is still alive, whose flock is busy, or that still has a live Unix socket, and it removes leftover lock or socket files whose owner process is gone. If a watermark or size limit is still exceeded after age cleanup, it removes the oldest remaining eligible children until usage is back under the limit, never evicting a child that changed within the last hour. `--owner KIND:ID` limits a run to build runs whose `.build-scratch-owner` marker equals the argument, at any age. `with-build-scratch` writes that marker under the run lock as `dispatch:`, `pane:` or `session:` plus the ID from `AGENT_OPS_DISPATCH_ID`, `HERDR_PANE_ID` or `CLAUDE_SESSION_ID`, first set wins. Owner cleanup ignores unmarked runs and still skips a run whose flock is busy, that has a live PID file or socket, or that a user process uses as cwd, open file, mapped file or `TMPDIR`. A malformed owner exits 2.

For the optional pytest reminder, the hook matches only a recipe whose single parameter is variadic, such as `test *args:`. A recipe written `test target *args:` or `test +args:` gets no reminder. Place this comment immediately above that recipe in the root justfile. Just would list the comment as the recipe's description, so put the description in a `[doc]` attribute between the comment and the recipe:

```just
# agent-practice-builds: pytest
[doc("Run pytest. Pass options or paths.")]
test *args: _wait-cpu
```

Keep its existing recipe body. Verify a focused selector containing spaces reaches pytest intact. The installed plugin reads the mapping for direct pytest calls issued from the justfile directory. Contributors run the same recipes without installing a plugin.

## Install explicit copies

Deploy built artifacts or copies. A merge or checkout must leave every path the running program watches or loads intact. Never deploy a symlink into a Git worktree, even through another link. Keep unit `ExecStart` commands, live launch paths such as `quickshell -p`, and live `PATH` entries out of worktrees.

Avoid editable installs such as `uv tool install --editable`, `pip install -e`, and `npm link`. Plain `cargo install --path` and `uv tool install <path>` deploy copies. You can point a runtime link to a versioned copy outside Git, such as `~/.local/share/<tool>/<sha>/`. Print the source commit and save it in the install state.

Run `check-live-links home <scratch-home>` after the real installer runs in isolation. For a plugin, add `--repo <repo>` to scope the check to that repo. Stop on any nonzero exit. Use the recipe for the isolated runtime, the explicit live install and its read-only capture. [Install verification recipes](references/recipes.md#verify-an-installed-copy-just-verify-install)

### Isolate installer and uninstall tests

- Point `HOME`, every `XDG_*` directory variable, `UV_TOOL_DIR`, `UV_TOOL_BIN_DIR` and `UV_CACHE_DIR` at scratch. Clear other inherited `UV_*` overrides. Use scratch `$XDG_CONFIG_HOME/systemd/user` and `$XDG_CONFIG_HOME/quickshell`. Redirect custom unit and Quickshell paths too. Isolate the user session bus.
- Give each stub an absolute interpreter, such as `#!/bin/sh`. Write a run marker and assert it in each test that expects the stub to run.
- Add a suite-wide guard that fails on real `uv`, `systemctl --user` or `quickshell` calls on the host. It must also fail on changes under the real HOME. Use a sandbox to catch absolute-path calls that bypass PATH stubs.
- Record before and after listings of the live uv tool store, tool bin, uv cache, systemd user unit and Quickshell directories in the gate log. Resolve those paths before setting scratch overrides. Save both listings even when a test fails.

## Sidecar build path

Use a sidecar when you build and test a third-party or unowned app. Keep the Builds files in a companion directory beside the upstream checkout. The sidecar is the working directory for Builds recipes. `APP_ROOT` names the upstream checkout those recipes exercise. Leave the upstream git tree unchanged: `git -C "$APP_ROOT" status --porcelain` stays empty after the gate.

Run `init-sidecar <upstream_repo> <sidecar_dir>` (or `scripts/init-sidecar` from this checkout) to scaffold the sidecar in one step. It creates `sidecar.toml` recording `app_root`, a working sidecar `justfile` with `APP_ROOT`, `_wait-cpu`, `BUILD_SCRATCH_ROOT` routing, `test`, `check`, `ci`, and `clean` recipes, executable scratch wrappers under `scripts/`, initial `docs/features/README.md` and `.agents/skills/verify-app/SKILL.md`, and writes the local-only pointer `<git-common-dir>/info/agent-practice-sidecar` pointing to `<sidecar_dir>`. That pointer lives inside Git's shared common directory so it works across all linked worktrees and stays invisible to `git status`. Pass `--require-clean` to fail when the upstream checkout is dirty, `--test-cmd` to override the detected test command, `--project-name` to pick the scratch prefix, `--pytest-marker` to annotate the pytest recipe, `--force` to overwrite existing files, or `--json` for machine-readable output.

All Builds tools and hooks resolve sidecars using the unified cross-suite contract in this exact order:

1. Explicit `--sidecar <dir>` flag or `AGENT_PRACTICE_SIDECAR` environment variable.
2. Local-only pointer `<git-common-dir>/info/agent-practice-sidecar` resolved via `git rev-parse --git-common-dir` (inherited by every linked Git worktree).
3. Sidecar-side `sidecar.toml` (with `app_root = "<path>"`) when invoked from inside the sidecar directory.
4. Optional fallback to `[sidecars.*]` in `~/.config/agent-ops/config.toml` when present.

When an upstream checkout has no local justfile and resolves a sidecar with a justfile, the PreToolUse hook (`plugin/hooks/remind.py`) redirects raw test and build runners to `just --justfile <sidecar>/justfile ...` and suggests annotated pytest recipes with `--justfile`. `scripts/verify_features.py`, `scripts/feature_drift.py`, and `scripts/audit_tests.py` read `docs/features/` and the justfile from the sidecar while exercising the upstream tree through `APP_ROOT`, and fail non-zero naming the path when a configured sidecar is missing or unreadable.

The sidecar holds the files Builds already expects in a project we own:

- A justfile that sets `APP_ROOT`, includes `_wait-cpu`, and routes heavy commands through `BUILD_SCRATCH_ROOT` and the existing scratch wrapper so compiler output and test temp files stay outside `APP_ROOT`.
- Strict-check overlays for the languages and configs the sidecar gate runs. Pass those overlay paths to the tools while reading source from `APP_ROOT`.
- `docs/features/` and `.agents/skills/verify-app/SKILL.md` that describe the upstream app.

```just
APP_ROOT := env("APP_ROOT", "../vendor-app")

_wait-cpu:
    @if command -v wait-for-cpu >/dev/null 2>&1; then wait-for-cpu; fi

test *args: _wait-cpu
    #!/bin/sh
    set -eu
    [ -n "${APP_ROOT-}" ] || { echo "missing APP_ROOT" >&2; exit 1; }
    [ -d "$APP_ROOT" ] || { echo "APP_ROOT is not a directory: $APP_ROOT" >&2; exit 1; }
    exec scripts/with-build-scratch sh -c 'cd "$APP_ROOT" && python3 -m pytest "$@"' sh "$@"

check: _wait-cpu test
ci: _wait-cpu check
```

Keep the upstream project's native commands in those recipe bodies. Run `just ci` from the sidecar, or `just --justfile <sidecar>/justfile ci`. A missing sidecar justfile, a missing `APP_ROOT`, or an `APP_ROOT` that is not a directory fails with a named error. A repository that already owns its justfile keeps the in-repo layout when no sidecar is configured.

## Decide what belongs in the build interface

The [worked cases](references/recipes.md#worked-build-decisions) show how to
choose a verification gate, test cleanup during a build, and decide whether
a hook has enough information to suggest a command.

When one repository names a capability shipped by another, trace what the
consumer test actually reads. If it checks only local text, record the
provider revision and compare the referenced name with the shipped entry.
Report the consumer gate and the package match separately. The
[Architecture and Diagramming example](references/recipes.md#does-a-passing-consumer-test-prove-the-provider-ships-the-named-skill)
shows what each check establishes.

For a migration with independently updated callers, test both mixed-version
pairs as well as the two matching pairs. Exercise the underlying recipe in
each pairing so a missing hint is distinguishable from a broken build.
See the [worked reminder migration](references/recipes.md#can-a-host-and-its-project-migrate-on-different-days).
