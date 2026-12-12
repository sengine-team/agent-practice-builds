---
name: perf-hillclimb
description: Use when optimizing latency, throughput, memory usage, database queries, or build/test/CI speed. Enforces a measured baseline, isolated hypotheses, before/after benchmarks, and automatic revert when a change does not measurably win.
---

# Optimize performance (measured hillclimb)

Never optimize blind. Every optimization must beat a reproducible baseline without breaking tests or readability.

## Playbook

Use `scripts/perf_hillclimb.py` to run N-iteration benchmarks, compute median/p95/MAD/delta statistics, record dead ends outside the tracked tree, and auto-revert non-winning edits cleanly via git.

1. **Define the metric and workload:** Name one primary metric (e.g., wall-clock seconds, p95 latency, peak RSS, query count, or throughput) and a deterministic command to measure it (`--metric-mode wall`, `--metric-mode regex --metric-regex <pat>`, or `--metric-mode json-key --metric-key <key>`, with `--direction lower|higher`).
2. **Capture a clean baseline:**
   - Profile before editing (`py-spy`, `cProfile`, `cargo flamegraph`, `EXPLAIN ANALYZE`, `pytest --durations=20`, etc.) to find the actual bottleneck.
   - Capture an N-run baseline (at least 3 measured runs plus warmup):

     ```sh
     python3 -B scripts/perf_hillclimb.py baseline --cmd "<benchmark>" --runs 5 --warmup 1 --metric-name "<metric>"
     ```

3. **Iterate one hypothesis at a time:**
   - Make **one isolated change** (no bundled refactors).
   - Run the statistical evaluator with your one-sentence hypothesis and the repository test command:

     ```sh
     python3 -B scripts/perf_hillclimb.py evaluate \
       --hypothesis "<expected win in one sentence>" \
       --check-cmd "just test" \
       --min-improvement-pct 2.0
     ```

   - **Keep or auto-revert:** The harness keeps the change and promotes the baseline only when `--check-cmd` passes, median improvement beats `--min-improvement-pct` and the MAD noise band (`--noise-multiplier`), and p95 does not regress beyond `--max-p95-regression-pct`. Otherwise it automatically runs `git checkout HEAD --` on the modified tracked files (or `--revert-path` targets) and logs the dead end so it is not retried. Use `--no-revert` only when inspecting a dry run, or `scripts/perf_hillclimb.py compare --baseline-cmd ... --candidate-cmd ... --interleave` for a one-shot A/B comparison.
4. **Stop and report:**
   - Stop once the target budget is met or returns diminish.
   - Run the full repository gate (`just check`) and `agent-practice-sprawl` (do not blow module budgets or add unjustified complexity for a tiny gain).
   - Emit the before/after summary table of kept changes and reverted dead ends with `python3 -B scripts/perf_hillclimb.py report`, along with the final gate status.
