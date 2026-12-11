---
kind: architecture
status: active
last_verified: 2026-12-11
---

# Agent Practice Builds architecture

Agent Practice Builds helps coding agents find, configure and run a project's verification commands through `just` recipes. It ships 20 skills and an optional hook that suggests the annotated pytest recipe. The repository also provides four POSIX shell scripts. Two manage scratch directories, one copies scratch settings into new Git worktrees, and one waits for CPU load to drop before a build.

The skills live under `plugin/skills/`:

- `agent-practice-builds` finds a project's checks, puts them behind `just` recipes and hands verification to an implementer.
- `setup-strict-checks` picks the strict-check skills a project needs and wires their recipes into `just check` and `just ci`.
- `strict-python-checks`, `strict-typescript-checks`, `strict-rust-checks`, `strict-shell-checks`, `strict-qml-checks` and `strict-lua-checks` each set up the strict linters, formatters and typecheckers for one language.
- `strict-config-checks` sets up checks for the justfile, GitHub Actions workflows, Markdown, YAML, TOML and Dockerfiles.
- `mutation-testing` guides diff-scoped mutation testing when writing or changing tests, with optional `mutate-*` recipes kept outside `just check`.
- `test-cleanup` splits oversized test files along module boundaries, removes tests that prove nothing, and requires fail-before/pass-after plus targeted mutation evidence before calling the cleanup coverage-neutral.
- `local-code-review` runs a two-stage, repo-aware pre-PR code review with base-branch rule pinning and a bounded incremental fix-and-re-review loop.
- `upgrade-deps` wires on-demand `just upgrade-deps` recipes (kept outside `just check`) for previewing outdated packages and upgrading lockfiles and pinned tools safely.
- `route-task` routes coding work to the relevant workflow.
- `bug-fix`, `investigate`, `kill-comments` and `perf-hillclimb` cover bug fixes, read-only investigations, comment cleanup and measured performance improvements.
- `create-verification-skill` sets up runtime verification for a repository, and `migrate-features` documents features that already ship.

Each picture below follows specific files. The [diagram index](diagrams/README.md) lists the sources and how to render them.

## Who uses the plugin, and what it touches

![System context: contributor, coding agent host, target project CI, target project, Agent Practice Builds, Agent Practice Docs, Agent Practice Sprawl](diagrams/context.png)

A contributor installs the plugin for one coding agent host: Claude Code, Codex, Grok or Antigravity. The host loads the skills and passes shell tool calls to the hook. The hook reads only the target project's justfile and never runs a command. CI and contributors run the same recipes without the plugin. This repository's own `just ci` also calls two companion tools: `agent-practice-docs check --strict` and `agent-practice-sprawl check --no-update`. The picture follows [install.sh](../install.sh), the [justfile](../justfile) and [remind.py](../plugin/hooks/remind.py).

## How the repository's files fit together

![Containers: justfile, install.sh, marketplace and plugin manifests, skills, hook registration, remind.py, test_hook.py, scratch scripts](diagrams/container.png)

The justfile is the entry point. Its `install` recipe calls `install.sh`, which hands off to the host's own `plugin install` command. Claude and Codex find the plugin through the two marketplace manifests. Both manifests are named `agent-practice-builds-local` and point at `./plugin`. Grok and Antigravity install `plugin/` directly. Two hook registration files start `remind.py`:

- `plugin/hooks/hooks.json` registers it for Claude Code, Codex and Grok.
- `plugin/hooks.json` registers it for Antigravity, together with a second `--deliver` call.

The `test` recipe runs every test file inside the scratch wrapper:

- `tests/test_hook.py` runs `remind.py` with each host's event format.
- `tests/test_remind_unit.py` exercises the hook in-process to speed up mutation testing. See [the unit-test split plan](plans/2026-12-06-tests-unit-split.md).
- `tests/test_skills.py` checks each skill's name and description, that the router and main skill name every strict-check skill, and that `docs/install.md` gives the right skill count.
- `tests/test_wait_for_cpu.py` tests the CPU gate with controlled load samples.
- `tests/test_worktree_hook.py` creates real worktrees and checks what the copy hook does.

`lint` runs shfmt and ShellCheck over `install.sh` and the four scripts. `lint-py` runs Ruff over `plugin/` and `tests/`, and `typecheck-py` runs basedpyright in strict mode. [pyproject.toml](../pyproject.toml) holds these development tools plus `pytest` and `mutmut` (used by optional `just mutate-py`), locked in `uv.lock`. It checks the hook against Python 3.10, the floor in the install guide, and the tests against 3.12. The code keeps its own line wrapping: `ruff format` would push the hook past its Sprawl budget. `format-check-config` checks the justfile with `just --fmt` and the TOML files with taplo. `lint-config` runs markdownlint-cli2 over the Markdown files, `taplo lint` over the TOML files, and `yamllint --strict` over YAML files. These two recipes are the ones `strict-config-checks` teaches, so this repository runs its own config advice. [mise.toml](../mise.toml) pins each tool's version. `.taplo.toml` keeps the one-line arrays the companion tools write, and `.markdownlint-cli2.yaml` turns off only line length. `clean` runs the cleaner. `install-worktree-hook` stores the post-checkout hook in the checkout's own git config, so git runs `copy-build-scratch-env` after each `git worktree add`.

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

`BUILD_SCRATCH_ROOT` is the scratch directory a user sets, usually in an ignored `.env.just` file. When it is unset, the wrapper runs the command unchanged. When it is set, the wrapper creates a private run directory named `agent-practice-builds.XXXXXXXX` under that root. It exports the directory as `TMPDIR` and takes an exclusive `flock` on it. Under that lock it writes the run marker, a `.build-scratch-project` file holding the project name, then runs the command. Each step uses `exec`, so the recipe exits with the command's own status. An empty or unusable root, a missing `flock` or a failed `mktemp` stops the run with exit 1. The picture follows [scripts/with-build-scratch](../scripts/with-build-scratch).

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

## How install.sh picks a host command

![Activity: install.sh checks its argument and the host CLI, then runs that host's plugin install](diagrams/install.png)

The installer accepts exactly one host name from `claude`, `codex`, `grok` and `agy` (Antigravity). It prints usage and exits 0 for `-h` or `--help`. Invalid arguments exit 2, and a host CLI missing from `PATH` exits 127. For Codex, the script adds the marketplace and plugin, then trusts the plugin's hooks if `agent-ops` supports `trust-codex-hooks --plugin`. If that command is unavailable, the installer prints a warning and finishes successfully. Each other host takes a single install command. Grok's install passes `--trust`. The picture follows [install.sh](../install.sh).
