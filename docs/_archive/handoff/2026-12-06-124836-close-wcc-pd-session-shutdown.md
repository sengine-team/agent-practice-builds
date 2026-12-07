---
kind: archive
status: retired
created_at: "2026-12-06T12:48:36Z"
owner: "agent:claude"
branch: "main"
scope: "close-wcc-pd"
worktree: "/mnt/work/projects/agent-practice-builds"
base_commit: "42ec9f4"
handoff_reason: "stopping"
host: "claude-code"
created: "2026-12-06T12:48:36Z"
last_verified: "2026-12-07"
---

# Session shutdown: strict-check skills, 0.1.4 release, docs

> **Retired — superseded by `docs/handoff/docs/handoff/2026-12-07-033100-agent-practice-builds-0110-mutation-review-and-dogfooding.md`.**

## Goal

Review and extend the strict-check skills, ship them as 0.1.4 with the worktree hook, and clean up docs, worktrees and branches. The owner asked for shutdown before the last three follow-ups started.

## Done

- Reviewed and extended the nine skills under `plugin/skills/`: the `setup-strict-checks` router and the seven `strict-*-checks` language skills.
- Merged feat/worktree-env-hook and released 0.1.4. All four hosts (Claude, Codex, Grok, agy) load it from snapshot `4b44694ad45d262496a4c9a48615452ab87e7b2b`. The worktree hook is installed in this clone.
- Added architecture sections and two diagrams (`strict-checks-setup`, `worktree-hook`). Retired the 0.1.3 handoff. Removed the merged worktree and branch.
- This session's last commit is 04a1fd1. Three later commits, d750483, ae4cfd7 and 42ec9f4, came from another session. They gate this repo with the strict config checks, Ruff and basedpyright. This session did not write or review them.
- main equals origin/main at 42ec9f4. The tree was clean before this handoff.

## Not yet done

These were proposed to the owner and were not approved before shutdown:

1. Check that 0.1.4 loads in a fresh headless session on each host.
2. Delete the old f3b9167 snapshot. Delete 226e1d8 after step 1 passes. First confirm that no host lists either one.
3. Accept the tests budget of 360 in `agent-practice-sprawl.toml` and remove its "Owner to review" note.

Deferred: test LuaLS `--check` for real, installed under `/mnt/scratch` rather than `/tmp`. Roll the strict skills out to the other agent-practice repos, with each repo's own session doing the work.

## Failed approaches

- Running LuaLS from `/tmp` helped fill the tmpfs quota during parallel test runs. Use `/mnt/scratch` instead.
- An anchor link from `docs/` into `plugin/skills/` was reported as dangling by the docs check. Link to the file and name the section in text.

## Key decisions

- Only the router and the main skill mention `just ci`. Language skills say "the full gate". `tests/test_skills.py` checks this.
- qmllint needs `--max-warnings 0`, and LuaLS needs 3.13.6 or later, so that findings fail the gate.

## Current state

- `just ci` passed with 28 tests at 04a1fd1. This handoff did not re-run it on 42ec9f4.
- No scheduled wakeups or loops were created by this session.

## Pointers

- `plugin/skills/setup-strict-checks/SKILL.md`
- `docs/architecture.md`
- `docs/diagrams/README.md`
- `docs/handoff/2026-12-06-024722-agent-practice-builds-014-strict-checks-and-worktree-hook.md`
- `agent-practice-sprawl.toml`
- `~/.local/share/agent-practices/host-providers/agent-practice-builds/`

## Resume steps

1. Run `git pull` and `just ci` on main.
2. Ask the owner whether to do items 1 to 3 under "Not yet done".

## Setup & warnings

- Snapshot deletion needs explicit owner approval.
- Keep build temp files off `/tmp`. Set `BUILD_SCRATCH_ROOT` in the ignored `.env.just`.
