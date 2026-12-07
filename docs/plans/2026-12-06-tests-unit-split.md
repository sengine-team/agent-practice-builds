---
kind: plan
status: implemented
last_verified: 2026-12-06
---

# Split in-process remind unit tests for mutation testing

Owner approved redesign of tests: 2026-12-06: "Split in-process remind unit tests into tests/test_remind_unit.py and raise test budget to 465 to kill more mutants (243/262, 92.7%)."

## Goal

Separate fast in-process unit tests for `plugin/hooks/remind.py` from the subprocess host-event tests in `tests/test_hook.py`, raising the `mutmut` kill rate from 76.3% (200/262) to 92.7% (243/262).

## Architecture

- `tests/test_hook.py` remains purely subprocess host-event integration tests.
- `tests/test_remind_unit.py` imports `plugin.hooks.remind` directly for fast in-process `mutmut` execution.

## Tech Stack

- Python 3.12 `unittest`, `unittest.mock.patch`, `mutmut`, `pytest`, `basedpyright`, `ruff`.

## Global Constraints

- Keep `just test` runnable via `python3 -B -m unittest` with zero third-party runtime dependencies.
- Keep `just mutate-py` out of `just check` and `just ci`.

## Complexity budget

| item | budget | planned | over by | reason |
| --- | --- | --- | --- | --- |
| new modules or packages | 1 | 1 | 0 | `tests/test_remind_unit.py` split out for fast in-process `mutmut` coverage |
| new external services or daemons | 0 | 0 | 0 | None |
| new protocols or wire formats | 0 | 0 | 0 | None |
| new abstraction layers or wrappers around a framework | 0 | 0 | 0 | None |
| new lines | 100 | 45 | 0 | Net +45 test lines (`tests` 359 -> 404, budget raised 360 -> 465) for 92.7% mutation kill rate |

## Library search

not needed: uses only Python's standard library (`unittest`, `unittest.mock`) and the already-locked `mutmut` dev dependency.
