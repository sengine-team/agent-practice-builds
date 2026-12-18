---
kind: plan
status: draft
last_verified: 2026-12-18
---

# Reclaim a finished session's build scratch by owner ID

Record which agent session, pane, or dispatch created each build scratch run, then let `clean-scratch --owner <id>` delete exactly that owner's idle runs when `agent-ops clean` finishes the pane. Today a finished worker's scratch waits for the age limit: 24 hours under `[fast_tmp]` and 7 days under `[disk_scratch]`. This plan describes future work. It changes no code.

## Agent Index

- **Kind:** plan
- **Status:** draft
- **Read when:** changing `with-build-scratch`, `clean-build-scratch`, `scripts/clean_scratch.py`, or how `agent-ops clean` reclaims a finished pane's scratch.
- **Search terms:** build scratch owner, clean-scratch --owner, .build-scratch-owner, pane cleanup, keep-done, open-handle check, /proc maps.

## Sources and scope

The handoff h-20261218-1031-052e and brief b-20261218-1409-2f95 request this design. The open-handle check copies the four safety checks the owner approved in b-20261214-0919-81d3 for dead-PID `/tmp/agent-ops` pane directories: no open handle, cwd or memory map; no live PID naming the path or `TMPDIR`; no bound socket; and a newest `ctime` at least 60 minutes old. This plan keeps the first three checks for owner-scoped cleanup and replaces the age check, as explained below.

Two pieces of current code matter:

- `scripts/init_sidecar.py` renders the `with-build-scratch` script. That script creates `$BUILD_SCRATCH_ROOT/<project>.XXXXXXXX`, holds an exclusive `flock` on it for the whole build, and writes the project name to `.build-scratch-project` inside it. The rendered `clean-build-scratch` script deletes a project's unlocked runs by comparing that marker.
- `scripts/clean_scratch.py` cleans the `[fast_tmp]` and `[disk_scratch]` roots by age and watermark. It skips a child that is not owned by the user, whose `flock` is busy, that holds a live PID file or a live Unix socket, or that appears in a `/proc/*/cwd` or `/proc/*/fd` snapshot. It does not read `/proc/*/maps`.

## Write the owner ID into a separate marker

`with-build-scratch` writes a second file, `.build-scratch-owner`, beside `.build-scratch-project`. Keeping it separate leaves the project marker byte-for-byte unchanged, so `clean-build-scratch` and existing runs keep working.

1. The owner ID is the first set value of `AGENT_OPS_DISPATCH_ID`, `HERDR_PANE_ID`, then `CLAUDE_SESSION_ID`. A build with none of them writes no owner marker and stays under age cleanup only.
2. The file holds one line, `<kind>:<id>`, such as `dispatch:d-20261218-1421-f084` or `pane:<pane_id>`. The kind prefix keeps a pane ID from matching a dispatch ID by accident.
3. The ID must match `[A-Za-z0-9._:-]{1,128}`. Anything else is not written, and the script prints one warning. The build still runs.
4. The script writes the marker inside the locked `sh -ec` block, after the project marker and before `exec "$@"`, so the marker exists only while the lock is held by its creator.

The template stays in `init_sidecar.py`. Already generated sidecars gain the marker when they are regenerated with `init-sidecar --force`.

## Add `clean-scratch --owner <id>`

`--owner <kind>:<id>` limits a run to children whose `.build-scratch-owner` equals the argument exactly. It still defaults to dry run and still needs `--apply` to delete.

1. **Which children.** It reads the same roots as today: `[fast_tmp]`, `[disk_scratch]`, then `TMPDIR` and `BUILD_SCRATCH_ROOT` when unset. A child qualifies only if it is a real directory, not a symlink, owned by the user, and contains a regular file `.build-scratch-owner` whose content equals the argument. Anything else is ignored silently, so the owner pass never touches unmarked children.
2. **Existing checks.** Each candidate goes through the current `eligible_child` path: exclusive `flock` on the directory, live PID files, and live Unix sockets. A busy lock means the build is still running, and the child is skipped as `active-lock`.
3. **New open-handle check.** The `/proc` snapshot adds `/proc/*/maps`. For every user-owned process it reads the cwd link, each fd link, and each mapped file path. Any path under a candidate makes the candidate `skipped-in-use`. The snapshot also reads `/proc/*/environ` for user-owned processes and skips a candidate named by a live process's `TMPDIR`. This matches the `/tmp/agent-ops` carve-out. Age cleanup gains the same maps and `TMPDIR` checks, since it shares the snapshot.
4. **No age wait.** Owner cleanup ignores `max_age_hours` and `max_age_days`. The marker plus a free lock plus no open handle is the proof the owner is done. This replaces the carve-out's 60-minute `ctime` check: that check guarded unmarked directories, and a marked run whose lock is free is no longer in use.
5. **Race.** The `flock` is taken before the open-handle check and held until deletion, as today. A new build cannot start in a run directory, because `mktemp -d` always creates a fresh one.
6. **Exit codes.** `0` when the pass finished, even if children were skipped. `1` on a config or read error. `2` on a malformed owner argument.
7. **Report.** `--json` keeps its keys. Children with another owner or no marker are not listed as skipped, so the report names only this owner's runs.

## Connect `agent-ops clean` to it

`agent-ops` owns pane lifecycle. This repository owns scratch deletion. The contract between them is the command line only.

1. When `agent-ops clean` closes a finished pane or dispatch, it runs `clean-scratch --apply --json --owner dispatch:<id>` and then `--owner pane:<pane_id>`, with a 60-second timeout each.
2. It records the JSON `removed` and `skipped` lists in the run ledger. A skip or a nonzero exit never blocks closing the pane. The age pass reclaims anything left over later.
3. Once owner cleanup ships and has run for a week without a wrongful delete, the timer in `~/.config/systemd/user/agent-ops-cleanup.service` drops `--keep-done`, so finished panes close on the frequent timer and their scratch goes with them.
4. If `clean-scratch` is not on `PATH`, `agent-ops` logs one line and continues.

The `agent-ops` change lives in the agent-ops repository and needs its own dispatch. The timer change is a live-config change; it goes through main's config repo after that dispatch lands.

## Responsibilities and boundaries

| Part | Owner | Does | Does not |
| --- | --- | --- | --- |
| `with-build-scratch` template in `scripts/init_sidecar.py` | sidecar-build module | Writes `.build-scratch-owner` under the lock | Delete anything |
| `scripts/clean_scratch.py` | clean-scratch module | Matches owner markers, runs every safety check, deletes | Know about panes, sessions, or ledgers |
| `agent-ops clean` | agent-ops repository | Decides when an owner is finished, calls `clean-scratch`, records results | Delete scratch itself |

## Verification

All tests run under `just ci` with unittest discovery.

1. `tests/test_sidecar_build.py`: a rendered wrapper writes the owner marker for each env variable in priority order, writes none when all are unset, and refuses an invalid ID while still running the build.
2. `tests/test_clean_scratch.py`, using `tests/clean_scratch_fixture.py`:
   - deletes a matching, unlocked, idle run that is minutes old;
   - keeps a run with a different owner, no marker, a symlinked marker, or a marker naming the right ID without the kind prefix;
   - keeps a run while a child process holds its `flock`, holds an open fd inside it, has its cwd there, maps a file from it, or has `TMPDIR` set to it;
   - keeps a run with a live Unix socket or live PID file;
   - leaves every unmarked child alone even when it is past the age limit;
   - defaults to dry run and returns `2` for a malformed owner.
3. A mutation check deletes each new skip condition in turn and confirms a test fails.
4. Before the timer drops `--keep-done`, one live `agent-ops clean --dry-run` on omarchy-main must list only the finished panes' runs.

## Sprawl scope

The change stays inside two existing modules and adds no dependency.

- `sidecar-build` grows by about 15 lines of template and 40 lines of tests, within its 1285-line budget once measured; raise the budget to measured plus 15% if it is not.
- `clean-scratch` grows by about 90 lines of code and 150 lines of tests. The 1130-line budget will likely need a raise to measured plus 15%, a routine `plan-budget` change under the division's remit.
- `capabilities` stay empty for `clean-scratch`: reading `/proc` is file access, not `subprocess`.
- No new module, no new consumer, and no new capability. If the agent-ops side needs a shared library instead of the command line, stop and redispatch with `--design`.

## Complexity budget

| Item | Budget | Planned | Over by | Reason |
| --- | --- | --- | --- | --- |
| New modules or packages | 0 | 0 | 0 | Changes stay in `sidecar-build` and `clean-scratch`. |
| New external services or daemons | 0 | 0 | 0 | `agent-ops clean` already runs on its timer. |
| New protocols or wire formats | 0 | 0 | 0 | The owner marker is one text line; the contract is the existing CLI and JSON report. |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | The owner filter reuses `eligible_child` and the `/proc` snapshot. |
| New lines | 0 | 0 | 0 | This docs-only dispatch adds no product code. The estimated 105 code and 190 test lines belong to the implementation task. |

Implementation owners must confirm the module budgets in Sprawl scope before they implement. This table grants no implementation budget beyond this documentation task.

## Library search

Not needed: the change reads `/proc` and files with the Python standard library and adds one line to a generated shell script. No dependency is proposed.

## Budget raise approval

2026-12-18, practice:ovr approved limit-weakening 50f5115083f0 and the clean-scratch redesign-due (second budget_lines raise within 30 days) under delegations b-20261214-0919-81d3 and b-20261214-2337-c7e8, per brief b-20261218-1510-9566. No owner quote is claimed. Evidence: an independent adversarial-review-reviewer, not the author or the earlier python-reviewer, counted non-blank lines of paths plus tests. sidecar-build measures 1356 (1559 is plus 15%). clean-scratch measures 1352 at 369ba1a and 1380 after the unreadable-process logging, under its 1555 budget. The expert found only small trims, no dead code, and recommended against splitting clean-scratch: the budget sums source and tests, so a split keeps the total and adds a module entry, imports and installer staging.

Overseer approved redesign of clean-scratch: agent-practice: 2026-12-18: "redesign:clean-scratch"
