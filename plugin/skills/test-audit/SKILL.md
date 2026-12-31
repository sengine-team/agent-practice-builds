---
name: test-audit
description: Use when auditing a test suite for usefulness, speed, flakiness, mock abuse, or return on investment before deciding what to delete, strengthen, split, or optimize.
---

# Audit a test suite for usefulness and speed

Run a read-only-first diagnostic pass over a repository's test suite and produce a ranked **2×2 Q1–Q4 Test ROI Triage Table** before editing a single test file. Do not edit tests during the audit itself; hand each quadrant to the right follow-up skill once the evidence is on the table.

## Phase 1: Scope & Vital Signs (read-only)

1. Identify the target repository, test directories, helper modules (`conftest.py`, `*_fixture.py`), and declared test command (`just test` or native runner).
2. Confirm the suite's current health without modifying tracked files. If the suite is already red or flaky on a specific failure, record it and route that defect to [bug-fix](../bug-fix/SKILL.md) rather than conflating broken tests with low-ROI tests.
3. Keep all temporary timing/audit artifacts in scratch (`$TMPDIR` or `BUILD_SCRATCH_ROOT`), never inside the repository working tree.

## Phase 2: Timing Profile

Capture per-test and per-file wall time with `scripts/test_roi.py timing` (or parse an existing CI report with `--from-report`):

```sh
python3 -B scripts/test_roi.py timing --runner pytest --repo . --out "$TMPDIR/timing.json"
# Supported runners: pytest, unittest, vitest, jest, cargo, bats, bash
# Or parse an existing JUnit XML / pytest-json / Vitest / Cargo / Bats report:
python3 -B scripts/test_roi.py timing --from-report "$TMPDIR/junit.xml" --out "$TMPDIR/timing.json"
```

Note the suite total duration, p50/p95 file time, and Pareto concentration (how much wall time sits in the slowest 20% of files).

## Phase 3: Static Quality & Speed-Hazard Audit

Run `scripts/audit_tests.py` in `--profile audit` mode with `--metrics` and `--include-helpers` (keeping `--exit-zero` so the full report is always emitted):

```sh
python3 -B scripts/audit_tests.py --profile audit --metrics --include-helpers --exit-zero --json tests > "$TMPDIR/audit.json"
```

The static scanner (`capabilities = []`) inspects both structural gate smells and audit-only signals:

- **Gate smells:** `monolithic-file`, `assertionless-test`, `sleep-flakiness`, `tautological-assertion`.
- **Usefulness smells:** `weak-assertion-only`, `mock-only-assertion`, `over-mocked` (`>= 3` mocks/test), `internal-mock` (`._*`), `conditional-assertion`, `broad-exception-check`, `unreasoned-skip`, `happy-path-only` (`>= 5` tests with `0` error checks).
- **Speed hazards:** `subprocess-spam`, `git-init-spam`, `fixture-scope-waste`, `parallel-blocker` (`os.environ` mutation, `os.chdir`, hardcoded `/tmp/...`).

Note: `just test-audit` continues to run `--profile gate` by default so CI gates stay backwards-compatible.

## Phase 4: Pareto Mutation Probe & 2×2 Q1–Q4 ROI Triage

Never brute-force mutation testing across an entire slow repository during triage. Select a bounded Pareto probe covering the top-K slowest and top-M smelliest files:

```sh
python3 -B scripts/test_roi.py select-probe --timing "$TMPDIR/timing.json" --audit "$TMPDIR/audit.json" --top-slow 5 --top-smelly 5 --budget 8
```

Run a bounded mutation sample (using [mutation-testing](../mutation-testing/SKILL.md) or 3–5 targeted semantic mutants per selected file) and save the per-file kill rates as JSON (`{"files": {"tests/test_foo.py": {"killed": 4, "total": 5}}}`), or proceed without `--mutation` when only static + timing data is needed.

Join all signals into the Vital Signs summary and **2×2 Q1–Q4 ROI Triage Table**:

```sh
python3 -B scripts/test_roi.py report --timing "$TMPDIR/timing.json" --audit "$TMPDIR/audit.json" --mutation "$TMPDIR/mutation.json"
```

## Act on the Quadrants (Handoff Matrix)

| Quadrant | Meaning | Next Skill / Action |
| --- | --- | --- |
| **Q4 — Slow & Low-Signal** | Burns suite time without catching faults (highest ROI fix) | Hand off to [test-cleanup](../test-cleanup/SKILL.md) to delete dead weight or rewrite around real contracts with before/after fault proof. |
| **Q2 — Slow & Useful** | Catches real faults but drags down `just test` | Hand off to `perf-analysis` → `perf-hillclimb` (`agent-practice-perf`) to eliminate sleep/subprocess/fixture waste or parallelize safely. |
| **Q3 — Fast & Low-Signal** | Cheap to run but gives false confidence (weak/mock-only/happy-path) | Hand off to [mutation-testing](../mutation-testing/SKILL.md) and `design-test-boundaries` to replace brittle mocks and strengthen assertions. |
| **Q1 — Fast & Useful** | High-value coverage at low cost | Keep as-is. |

Report the Vital Signs, the full Q1–Q4 table, top 3 highest-leverage actions, and confirm the repository working tree remained clean during the audit.
