---
name: property-ui-testing
description: Use when a web, desktop, or terminal UI needs random valid action sequences to find invariant violations, wiring bounded just test-ui-properties, TUI PTY fuzzing, or shrinking failures to replay tests. Not for parser/CLI fuzzing (use fuzz-testing) or scripted flow checks (use verify-user-flow).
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

Exception: after an explicit live install that passed its isolated-install receipt, take a read-only capture of the live surface: screenshots, logs and state queries only. Send no input, reload, restart, config write or property-UI run to the live session. Property runs never use this exception.

| Surface | Tools | License constraint |
| --- | --- | --- |
| Web UI | `fast-check` model-based commands (`fc.commands` / `fc.asyncModelRun`) driving Playwright. Bombadil can drive the same page over CDP and check LTL properties. | `fast-check` is MIT. Bombadil is MIT. |
| Python UIs and TUIs driven from Python tests | Hypothesis stateful `RuleBasedStateMachine` | Hypothesis uses the Mozilla Public License 2.0 and is test-only |
| TUI, in process | Rust ratatui `TestBackend`; Python Textual `Pilot`; Go Bubble Tea `teatest`; TypeScript Ink `ink-testing-library` plus `fast-check` | Keep each helper in the project's existing test tools |
| TUI, real PTY | Bombadil terminal driver (`portable-pty` + `libghostty-vt`); Rust `portable-pty` + `vt100`; Python `ptyprocess` + `pyte`; Go `tuitest`, or `creack/pty` plus `charmbracelet/x/vt` | Bombadil is MIT |
| Desktop GUI | Qt offscreen with accessibility enabled, or `gui-sandbox` when a compositor is required. Inspect AT-SPI2 on every random transition. | Keep the runner in the project's existing test tools |

Use Hypothesis when the UI is exercised from Python tests. Use a real PTY plus a headless virtual terminal when the check must see the compiled TUI, raw mode, resize, and terminal restore. Use `gui-sandbox` for Qt, GTK, or TUI apps that need a compositor and are not driven from the project's own tests. A Python desktop app still runs inside `gui-sandbox` when the check must stay off the live session.

A missing `fast-check`, Playwright, Hypothesis, Bombadil, PTY helper, virtual terminal, Qt offscreen plugin, AT-SPI2 inspector, or `gui-sandbox` binary fails with an install message. Probe AT-SPI2 with `python3 -c 'import gi; gi.require_version("Atspi", "2.0"); from gi.repository import Atspi'`. The older `pyatspi` import is acceptable when that is the project's inspector. Never skip the run because a tool is absent.

## TUI property testing and fuzzing

Drive a TUI on a real PTY and read the screen through a headless virtual terminal. In-process backends still belong in the same campaign for fast model checks. They do not replace the PTY run when the bug lives in raw mode, resize, or restore.

Pick the driver that matches the project:

- **Bombadil** (MIT; Oskar Wickstrom / Antithesis) explores web UIs over CDP with LTL properties, and explores TUIs with `portable-pty` and `libghostty-vt`.
- **Rust ratatui** uses `TestBackend` for in-process buffers, then `portable-pty` plus `vt100` for the compiled binary.
- **Python Textual** uses `Pilot` with a Hypothesis `RuleBasedStateMachine`. A compiled or non-Textual TUI uses `ptyprocess` plus `pyte`.
- **Go Bubble Tea** uses `teatest` for the model, then `tuitest` for the binary. `tuitest` opens a PTY and keeps the screen in a VT emulator. A project that already uses `creack/pty` can feed PTY bytes into `charmbracelet/x/vt`.
- **TypeScript Ink** uses `ink-testing-library` with `fast-check`. A compiled Ink CLI runs under `node-pty`, and `@xterm/headless` reads the screen.

Fail the TUI run when any of these break:

- Random key, mouse, and ANSI escape bursts leave the process hung, crashed, or drawing outside the grid.
- A SIGWINCH resize storm, including 1x1 and 10x1, leaves the cursor or cells outside the new size. Resize the PTY, then deliver `SIGWINCH` to the child.
- The model and the virtual screen disagree after a transition.
- Exit or crash leaves the terminal unrestored. After the child ends, fail unless the virtual terminal's final state has the alternate screen off, the cursor visible, and mouse reporting off, and the PTY termios flags match the cooked state saved before launch. The restore sequences are `\x1b[?1049l`, `\x1b[?25h`, `\x1b[?1000l`, `\x1b[?1002l`, `\x1b[?1003l`, and `\x1b[?1006l`. An earlier restore sequence in the byte stream is not proof of the final state.

Shrink a failing key, mouse, resize, or escape sequence to a committed replay test. Ordinary `just test` reruns that sequence on the same driver under a timeout, so a hung sequence fails instead of stalling `just test`.

## Desktop GUI invariants

Run Qt checks with `QT_QPA_PLATFORM=offscreen` and `QT_ACCESSIBILITY=1`. Use `gui-sandbox` when the check needs a compositor. Keep every run off the live desktop session.

Exception: after an explicit live install that passed its isolated-install receipt, take a read-only capture of the live surface: screenshots, logs and state queries only. Send no input, reload, restart, config write or property-UI run to the live session. Property runs never use this exception.

Treat AT-SPI2 accessibility as an invariant on every random transition:

- Every interactive control has a name.
- Every interactive control has a valid role.
- Closing a modal restores focus to the control that opened it.

A nameless button, a control with an invalid role, or a modal that drops focus fails the run even when the pixels look right.

## Bounded recipe

Standardize on `just test-ui-properties`. Merge [the recipe fragment](references/recipe.md) into the project's justfile.

The recipe must:

1. Depend on `_wait-cpu`.
2. Write traces, screenshots, and seeds under `$TMPDIR/ui-properties`. When `BUILD_SCRATCH_ROOT` is set, the recipe re-executes through the build-scratch wrapper so `TMPDIR` is the private scratch run directory. An empty `BUILD_SCRATCH_ROOT` fails the recipe. When scratch is unset, an empty `TMPDIR` becomes `/tmp`.
3. Enforce a step cap, a run cap, and a time cap. Fail when a cap is empty or not a positive integer.
4. Probe `timeout` and wrap the runner in `timeout --kill-after=5s` with a duration longer than the runner time cap, so runner startup can finish and a hang still fails the recipe, including a runner that ignores SIGTERM. A missing `timeout` fails with an install message.
5. Stay out of `just check` and `just test`.

Load `setup-strict-checks` first when `_wait-cpu` is missing. Load `agent-practice-builds` when the project already routes heavy work through build scratch.

## Shrink and replay

Every failing action sequence is shrunk to a minimal reproducer. Commit that seed or test so normal `just test` replays it deterministically.

1. Keep the failing seed, the shrunk action list, and the invariant that broke.
2. Write a committed test that replays that seed or sequence with the same driver under a timeout. A hung replay fails instead of stalling `just test`.
3. Confirm `just test` fails on the old tree and passes after the fix.
4. Leave the exploratory recipe out of `just test`. The committed replay is the regression.

Do not close a property failure with a screenshot alone. The replay test is the record.

## Verify the recipe

1. Run `just test-ui-properties` on a clean tree and confirm it writes traces or seeds under `$UI_PROPERTY_OUT`. That path defaults to `$TMPDIR/ui-properties`.
2. Temporarily break one invariant, such as swallowing undo, and confirm the recipe fails.
3. Shrink that failure, commit the replay test, and confirm `just test` fails before the fix and passes after it.
4. Confirm `just check` and `just test` still omit `test-ui-properties`.
5. Make the recipe's missing-tool probe fail and confirm `just test-ui-properties` exits with the install message. Those probes include `timeout` and the stack tools this project uses. Feed one hung runner that ignores SIGTERM and confirm the timeout fails the recipe.
6. For a TUI, send a 1x1 and a 10x1 resize and confirm the recipe fails if the cursor or cells leave the grid. Kill the child and confirm the recipe fails unless the virtual terminal's final state has the alternate screen off, the cursor visible, and mouse reporting off, and the PTY termios flags match the cooked state saved before launch.
7. For a Qt desktop app, confirm the run used offscreen plus accessibility, or `gui-sandbox` when a compositor was required. Confirm a nameless control, an invalid role, or unrestored modal focus fails the recipe.
