---
kind: archive
status: retired
created_at: "2026-12-06T12:48:34Z"
owner: "agent:claude"
branch: "main"
scope: "close-wcc-pf"
worktree: "/mnt/work/projects/agent-practice-builds"
base_commit: "42ec9f4e4e9f0e3ca4359d411e252c06788366cf"
handoff_reason: "stopping"
host: "claude-code"
created: "2026-12-06T12:48:34Z"
last_verified: "2026-12-07"
---

# Overnight maintenance: config and Python gates

> **Retired — superseded by `docs/handoff/docs/handoff/2026-12-07-033100-agent-practice-builds-0110-mutation-review-and-dogfooding.md`.**

## Goal

Owner-authorized overnight maintenance: audit docs, diagrams and build configuration, fix concrete gaps, clean up only safe branches and worktrees, and push to `sengine-team/agent-practice-builds`. A follow-up asked to close the Python lint and type gap, decide hosted CI from repo evidence, and leave snapshots and budgets alone.

## Done

- d750483: `just check` runs `format-check-config` (`just --fmt`, taplo) and `lint-config` (markdownlint-cli2, `taplo lint`). `mise.toml` pins shellcheck, shfmt, taplo and markdownlint-cli2. `.taplo.toml` keeps one-line arrays. `.markdownlint-cli2.yaml` turns off only MD013. Fixed 7 Markdown findings.
- ae4cfd7: `pyproject.toml` with Ruff and basedpyright locked in `uv.lock`. The hook is checked at Python 3.10 and the tests at 3.12. Fixed 3 Ruff findings and 149 strict type errors with no suppressions. The hook gives the same replies as before on 3.10 and 3.15, including malformed events.
- 42ec9f4: `setup-py`, `lint-py` and `typecheck-py` recipes. `check` runs the last two. README, `docs/architecture.md` and the container picture are updated.
- One independent reviewer checked the Python change. Its one low finding is fixed.
- All three commits are pushed. `origin/main` was 42ec9f4 before this handoff commit.
- Cleanup: only `main` exists locally and on origin, with no extra worktrees and no stashes. Nothing was removed.

## Not yet done

- `ruff format` is not in the gate. Formatting would push `plugin/hooks/remind.py` past its 84-line Sprawl budget at any line width. The hook is at exactly 84 non-blank lines.
- The installed 0.1.4 plugin does not include these changes. They ship with the next release.
- Owner decisions left alone as asked: the old snapshots 226e1d8 and f3b9167, and the Sprawl tests budget of 360. Tests use 325 lines.

## Failed approaches

- Ruff's default 88-column formatting raised the hook to 112 non-blank lines, and even 140 columns gave 86.
- `ruff format .` also rewrites Python blocks inside Markdown. Pass `plugin tests` explicitly.

## Key decisions

- No hosted CI. The repo never had `.github`, and its CI mentions describe target projects. The gate also needs companion tools from sibling repos.
- `requires-python = ">=3.12"` describes the dev environment. The shipped hook keeps its documented 3.10 floor through Ruff's per-file target version and a basedpyright execution environment.

## Current state

`main` matches `origin/main` at 42ec9f4 apart from this handoff commit. The working tree was clean. `just ci` passes: 28 tests, Sprawl 0 fail. No scheduled wakes or background tasks are running.

## Pointers

- `justfile`
- `pyproject.toml`
- `mise.toml`
- `plugin/hooks/remind.py`
- `docs/architecture.md`
- `agent-practice-sprawl.toml`

## Resume steps

1. Run `git status -sb` and `just ci`.
2. To add `ruff format`, the owner must first decide on the plugin Sprawl budget.
3. Release the changes as the next version when the owner asks.

## Setup & warnings

- A new clone or worktree needs `mise trust` and `mise install` for the pinned tools.
- `uv` must be on PATH. It installs Ruff and basedpyright from `uv.lock` on first use.
- The tests need `python3` 3.12 or newer.
