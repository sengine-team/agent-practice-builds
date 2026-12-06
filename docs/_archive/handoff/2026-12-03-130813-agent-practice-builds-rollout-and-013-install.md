---
kind: archive
status: retired
created_at: "2026-12-03T13:08:32Z"
owner: "agent:claude"
branch: "main"
scope: "just-conventions-rollout"
worktree: "/mnt/work/projects/agent-practice-builds"
base_commit: "226e1d8b2d90fda0fa7f682e653c4524578e58e7"
handoff_reason: "user_requested"
host: "claude-code"
created: "2026-12-03T13:08:32Z"
last_verified: "2026-12-06"
---

# Agent Practice Builds just conventions rollout and 0.1.3 install

> **Retired — superseded by `docs/handoff/2026-12-06-024722-agent-practice-builds-014-strict-checks-and-worktree-hook.md`.**

## Goal

Apply the Agent Practice Builds just conventions to every agent-practice repo, fix what the rollout exposed in this repo, and install the latest plugin on every host.

## Done

- This repo: `just test` forwards unittest selectors (e765473). The hook accepts `[doc("...")]` lines between the pytest marker and its recipe (6555348). `recipes.md` explains how to copy the scratch scripts (ad97cc5). The cleaner is shfmt-formatted and `just check` runs a new `lint` recipe (f60e84c). Version 0.1.3 was released (226e1d8). All are pushed.
- All six other repos adopted the conventions after loading the skill, each through its own session: architecture 2339f21 (pushed), writing-code dc25381, building e1b2cef and 15ef546 (local), docs 9fca88e, sprawl 66e6060e, diagramming f5855d4 (pushed, with owner approval to replace its Perl lock helper).
- 0.1.3 is installed for Claude, Codex, Grok and agy from the snapshot `~/.local/share/agent-practices/host-providers/agent-practice-builds/226e1d8b2d90fda0fa7f682e653c4524578e58e7`. The installed hook suggested `just test -k 'one or two' -v` against the sprawl justfile with the `[doc]` form.

## Not yet done

- Two old f3b9167 snapshot folders are unused but still on disk. The owner has not answered whether to delete them.
- architecture, docs, sprawl and writing-code still carry the pre-shfmt `clean-build-scratch`. Only formatting differs. Each repo can pick it up the next time it syncs the scripts.
- Sessions that started before the install still run 0.1.2 until they restart.

## Failed approaches

- `grok plugin uninstall <id>` fails. Grok uninstalls only by name, so the old and new entries had to be removed together and the new one reinstalled.

## Key decisions

- Each repo's own session made its changes after loading the skill. Nothing was edited under a running session.
- The version was bumped to 0.1.3 because hosts can skip an update when the version is unchanged.
- The hook skips attribute lines, so the marker no longer shows up as the recipe description in `just --list`.

## Current state

`main` matches `origin/main` at the base commit, apart from this handoff commit. The working tree is clean, with no unfinished edits, stashes or other branches. `just ci` passed before the last push, with one advisory Sprawl warning: tests are at 57 of 60 lines.

## Pointers

- `justfile`
- `plugin/hooks/remind.py`
- `tests/test_hook.py`
- `plugin/skills/agent-practice-builds/references/recipes.md`
- `docs/install.md`
- `~/.local/share/agent-practices/host-providers/agent-practice-builds/f3b9167612580adbaa40af8d8070d7687130d6f2`
- `~/.local/share/agent-practice-builds/f3b9167612580adbaa40af8d8070d7687130d6f2`
- Codex config backup from before the reinstall: `/tmp/claude-1000/-mnt-work-projects-agent-practice-builds/c719e2a7-e206-4a1d-96e8-428a78f91690/scratchpad/codex-config.toml.bak` (scratch, may be cleared)

## Resume steps

1. Run `git status -sb` and `just ci`.
2. Ask the owner whether to delete the two f3b9167 snapshot folders. Confirm first that no host lists them: `claude plugin list`, `codex plugin list`, `grok plugin list` and `agy plugin list`.
3. Push the handoff commit only if the owner asks.

## Setup & warnings

- `just ci` needs shfmt, shellcheck, agent-practice-docs and agent-practice-sprawl on PATH.
- `BUILD_SCRATCH_ROOT` can be set in the ignored `.env.just`.
- A new release needs a version bump in the three `plugin/.*/plugin.json` files and a new snapshot folder, followed by a reinstall on each host.
