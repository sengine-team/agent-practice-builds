---
name: perf-hillclimb
description: Use when optimizing latency, throughput, memory usage, database queries, or build/test/CI speed. Enforces a measured baseline, isolated hypotheses, before/after benchmarks, and automatic revert when a change does not measurably win.
---

# Optimize performance (measured hillclimb)

Never optimize blind. Every optimization must beat a reproducible baseline without breaking tests or readability.

## Playbook

1. **Define the metric and workload:** Name one primary metric (e.g., p95 latency, wall-clock seconds, peak RSS, query count) and a deterministic command to measure it.
2. **Capture a clean baseline:**
   - Run the benchmark at least 3 times (warmed if applicable) and record the median and spread.
   - Profile before editing (`py-spy`, `cProfile`, `cargo flamegraph`, `EXPLAIN ANALYZE`, `pytest --durations=20`, etc.) to find the actual bottleneck.
3. **Iterate one hypothesis at a time:**
   - State the hypothesis and expected win in one sentence.
   - Make **one isolated change** (no bundled refactors).
   - Re-run the exact same benchmark (3+ runs) and the test suite (`just test` / `just check`).
   - **Keep or revert:** Keep the change only if the metric measurably improves beyond noise and all checks pass; otherwise `git checkout --` and record the dead end so it is not retried.
4. **Stop and report:**
   - Stop once the target budget is met or returns diminish.
   - Run the full repository gate (`just check`) and `agent-practice-sprawl` (do not blow module budgets or add unjustified complexity for a tiny gain).
   - Report a compact before/after table of kept changes, reverted dead ends, and final gate status.
