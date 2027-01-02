---
name: route-task
description: Use when starting any ad-hoc coding, debugging, refactoring, performance, or codebase question without a named skill. Classifies the request into a playbook, creates a checklist, chains specialist skills, and enforces runtime proof. Not when a specific specialist skill or unattended project run was already invoked.
---

# Route a single-session task

Act as the verification-first front door for everyday interactive work. Classify the user's request, pick one playbook below, copy its steps into a visible checklist (using your harness's checklist/step tracker if available), chain the matching specialist skills, and never claim completion without concrete runtime proof.

## 1. Classify the request

Pick the first playbook that fits:

| Request shape | Playbook | Chain of skills |
| --- | --- | --- |
| Bug, regression, crash, or diagnosis of a specific flaky test | **`bug-fix`** | Read `docs/features/` (if present) → `bug-fix` → `just check` / `just smoke` → `local-code-review` (if PR-bound) |
| Read-only "how does X work?" or "why was Y built this way?" | **`investigate`** | `investigate` (read-only; zero edits) |
| Slow query, high latency, memory, build/CI speed | **`perf`** | `perf-analysis` → `perf-hillclimb` → `performance-budgets` (`agent-practice-perf`) → `just check` |
| New feature or behavioral change (single session) | **`feature`** | Read `docs/features/` (if present) → `design-module-boundaries` (if crossing boundaries) → `work-within-a-module` → `mutation-testing` → `property-ui-testing` (when the project has a UI; keep `test-ui-properties` outside `just check` and `just test`) → `just check` / `just smoke` → `verify-user-flow` (human UI/CLI or LLM MCP/API flow) → update `docs/features/` → `local-code-review` → for live-surface changes, `just verify-install` → approved explicit live install → read-only live capture |
| Audit test suite usefulness, speed, or ROI ("do my tests suck?") | **`test-audit`** | `test-audit` (read-only timing + static audit + Pareto probe → Q1–Q4 triage) → hand off to `test-cleanup` / `mutation-testing` / `perf-analysis` |
| Split or prune a test suite, or triage flakes during suite cleanup | **`test-cleanup`** | `test-cleanup` (includes targeted mutation checks) → repository gate |
| Remove redundant comments only, including in tests | **`kill-comments`** | `kill-comments` → `just check` |
| Structural cleanup without behavior change | **`refactor`** | `refactor-into-modules` (or `work-within-a-module`) → `agent-practice-sprawl` → `just check` → `local-code-review` |
| Missing runtime verify skill or unmapped existing features | **`verify-setup`** | `create-verification-skill` (creates `.agents/skills/verify-app/SKILL.md` + seeds `docs/features/`) → `migrate-features` (backfill existing human & LLM behavior) |
| Multi-unit, multi-hour, or unattended project work | **`project-run`** | Hand off directly to `start-project-run` (or `oversee` for cross-project work) |

For the feature chain, use the changed paths, the feature docs' `source_paths` and the built-in surfaces reported by `verification-receipt surfaces --repo .` to identify live-surface changes. Cover the affected paths in the feature docs before running `just verify-install`. Follow the live install step in the repo's `verify-app` skill and cite the receipts. [Install verification recipes](../agent-practice-builds/references/recipes.md#verify-an-installed-copy-just-verify-install)

For new tools and performance fixes involving input, scans, streaming, caching or retention, also follow `performance-budgets` (and `perf-analysis`/`perf-hillclimb` in `agent-practice-perf`). A performance regression uses `bug-fix` to retain the original repro and add a class regression.

## 2. Guardrail priority (never jump straight to prose)

When fixing recurring mistakes or adding safeguards, climb the layers from bottom to top:

1. **Layer 1 — Architecture & conventions:** Fix the module boundary, API shape, or type so the wrong thing is hard to express.
2. **Layer 2 — Static analysis & CI:** Enforce with Ruff, Clippy, basedpyright, ESLint, Sprawl, or unit/mutation tests.
3. **Layer 3 — Runtime verification:** Exercise the real binary, endpoint, MCP tool, UI, `.agents/skills/verify-app/SKILL.md`, or `just smoke` / `gui-sandbox`. Read `docs/features/README.md` first when present (checking its Coverage note so a seeded map is never mistaken for exhaustive coverage); skip silently if the repo has no `docs/features/` yet.
4. **Layer 4 — Prose:** Update skills or `AGENTS.md` only for rules tooling cannot check.

## 3. "Prove It Works" completion gate (mandatory for every edit)

Before telling the user a task is done, show concrete evidence from this session:

- **Repro or behavior proof:** The exact command and observed output proving the changed behavior actually works on the real artifact (not just mocked unit tests).
- **Feature map sync:** If external human- or LLM-driven behavior changed in a repo with `docs/features/`, update the affected `docs/features/<slug>.md` (and `last_verified` after live proof) in the same PR.
- **Repository gate:** Exit status and summary of the repository gate (`just check`, plus `just smoke` if present).
- **Scope & comment check:** `git status -s`, `git diff --stat`, and `audit-comments --diff --include-untracked` confirming no stray files, debug prints, unrelated edits, or flagged narrating/changelog/restating/commented-out-code comments (apply `kill-comments` to any flagged `file:line` target: delete comments that restate what the code does; keep a public API's requires and effects, and non-obvious *why* constraints that types, names, or checks cannot express).

If any required check could not run, say so explicitly and mark verification incomplete.
