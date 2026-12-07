---
kind: archive
status: retired
created_at: "2026-12-06T02:47:22Z"
owner: "agent:claude"
branch: "main"
scope: "just-conventions-rollout"
worktree: "/mnt/work/projects/agent-practice-builds"
base_commit: "cc02753084f18c9b9955b404d88a85f05f84579f"
supersedes: "2026-12-03-130813-agent-practice-builds-rollout-and-013-install.md"
handoff_reason: "user_requested"
host: "claude-code"
created: "2026-12-06T02:47:22Z"
last_verified: "2026-12-07"
---

# Agent Practice Builds 0.1.4: strict checks and the worktree hook

> **Retired — superseded by `docs/handoff/docs/handoff/2026-12-07-033100-agent-practice-builds-0110-mutation-review-and-dogfooding.md`.**

## Goal

Review and finish the strict language check skills another session started, merge the pdomain session's worktree `.env.just` hook, release both as 0.1.4 on every host, and document them.

## Done

- Strict checks (da4da5c): the `setup-strict-checks` router and eight language skills for Python, TypeScript, Rust, Shell, QML, Lua and config files. Every recipe uses a language suffix such as `lint-py`, runs under POSIX `sh`, lists files with `git ls-files`, and fails when its tool is missing. Subagents ran each recipe against the real tool. `tests/test_skills.py` checks names, descriptions, cross references and the skill count in `docs/install.md`.
- Worktree hook (1def2aa, 4b44694), written by the pdomain session: `scripts/copy-build-scratch-env` and the `install-worktree-hook` recipe copy the ignored `.env.just` into each new worktree.
- 0.1.4 was released from 4b44694 and pushed. Claude, Codex, Grok and agy load it from a `git archive` snapshot. The shared fact `agent-practice-builds-install-014` has the paths.
- `just install-worktree-hook` ran in the main checkout. A new worktree received `.env.just`.
- Docs (cc02753, pushed): new activity pictures `docs/diagrams/strict-checks-setup.puml` and `docs/diagrams/worktree-hook.puml`, an updated container picture, and two new sections in `docs/architecture.md`.
- Cleanup: no branches or worktrees besides `main`. The empty folders `docs/context`, `docs/plans` and `docs/specs` were removed. This handoff retires the 0.1.3 handoff.

## Not yet done

- The old snapshots 226e1d8 and f3b9167 are still on disk. Nothing loads them. The owner has not said whether to delete them.
- The Sprawl tests budget was raised from 60 to 360 and is marked "Owner to review" in `agent-practice-sprawl.toml`.
- Sessions that started before the install still run 0.1.3 until they restart.
- Not tested on this machine: lua-language-server `--check`, which is not installed here. The 3.13.6 minimum comes from its source and changelog. Also untested: `npm ci --offline`, `cargo --offline`, `cargo deny` and `cargo machete`, and zizmor with a GitHub token present. The TypeScript 5.6 and 5.8 minimums came from release notes as remembered, not tests.
- `strict-python-checks` lets Ruff and basedpyright find files themselves instead of using `git ls-files`.
- The other agent-practice repos have not adopted the strict-check skills.

## Failed approaches

- `/tmp` filled up mid-session, so every Bash call failed with ENOSPC. Parallel pdomain test runs in worktrees without `.env.just` caused it. The worktree hook now prevents that.
- `rm -rf $VAR/*` is blocked by a safety check. Use a literal path or `"${VAR:?}"`.
- `agent-practice-docs check --strict` reports a link with an anchor into `plugin/skills/` as dangling, because `skills/**` is excluded from the index. Link without the anchor and name the section in the text.
- `knowledge-remember` has no `--writer` option. Set `VAULT_WRITER=agent:claude` instead.

## Key decisions

- The router owns the justfile header and the composition of `check` and `ci`. Language skills give only suffixed recipe fragments, so several languages fit in one justfile.
- Config-file recipes pass when no matching files exist. Language recipes fail on an empty file list, so a typo in a pattern cannot pass silently.
- One 0.1.4 release carries both the strict checks and the worktree hook, instead of two releases with the same number.
- The QML and Lua sections in `recipes.md` point to their strict skills instead of copying weaker recipes.

## Current state

`main` matches `origin/main` at cc02753, apart from this handoff commit. `just ci` passes with 28 tests and 0 Sprawl failures. The working tree is clean.

## Pointers

- `plugin/skills/setup-strict-checks/SKILL.md`
- `plugin/skills/agent-practice-builds/references/recipes.md`
- `scripts/copy-build-scratch-env`
- `tests/test_skills.py`
- `tests/test_worktree_hook.py`
- `docs/architecture.md`
- `docs/diagrams/README.md`
- `agent-practice-sprawl.toml`
- `~/.local/share/agent-practices/host-providers/agent-practice-builds/4b44694ad45d262496a4c9a48615452ab87e7b2b`

## Resume steps

1. Run `git status -sb` and `just ci`.
2. Ask the owner whether to delete the 226e1d8 and f3b9167 snapshot folders. First confirm no host lists them with `claude plugin list`, `codex plugin list`, `grok plugin list` and `agy plugin list`.
3. Ask the owner to review the tests budget of 360 in `agent-practice-sprawl.toml`.

## Setup & warnings

- `just ci` needs shfmt, shellcheck, agent-practice-docs and agent-practice-sprawl on PATH. `just lint` covers four shell files.
- `BUILD_SCRATCH_ROOT` comes from the ignored `.env.just`. New worktrees get it through the hook.
- A release needs a version bump in the three `plugin/.*/plugin.json` files, a `git archive` snapshot named by the full commit, and a reinstall per host. For Claude and Codex, remove the marketplace and add the new snapshot. For Grok, uninstall by name, then install with `--trust`. For agy, uninstall, then install `<snapshot>/plugin`.
- Re-render diagrams with PlantUML 1.2026.9 from `docs/diagrams/`, then delete the `.cmapx` files.
