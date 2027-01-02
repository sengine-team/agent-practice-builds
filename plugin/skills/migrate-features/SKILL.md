---
name: migrate-features
description: Use when backfilling docs/features/ from existing shipped behavior across human- and LLM-driven surfaces and separating external feature docs from slim docs/architecture/. Not for creating a new verify-app skill from scratch (use create-verification-skill) or periodic verify-app upkeep (use maintain-verification-skill).
---

# Migrate existing behavior into `docs/features/`

Extract an accurate, verified `docs/features/` map from a repository that already ships behavior. Run `create-verification-skill` first when `.agents/skills/verify-app/SKILL.md` does not exist yet.

## 1. Inventory all external surfaces

If available, use `agent-ops codegraph explore "SYMBOL"` to trace entry points to implementations. Verify behavior in source and tests. Fall back to `rg` for missing or stale indexes.

Scan the repository for every real capability operated by an external caller — **human** or **LLM**:

- **Human-driven surfaces:** UI routes, screens, menus, shortcuts, TUI views, desktop triggers, and interactive CLI commands.
- **LLM-driven and programmatic surfaces:** MCP tool definitions, structured `--json` CLI subcommands, HTTP/IPC endpoints, library entrypoints, and agent-operated workflows that act like a user without UI.
- **Existing references:** Smoke/E2E tests, `README.md`, and user-facing walkthroughs currently mixed into `docs/architecture.md` or `docs/architecture/**`.

Cluster findings by **operator capability**, never by internal code module or class structure.

## 2. Draft `docs/features/` as `status: draft` first

1. Create or update `docs/features/README.md` with a **Coverage** line (`partial — migration in progress` until backfill finishes) and a table listing each feature file, one-line summary, `actors` (`human`, `llm`), and `surfaces` (`ui`, `tui`, `cli`, `mcp`, `api`, `ipc`, `library`, `skill`, `hook`).
2. Create undated 30–60 line `docs/features/<slug>.md` files (`agent-practice-docs new feature <slug> --status draft` so mid-migration drafts stay advisory in `agent-practice-docs check --strict`).
3. Give every feature doc the four required H2s (`Sub-features`, `How to get to it`, `Driving it`, `Gotchas`), slug-independent `feat.<id>` sub-feature IDs, and zero internal code narration.
4. Update the **Feature-to-Source Map** in `.agents/skills/verify-app/SKILL.md` for each migrated feature.

## 3. Drive and prove each feature safely

Exercise each migrated feature live using `.agents/skills/verify-app/SKILL.md` or `just smoke` on isolated scratch data:

- **Safe live proof:** Record `Pass` and promote the feature doc to `status: active` with today's `last_verified` date only after observing the real behavior.
- **Safety boundary (never drive live):** Do **not** drive features that deploy, publish, send external messages, delete real user data, hit paid external APIs, or require root (`pkexec`/`sudo`). Mark those sub-features `Unrun (destructive/external side-effect)` explicitly instead of guessing or skipping silently.
- **Blocked or broken behavior:** Never fabricate commands, routes, or outputs. Record `Unrun (<reason>)` or `Fail (<observed>)` and keep the doc `status: draft` (or note the gap in `docs/features/README.md`).

## 4. Separate slim `docs/architecture/` and validate

1. Leave root `README.md` untouched (at most add a link to `docs/features/README.md`).
2. Identify duplicated user walkthroughs, UI click guides, or function-by-function code narration in `docs/architecture.md` or `docs/architecture/**`. Propose trimming them (or route semantic deletions through `doc-retirer` in an isolated worktree) so architecture docs keep only system overview, boundaries, data flow, and invariants, linking to `docs/features/` for external behavior.
3. Update the **Coverage** note in `docs/features/README.md` to reflect completed vs. unmapped surfaces.
4. Run `agent-practice-docs reindex && agent-practice-docs check --strict` and `just check`.
