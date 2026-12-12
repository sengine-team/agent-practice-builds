---
name: property-ui-testing
description: Use when a web, desktop, or terminal UI needs random valid action sequences to find invariant violations, when wiring a bounded just test-ui-properties recipe, or when a failing UI sequence must shrink to a committed replay test.
---

# Property UI testing

Explore random valid UI actions and fail when an invariant breaks. Keep this skill separate from `verify-user-flow`.

## Boundary with verify-user-flow

- `verify-user-flow` checks explicit named user journeys and cross-surface parity.
- `property-ui-testing` autonomously explores random valid action sequences to find invariant violations.

Use both when a project has a UI. Named journeys prove the paths people are meant to take. Property runs look for states those paths never name.

## Core invariants

Fail the run when any of these break:

- Zero uncaught exceptions or console errors. On desktop and TUI surfaces, treat a crash, an uncaught exception, or unexpected error output as the same break.
- Undo/redo round-trip consistency.
- Modal and focus-trap integrity.
- State-machine transition validity, with no dead-end or impossible UI states.
- Idempotent repeated actions.
- Layout and overflow bounds.

Add a project invariant only when it is observable from the same UI state the runner already inspects.

## Tool stack

Pick the stack that matches the surface. Do not mix a live desktop session into the run.

| Surface | Tools | License constraint |
| --- | --- | --- |
| Web UI | `fast-check` model-based commands (`fc.commands` / `fc.asyncModelRun`) driving Playwright | `fast-check` is MIT |
| Python UIs and TUIs driven from Python tests | Hypothesis stateful `RuleBasedStateMachine` | Hypothesis uses the Mozilla Public License 2.0 and is test-only |
| Other desktop UI (Qt, GTK, TUI) | Model-based action runner inside `gui-sandbox`, never on the live desktop session. Inspect the accessibility tree, Qt offscreen output, or terminal state | Keep the runner in the project's existing test tools |

Use Hypothesis when the UI is exercised from Python tests. Use `gui-sandbox` for Qt, GTK, or TUI apps that are not driven that way. A Python desktop app still runs inside `gui-sandbox` when the check must stay off the live session.

A missing `fast-check`, Playwright, Hypothesis, or `gui-sandbox` binary fails with an install message. Never skip the run because a tool is absent.

## Bounded recipe

Standardize on `just test-ui-properties`. Merge [the recipe fragment](references/recipe.md) into the project's justfile.

The recipe must:

1. Depend on `_wait-cpu`.
2. Write traces, screenshots, and seeds under `$TMPDIR/ui-properties`. When `BUILD_SCRATCH_ROOT` is set, the recipe re-executes through the build-scratch wrapper so `TMPDIR` is the private scratch run directory. When scratch is unset, an empty `TMPDIR` becomes `/tmp`.
3. Enforce a step cap, a run cap, and a time cap. Fail when a cap is empty or not a positive integer.
4. Stay out of `just check` and `just test`.

Load `setup-strict-checks` first when `_wait-cpu` is missing. Load `agent-practice-builds` when the project already routes heavy work through build scratch.

## Shrink and replay

Every failing action sequence is shrunk to a minimal reproducer. Commit that seed or test so normal `just test` replays it deterministically.

1. Keep the failing seed, the shrunk action list, and the invariant that broke.
2. Write a committed test that replays that seed or sequence with the same driver.
3. Confirm `just test` fails on the old tree and passes after the fix.
4. Leave the exploratory recipe out of `just test`. The committed replay is the regression.

Do not close a property failure with a screenshot alone. The replay test is the record.

## Verify the recipe

1. Run `just test-ui-properties` on a clean tree and confirm it writes traces or seeds under `$TMPDIR/ui-properties`.
2. Temporarily break one invariant, such as swallowing undo, and confirm the recipe fails.
3. Shrink that failure, commit the replay test, and confirm `just test` fails before the fix and passes after it.
4. Confirm `just check` and `just test` still omit `test-ui-properties`.
