---
name: route-task
description: Use when starting any ad-hoc coding, debugging, refactoring, performance, or codebase question without a named skill. Classifies the request into a playbook, creates a checklist, chains existing specialist skills, and enforces runtime proof before declaring done.
---

# Route a single-session task

Act as the verification-first front door for everyday interactive work. Classify the user's request, pick one playbook below, copy its steps into a visible checklist (`update_steps`), chain the matching specialist skills, and never claim completion without concrete runtime proof.

## 1. Classify the request

Pick the first playbook that fits:

| Request shape | Playbook | Chain of skills |
| --- | --- | --- |
| Bug, regression, crash, flaky test | **`bug-fix`** | `bug-fix` → `just check` / `just smoke` → `local-code-review` (if PR-bound) |
| Read-only "how does X work?" or "why was Y built this way?" | **`investigate`** | `investigate` (read-only; zero edits) |
| Slow query, high latency, memory, build/CI speed | **`perf`** | `perf-hillclimb` → `just check` |
| New feature or behavioral change (single session) | **`feature`** | `design-module-boundaries` (if crossing boundaries) → `work-within-a-module` → `mutation-testing` → `just check` / `just smoke` → `verify-user-flow` (if UI/CLI flow) → `local-code-review` |
| Structural cleanup without behavior change | **`refactor`** | `refactor-into-modules` (or `work-within-a-module`) → `agent-practice-sprawl` → `just check` → `local-code-review` |
| Multi-unit, multi-hour, or unattended project work | **`project-run`** | Hand off directly to `start-project-run` (or `oversee-runs` for cross-project work) |

## 2. Guardrail priority (never jump straight to prose)

When fixing recurring mistakes or adding safeguards, climb the layers from bottom to top:

1. **Layer 1 — Architecture & conventions:** Fix the module boundary, API shape, or type so the wrong thing is hard to express.
2. **Layer 2 — Static analysis & CI:** Enforce with Ruff, Clippy, basedpyright, ESLint, Sprawl, or unit/mutation tests.
3. **Layer 3 — Runtime verification:** Exercise the real binary, endpoint, UI, or `just smoke` / `gui-sandbox`.
4. **Layer 4 — Prose:** Update skills or `AGENTS.md` only for rules tooling cannot check.

## 3. "Prove It Works" completion gate (mandatory for every edit)

Before telling the user a task is done, show concrete evidence from this session:

- **Repro or behavior proof:** The exact command and observed output proving the changed behavior actually works on the real artifact (not just mocked unit tests).
- **Repository gate:** Exit status and summary of the repository gate (`just check`, plus `just smoke` if present).
- **Scope & comment check:** `git status -s` / `git diff --stat` confirming no stray files, debug prints, unrelated edits, or narrating/restating comments (apply `kill-comments`: delete comments that restate what the code does; keep only non-obvious *why* constraints that types, names, or assertions cannot express).

If any required check could not run, say so explicitly and mark verification incomplete.
