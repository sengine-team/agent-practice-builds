---
kind: architecture
status: active
last_verified: 2026-12-05
---

# Agent Practice Builds architecture

Agent Practice Builds is an agent plugin that helps coding agents find, configure and run a project's verification commands through `just` recipes. It ships nine skills, an optional hook that suggests the annotated pytest recipe, and two POSIX shell scripts that put temporary build files on a scratch disk.

The nine skills live under `plugin/skills/`:

- `agent-practice-builds` finds a project's checks, puts them behind `just` recipes and hands verification to an implementer.
- `setup-strict-checks` picks the strict-check skills a project needs and wires their recipes into `just check` and `just ci`.
- `strict-python-checks`, `strict-typescript-checks`, `strict-rust-checks`, `strict-shell-checks`, `strict-qml-checks` and `strict-lua-checks` each set up the strict linters, formatters and typecheckers for one language.
- `strict-config-checks` sets up checks for the justfile, GitHub Actions workflows, Markdown, YAML, TOML and Dockerfiles.

Each picture below follows specific files. The [diagram index](diagrams/README.md) lists the sources and how to render them.

## Who uses the plugin, and what it touches

![System context: contributor, coding agent host, target project CI, target project, Agent Practice Builds, Agent Practice Docs, Agent Practice Sprawl](diagrams/context.png)

A contributor installs the plugin for one coding agent host: Claude Code, Codex, Grok or Antigravity. The host loads the skills and passes shell tool calls to the hook. The hook reads only the target project's justfile and never runs a command. CI and contributors run the same recipes without the plugin. This repository's own `just ci` also calls two companion tools: `agent-practice-docs check --strict` and `agent-practice-sprawl check --no-update`. The picture follows [install.sh](../install.sh), the [justfile](../justfile) and [remind.py](../plugin/hooks/remind.py).

## How the repository's files fit together

![Containers: justfile, install.sh, marketplace and plugin manifests, skills, hook registration, remind.py, test_hook.py, scratch scripts](diagrams/container.png)

The justfile is the entry point. Its `install` recipe calls `install.sh`, which hands off to the host's own `plugin install` command. Claude and Codex find the plugin through the two marketplace manifests. Both manifests are named `agent-practice-builds-local` and point at `./plugin`. Grok and Antigravity install `plugin/` directly. Two hook registration files start `remind.py`:

- `plugin/hooks/hooks.json` registers it for Claude Code, Codex and Grok.
- `plugin/hooks.json` registers it for Antigravity, together with a second `--deliver` call.

The `test` recipe runs the hook tests inside the scratch wrapper, and `clean` runs the cleaner.

## How the hook decides whether to suggest a recipe

![Activity: remind.py reads the event, rejects shell syntax, normalizes the command, finds the marker, and replies](diagrams/hook-reminder.png)

The hook suggests a recipe only for a plain pytest call. It gives no suggestion when the command contains a line break or any of the shell characters ``; & | < > ( ) ` $ * ? [ ] # ~ \``. It drops a leading `uv run` and treats `python -m pytest` or `python3 -m pytest` as `pytest`. Help and version flags get no suggestion.

The hook then reads only the first justfile it finds in the call's directory. It looks for `justfile`, then `Justfile`, then `.justfile`. The marker is the comment `# agent-practice-builds: pytest`. The hook suggests a recipe only when exactly one marker is followed by a recipe whose only parameter is a `*NAME` one, such as `test *args:`. Attribute lines such as `[doc("...")]` may sit between the marker and the recipe. A recipe such as `test path *args:` or `test +args:` does not match.

Antigravity keeps a hook's reason inside the host, so `remind.py` saves the suggestion to a per-conversation file. On the next model call, `--deliver` reads the file, deletes it and injects the message. The picture follows [plugin/hooks/remind.py](../plugin/hooks/remind.py).

## How a recipe run gets its own scratch directory

![Activity: with-build-scratch checks BUILD_SCRATCH_ROOT, creates and locks a run directory, writes the marker and runs the command](diagrams/scratch-wrapper.png)

`BUILD_SCRATCH_ROOT` is the scratch directory a user sets, usually in an ignored `.env.just` file. When it is unset, the wrapper runs the command unchanged. When it is set, the wrapper creates a private run directory named `agent-practice-builds.XXXXXXXX` under that root. It exports the directory as `TMPDIR` and takes an exclusive `flock` on it. Under that lock it writes the run marker, a `.build-scratch-project` file holding the project name, then runs the command. Each step uses `exec`, so the recipe exits with the command's own status. An empty or unusable root, a missing `flock` or a failed `mktemp` stops the run with exit 1. The picture follows [scripts/with-build-scratch](../scripts/with-build-scratch).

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

The installer accepts exactly one host name: `claude`, `codex`, `grok` or `agy` (Antigravity). `-h` or `--help` prints usage and exits 0. Any other argument exits 2, and a host CLI missing from `PATH` exits 127. Codex takes two commands: one adds the marketplace and one adds the plugin. Each other host takes a single install command. Grok's install passes `--trust`. The picture follows [install.sh](../install.sh).
