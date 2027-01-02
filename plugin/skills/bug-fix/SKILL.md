---
name: bug-fix
description: Use when fixing a bug, regression, crash, or flaky test via a repro-first, root-cause workflow with minimal fix, regression test, and class-level guardrail. Not for performance tuning (use perf-analysis/perf-hillclimb) or broad test-suite triage (use test-audit).
---

# Fix a bug (repro first, root cause only)

Never patch a symptom before reproducing the failure.

## Playbook

1. **Reproduce first (before any edit):**
   - Check `docs/features/` (if present, noting its Coverage line) and `.agents/skills/verify-app/SKILL.md` (if present) to find the documented entry point, drive steps, and gotchas for human or LLM surfaces. If `docs/features/` is absent, note it once and proceed — do not start a repo-wide `migrate-features` pass mid-fix.
   - Run a concrete command, test, MCP/API call, or `gui-sandbox` / CLI step that triggers the exact failure.
   - Record the failing command and observed error/exit status.
   - If the bug cannot be reproduced locally, stop and tell the user what was tried and what input or log is missing.
2. **Trace to the root cause:**
   - If available, use `agent-ops codegraph explore "SYMBOL"` to find callers. Check each suspect path against the reproduction and source. Fall back to `rg` if unavailable or stale.
   - Follow the failing path to the actual invariant violation or bad state transition.
   - Reject band-aid workarounds (extra `try/except`, silent fallbacks, sleeps, or suppressing warnings) that hide the cause.
3. **Lock the failure with a regression test:**
   - Add the smallest failing test (unit, integration, or smoke) that reproduces the root cause and fails for the right reason before the fix.
4. **Apply the minimal fix:**
   - Change only what is needed to restore the invariant cleanly.
   - If the change crosses module boundaries, check `design-module-boundaries` and `agent-practice-sprawl` limits.
5. **Catch the class:** name the harness/check change that catches this entire class of bug, or file a garden candidate.
   - The change is a lint, type, test, smoke, or CI check that fails for the class. Land it in this fix when the repository gate can run it.
   - When that check cannot land in this fix, file a garden candidate that names the class and the check. When `agent-ops` is on `PATH`, file it with `agent-ops brief add --severity info` and a title that starts with `garden candidate:`. When `agent-ops` is absent, put that same candidate in the fix report.
   - The regression test in step 3 stays. This step names the check for the class.
   - For performance, caching, scanning or resource leaks, retain the original repro and add deterministic work-count or retained-memory regressions for the class. Check correct output, unchanged and changed work, and applicable resource bounds using `agent-practice-builds`. Put the regression in the repository gate after its working proof; document an inapplicable metric and its substitute.
6. **Prove it works:**
   - Re-run the **exact original repro command** and confirm it now passes.
   - Run the new regression test and the repository gate (`just check`, plus `just smoke` if defined).
   - For behavioral logic changes, run diff-scoped `mutation-testing` when available.
   - If the repo has `docs/features/` and the fix changed external behavior or revealed an operator trap, update the affected `docs/features/<slug>.md` (including `last_verified` after live proof) in the same PR.
   - Report: root cause in one sentence, fix summary, the harness/check change or garden candidate, repro before/after, and gate status.
