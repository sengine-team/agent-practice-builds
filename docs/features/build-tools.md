---
kind: feature
status: draft
last_verified: 2026-12-11
actors: [human, llm]
surfaces: [cli]
---

# Install the plugin and manage build scratch space

## Agent Index

- **Kind:** feature
- **Status:** draft
- **Read when:** Installing a host plugin or setting up local build storage.

## Sub-features

- `feat.host-install` (`human` / `cli`) Stage one tree with `./install.sh` and register it with the selected hosts. `auto` uses every CLI on PATH, `all` requires four, and `none` stages only.
- `feat.scratch-run` (`llm` / `cli`) Give a command a private temporary directory.
- `feat.scratch-clean` (`human` / `cli`) Reclaim completed project runs.
- `feat.worktree-settings` (`human` / `cli`) Copy scratch settings into new Git worktrees.
- `feat.cpu-wait` (`llm` / `cli`) Wait for CPU capacity before running a command.

## How to get to it

Run the commands from this checkout. The [manual](../manual.md) covers scratch configuration.
The [installation guide](../install.md) covers host prerequisites and registration.

## Driving it

- Run `./install.sh --dry-run` from this checkout. With a supported CLI on PATH, it prints the plan for every detected host and writes nothing. With none on PATH, it exits 1. `./install.sh --host none` stages one version and calls no host CLI. `./install.sh --host all` exits 1 before writing when any of the four CLIs is missing. A usage error exits 2.
- Run `just install --host codex`, substituting `claude`, `grok` or `agy` for another host. Start a fresh session and look for the plugin's skills.
- On Linux with util-linux `flock`, set `BUILD_SCRATCH_ROOT` to an existing writable scratch directory. Run `scripts/with-build-scratch printenv TMPDIR` to see the private run directory.
- With the same root, run `scripts/clean-build-scratch agent-practice-builds`. Completed, marked runs disappear. Locked runs stay in place.
- In the main worktree of a disposable clone, create an ignored `.env.just` with `printf 'BUILD_SCRATCH_ROOT=%s\n' "$BUILD_SCRATCH_ROOT" > .env.just`. Run `just install-worktree-hook`, then `git worktree add --detach ../scratch-copy HEAD`. Expect `cmp .env.just ../scratch-copy/.env.just` to exit zero.
- Run `scripts/wait-for-cpu --window 1 -- true` on Linux. A successful run exits zero. Use `just install-cpu-gate` to install the command for your user.

## Gotchas

Without a configured scratch root the wrapper runs the command with its existing environment.
The CPU gate proceeds after its wait limit unless you pass `--fail-on-timeout`.
The installer tests use substitutes for all four host CLIs in disposable homes. They exercise installation, updates from a changed checkout and uninstallation.
