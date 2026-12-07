---
kind: handoff
status: "active"
created: "2026-12-07T03:31:00Z"
created_at: "2026-12-07T03:31:00Z"
owner: "agent:antigravity"
branch: main
scope: agent-practice-builds-0110
worktree: /mnt/work/projects/agent-practice-builds
base_commit: e1377e258ca9cb8e4ab971bfa7a62188858b4af2
supersedes: "2026-12-06-124836-close-wcc-pd-session-shutdown.md"
handoff_reason: checkpoint
host: antigravity
---

# Agent Practice Builds 0.1.10: mutation-testing, local-code-review, and full dogfooding

## Goal

Ship `mutation-testing` and `local-code-review` across all four hosts, enforce Sprawl, dogfood every applicable practice on this repository, close review/mutation/diagram gaps, and clean up superseded host snapshots.

## Done

- Shipped `mutation-testing` (diff-scoped by default with `--full` override across `mutate-py`, `mutate-ts`, `mutate-rs`) and `local-code-review` (tiered `fast` -> `standard` -> `deep`, base-branch rule pinning, cross-provider read-only dispatch for `agy`, `claude`, `codex`, and `grok`, linked-worktree state path, and bounded incremental re-review).
- Tightened `.agent-practice-sprawl/baseline.json` (removed stale `reimplementation` entry), switched Sprawl to `mode = "enforce"`, and reviewed all module budgets (`plugin: 100`, `tests: 360`, `unassigned: 0`).
- Dogfooded `yamllint --strict`, `mutmut` (`just mutate-py` / `just mutate-py --full`: 200/262 killed, 76.3%), and two-layer cross-provider `local-code-review` (Claude Sonnet + Codex `gpt-6.2-astra`, then Claude Fable + Gemini 4 Neon).
- Smoke-tested read-only headless commands live on all four hosts (`claude`, `codex`, `grok`, `agy`).
- Updated and re-rendered `docs/diagrams/container.puml` (`container.svg`, `container.png`) for 11 skills and `mutate-py`.
- Retired the four pre-0.1.5 handoffs into `docs/_archive/handoff/`.

## Not yet done

- Deferred from 0.1.4: test `lua-language-server --check` (not installed locally), `cargo deny`/`cargo machete`, and `npm ci --offline`.
- Roll out `mutation-testing` and `local-code-review` to other agent-practice repos in their own sessions as needed.

## Current state

- `main` is synced with `origin/main` at `0.1.10`, `just ci` passes in `enforce` mode, and all four hosts (`claude`, `codex`, `grok`, `agy`) load `0.1.10` (`11 skills, 1 hook`).
- Superseded host-provider snapshots were removed.

## Resume steps

1. Run `git status -sb` and `just ci`.
2. Run `just mutate-py --full` if changing `plugin/hooks/remind.py`.
