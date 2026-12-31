---
kind: architecture
status: active
last_verified: 2026-12-13
---

# Agent Practice Builds architecture

Agent Practice Builds helps coding agents find, configure and run a project's verification commands through `just` recipes. It ships 26 skills and an optional hook that suggests the annotated pytest recipe and redirects raw test or build commands to local or sidecar justfiles. The repository also provides six POSIX shell scripts. Two manage scratch directories, one copies scratch settings into new Git worktrees, one waits for CPU load to drop before a build, one reclaims stale temp and scratch directories, and one initializes sidecar build directories for unowned upstream repositories.

The skills live under `plugin/skills/`:

- `agent-practice-builds` finds a project's checks, puts them behind `just` recipes and hands verification to an implementer.
- `setup-strict-checks` picks the strict-check skills a project needs, loads `mutation-testing`, `fuzz-testing`, and `property-ui-testing` when the project needs them, wires the language-skill recipes into `just check` and `just ci`, and keeps `mutate-*`, `fuzz`, and `test-ui-properties` outside `just check` and `just test`.
- `strict-python-checks`, `strict-typescript-checks`, `strict-js-checks`, `strict-html-checks`, `strict-css-checks`, `strict-cpp-checks`, `strict-rust-checks`, `strict-shell-checks`, `strict-qml-checks` and `strict-lua-checks` each set up the strict linters, formatters and typecheckers for one language.
- `strict-config-checks` sets up checks for the justfile, GitHub Actions workflows, Markdown, YAML, TOML and Dockerfiles.
- `mutation-testing` guides diff-scoped mutation testing when writing or changing tests, with optional `mutate-*` recipes kept outside `just check`.
- `fuzz-testing` guides bounded fuzzing of parsers, decoders, CLIs, MCP/stdio servers, OpenAPI, GraphQL, and gRPC APIs, and unsafe boundaries, with a `just fuzz` recipe kept outside `just check` and `just test`. Each minimized crash seed is committed, then replayed by the normal test recipe.
- `property-ui-testing` explores random valid UI action sequences against core invariants on web, desktop, and terminal UIs, including TUI PTY runs and desktop accessibility checks, with a bounded `just test-ui-properties` recipe kept outside `just check` and `just test`. Desktop Qt runs use offscreen plus accessibility, or `gui-sandbox` when a compositor is required. `gui-sandbox` also covers GTK and TUI runs that need a compositor. Each shrunk failure is committed, then replayed by the normal test recipe.
- `test-audit` runs a read-only 4-phase diagnostic over a test suite (timing capture, static usefulness and speed-hazard audit, Pareto mutation probe, and Q1–Q4 ROI triage) and hands off each quadrant to `test-cleanup`, `mutation-testing`, `design-test-boundaries`, or `agent-practice-perf`.
- `test-cleanup` groups tests by behavior, compares collected cases and checks that retained tests still detect faults caught before cleanup.
- `local-code-review` runs a two-stage, repo-aware pre-PR code review with base-branch rule pinning and a bounded incremental fix-and-re-review loop.
- `upgrade-deps` wires on-demand `just upgrade-deps` recipes (kept outside `just check`) for previewing outdated packages and upgrading lockfiles and pinned tools safely.
- `route-task` routes coding work to the relevant workflow.
- `bug-fix`, `investigate` and `kill-comments` cover bug fixes, read-only investigations and comment cleanup (performance playbooks `perf-analysis` and `perf-hillclimb` moved to `agent-practice-perf`).
- `create-verification-skill` sets up runtime verification for a repository, and `migrate-features` documents features that already ship.

Each picture below follows specific files. The [diagram index](diagrams/README.md) lists the sources and how to render them.

## Who uses the plugin, and what it touches

![System context: contributor, coding agent host, target project CI, target project, Agent Practice Builds, Agent Practice Docs, Agent Practice Sprawl](diagrams/context.png)

A contributor installs the plugin for any combination of Claude Code, Codex, Grok and Antigravity. The host loads the skills and passes shell tool calls to the hook. The hook reads the target project's justfile to choose a recipe. CI and contributors run the same recipes without the plugin. This repository's own `just ci` also calls two companion tools: `agent-practice-docs check --strict` and `agent-practice-sprawl check --no-update`. The picture follows [install.sh](../install.sh), the [justfile](../justfile) and [remind.py](../plugin/hooks/remind.py).

## How the repository's files fit together

![Containers: justfile, install.sh, marketplace and plugin manifests, skills, hook registration, remind.py, test_hook.py, scratch scripts](diagrams/container.png)

The justfile is the entry point. Its `install` recipe calls `install.sh`, which stages one content-hashed tree and then registers each selected host. Claude and Codex find the plugin through the two marketplace manifests. Both manifests are named `agent-practice-builds-local` and point at `./plugin`. Grok installs the staged `plugin/` directory. Antigravity installs a staged bundle of its own. Two hook registration files start `remind.py`:

- `plugin/hooks/hooks.json` registers it for Claude Code, Codex and Grok.
- `plugin/hooks.json` registers it for Antigravity, together with a second `--deliver` call.

`remind.py` reads the event and words the reply. `guidance.py` decides what to say, `raw_commands.py` recognises raw test and build commands, and `sidecar/` finds the justfile that owns the folder.

Each command under `scripts/` is a short entry script that parses its options and calls a package. The commands that `install.sh` copies to `~/.local/bin` share `scripts/practice_builds/`, which `scripts/install-helper-package` copies beside them. The commands that run only from a checkout have their own packages: `comment_audit/`, `feature_proofs/`, `review_state/`, `smell_audit/` and `test_roi/`.

The `test` recipe runs every test file inside the scratch wrapper:

- `tests/test_hook.py` runs `remind.py` with each host's event format.
- `tests/test_remind_unit.py` exercises the hook in-process to speed up mutation testing.
- `tests/test_skills.py` checks each skill's name and description, that the router and main skill name every strict-check skill, and that `docs/install.md` gives the right skill count.
- `tests/test_install_stage.py` and `tests/test_install_hosts.py` drive `install.sh` with host substitutes. `tests/install_fixture.py` supplies those substitutes. `tests/installer/test_dropped_helpers.py` verifies that an upgrade deletes only the helper files an earlier version installed.
- `tests/test_custom_lint_replay.py` runs the fail-closed custom-lint fixture.
- `tests/test_wait_for_cpu.py` checks that the old `wait-for-cpu` flags and exit codes still work on top of the build queue. `tests/test_build_queue.py` checks priority order, aging, crash recovery, corrupt state files, slot anchors and the RAM check. Both use `tests/queue_fixture.py`, which gives each test a private queue state folder.
- `tests/test_worktree_hook.py` checks that a new worktree receives the scratch setting. `tests/test_worktree_hook_guards.py` checks the cases that copy nothing. Both use `tests/worktree_fixture.py`.
- `tests/test_sidecar_build.py` and `tests/test_sidecar_hook.py` verify `init-sidecar`, linked worktree inheritance through `<git-common-dir>/info/agent-practice-sidecar`, clean upstream `git status`, sidecar resolution in `verify_features.py`, `feature_drift.py`, and `audit_tests.py`, and 4-host PreToolUse redirects via `plugin/hooks/sidecar/`.

`lint` runs shfmt and ShellCheck over `install.sh` and the shell scripts in `scripts/`. `lint-py` runs Ruff over `plugin/`, `scripts/` and `tests/`, and `typecheck-py` runs basedpyright in strict mode. [pyproject.toml](../pyproject.toml) holds these development tools plus `pytest` and `mutmut` (used by optional `just mutate-py`), locked in `uv.lock`. It checks the hook against Python 3.10, the floor in the install guide, and the tests against 3.12. The code keeps its own line wrapping: `ruff format` would push the hook past its Sprawl budget. `format-check-config` checks the justfile with `just --fmt` and the TOML files with taplo. `lint-config` runs markdownlint-cli2 over the Markdown files, `taplo lint` over the TOML files, and `yamllint --strict` over YAML files. These two recipes are the ones `strict-config-checks` teaches, so this repository runs its own config advice. [mise.toml](../mise.toml) pins each tool's version. `.taplo.toml` keeps the one-line arrays the companion tools write, and `.markdownlint-cli2.yaml` turns off only line length. `clean` runs the cleaner. `install-worktree-hook` stores the post-checkout hook in the checkout's own git config, so git runs `copy-build-scratch-env` after each `git worktree add`.

## How the hook decides whether to suggest a recipe

![Activity: remind.py reads the event, rejects shell syntax, normalizes the command, finds the marker, and replies](diagrams/hook-reminder.png)

The hook suggests a recipe only for a plain pytest call. It gives no suggestion when the command contains a line break or any of the shell characters ``; & | < > ( ) ` $ * ? [ ] # ~ \``. It drops a leading `uv run` and treats `python -m pytest` or `python3 -m pytest` as `pytest`. Help and version flags get no suggestion.

The hook then reads only the first justfile it finds in the call's directory. It looks for `justfile`, then `Justfile`, then `.justfile`. The marker is the comment `# agent-practice-builds: pytest`. The hook suggests a recipe only when exactly one marker is followed by a recipe whose only parameter is a `*NAME` one, such as `test *args:`. Attribute lines such as `[doc("...")]` may sit between the marker and the recipe. A recipe such as `test path *args:` or `test +args:` does not match.

Antigravity keeps a hook's reason inside the host, so `remind.py` saves the suggestion to a per-conversation file. On the next model call, `--deliver` reads the file, deletes it and injects the message. The picture follows [plugin/hooks/remind.py](../plugin/hooks/remind.py).

## How setup-strict-checks adopts strict checks in a repository

![Activity: survey the languages, add each strict-check skill's recipes, compose the gate, baseline existing debt, then prove the gate fails](diagrams/strict-checks-setup.png)

`setup-strict-checks` is the entry point. Each language skill adds its own tools, config and recipes. The recipe names carry a language suffix, such as `lint-py` or `format-check-rs`, so two languages can share one justfile. The router owns the justfile header: `set shell := ["sh", "-eu", "-c"]`, `set positional-arguments` and the `default` recipe. It then composes the suffixed recipes into `format-check`, `lint`, `typecheck` and `test`, and orders `check` fast first.

Every check recipe follows the same rules. It never writes files. It lists files with `git ls-files`. It fails when a language has no files to check, and when its tool is missing. Config checks are the one exception: a repository with no YAML, for example, has nothing to check, so that recipe passes.

A repository with many existing findings does not loosen its rules. It records the count per tool. Where the tool writes its own baseline, such as `basedpyright --writebaseline`, it commits that file. Otherwise it scopes strict zones by path and commits the list of excluded paths with a check that fails if the list grows. The last steps prove the gate: a deliberate error must fail it, and so must a tool removed from `PATH`. This step caught real gaps: qmllint passes on warnings without `--max-warnings 0`, and lua-language-server's `--check` exits 0 on findings before version 3.13.6. The picture follows [plugin/skills/setup-strict-checks/SKILL.md](../plugin/skills/setup-strict-checks/SKILL.md).

## How a recipe run gets its own scratch directory

![Activity: with-build-scratch checks BUILD_SCRATCH_ROOT, creates and locks a run directory, writes the marker and runs the command](diagrams/scratch-wrapper.png)

`BUILD_SCRATCH_ROOT` is the scratch directory a user sets, usually in an ignored `.env.just` file. When it is unset, the wrapper runs the command unchanged. When it is set, the wrapper creates a private run directory named `agent-practice-builds.XXXXXXXX` under that root. It exports the directory as `TMPDIR` and takes an exclusive `flock` on it. Under that lock it writes the run marker, a `.build-scratch-project` file holding the project name, and, when `AGENT_OPS_DISPATCH_ID`, `HERDR_PANE_ID` or `CLAUDE_SESSION_ID` is set, a `.build-scratch-owner` file naming that owner. Then it runs the command. Each step uses `exec`, so the recipe exits with the command's own status. An empty or unusable root, a missing `flock` or a failed `mktemp` stops the run with exit 1. The picture follows [scripts/with-build-scratch](../scripts/with-build-scratch).

## How a new worktree gets the scratch setting

![Activity: copy-build-scratch-env checks that this is a new linked worktree, that the main .env.just is a regular file, and that the target is absent and ignored, then links a private copy into place](diagrams/worktree-hook.png)

`git worktree add` does not copy ignored files, so a new worktree has no `.env.just`. Without it, builds there fall back to the system temp directory without warning. Where `/tmp` is a memory-backed tmpfs with a per-user quota, a few parallel test runs can fill it and stop every tool that needs a temp file.

`install-worktree-hook` stores a post-checkout hook in `.git/config`. The hook finds `copy-build-scratch-env` through the main worktree, so it works in every linked worktree. The script copies only when all of these hold:

- Git reports a new checkout: three arguments, flag 1, and an old id of all zeros that is 40 or 64 characters long.
- This is a linked worktree of a non-bare repository, not the main one.
- The main `.env.just` is a regular file, not a symlink.
- No `.env.just` exists here yet, not even as a symlink.
- Git ignores `.env.just` in this worktree, so the copy cannot be committed.

It writes a private temp file, then links it into place with `ln`, which fails rather than overwrite a file another process made first. Every path exits 0, so the hook never fails a checkout. A failed git, `cd`, `mktemp` or `cat` command prints a message and copies nothing. Two cases get no copy. `git worktree add --no-checkout` runs no post-checkout hook. A clone made with `--separate-git-dir` makes git list the git directory as the main worktree, so there is no `.env.just` to copy. The case "Why does a new worktree write to the system temp directory?" in the [recipe examples](../plugin/skills/agent-practice-builds/references/recipes.md) gives the manual fix for each. The picture follows [scripts/copy-build-scratch-env](../scripts/copy-build-scratch-env).

## How cleanup decides which runs to remove

![Activity: clean-build-scratch walks PROJECT.* entries, skips unsafe, locked or other-project runs, and removes the rest](diagrams/scratch-cleanup.png)

The cleaner removes a run directory only when every check passes:

- The directory is real, is owned by the current user, and holds a regular `.build-scratch-project` run marker.
- No build holds its lock.
- Under the lock, the marker contains exactly the project name.

A busy lock, a stray entry or another project's marker means the cleaner skips that directory. This is how cleaning `acme` leaves runs from `acme.api` in place. Unexpected failures from `flock`, `cmp` or `rm` stop the cleaner with that command's status.

The cleaner first checks its one argument, the project name, and exits 2 if it is missing, empty or contains `/`. After that check, an unset `BUILD_SCRATCH_ROOT` means it exits 0 without touching anything. The picture follows [scripts/clean-build-scratch](../scripts/clean-build-scratch).

`clean-scratch` is a separate host helper. It reads optional `host.toml` settings and the `TMPDIR` and `BUILD_SCRATCH_ROOT` fallbacks, then reclaims stale temp and scratch directories. It defaults to a dry run and deletes only with `--apply`. With `--owner KIND:ID` it reclaims only runs whose `.build-scratch-owner` marker, written by `with-build-scratch` under the run lock, names that owner.

## How install.sh stages one tree and registers each host

![Activity: install.sh selects hosts, stages one content-hashed tree, then registers or removes each host](diagrams/install.png)

`install.sh` is the only installer. The scratch scripts do not register plugins. The script owns host selection, the staged tree, and the registration calls.

The default selection is `auto`: every supported CLI found on `PATH`, with a skip message for each missing CLI. If none are available, it exits 1 before staging, even for a dry run. `--host all` and an explicit list (`claude`, `codex`, `grok`, `agy`, a comma list, or repeated `--host`) require every named CLI and exit 1 before writing anything when one is missing. `--host none` stages the tree and registers nobody. `--dry-run` prints the plan and writes nothing. `--uninstall` removes registrations and does not publish a new tree. `-h` and `--help` print usage and exit 0. Any other argument exits 2. A positional host name still works and prints a deprecation warning.

Staging writes one directory under `${XDG_DATA_HOME:-$HOME/.local/share}/agent-practices/agent-practice-builds/versions/`, named by a Git tree hash of the plugin and the marketplace manifests. A lock on that staging directory keeps two runs from publishing at once. Claude Code and Codex register that staged marketplace. Grok installs the staged `plugin/` directory with `--trust`. Antigravity validates and installs a staged bundle that keeps its own hook manifest and drops `hooks/hooks.json`. For Codex, a trust helper that accepts `--plugin` runs after install. A missing or older helper prints one warning and the install still succeeds. A trust command that runs and fails exits 1.

The [installation guide](install.md) is the operator walkthrough. The picture follows [install.sh](../install.sh).
