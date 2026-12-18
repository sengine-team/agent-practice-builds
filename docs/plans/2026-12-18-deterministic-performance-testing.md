---
kind: plan
status: draft
last_verified: 2026-12-18
---

# Make performance regressions observable with deterministic work counts

Build a reusable test helper and make deterministic performance tests a default for applicable tools, daemons, collectors, and scanners. Gate the tests in project CI after a working pilot demonstrates the approach. This plan describes future work; it does not implement the helper or change any skill.

## Agent Index

- **Kind:** plan
- **Status:** draft
- **Read when:** adding performance tests, creating a project verification skill, or changing performance practice and CI templates.
- **Search terms:** deterministic performance, work counters, incremental scan, tracemalloc, SQLite query plans, daemon diagnostics, test-perf.

## Sources and scope

Three agent-practice briefs define this plan: the collector gate design, b-20261218-1240-3361; required skill wiring, b-20261218-1241-325b; and additional performance metrics, b-20261218-1241-2a33. The owner requires these tests by default for applicable projects. An inapplicable metric needs a documented reason and an applicable substitute. It must never silently skip. The plan preserves the owner's preference for a working proof of concept before adding gates or provenance hardening.

This repository currently runs unittest discovery through `just test`, with `check` and `ci` composed above it. Its GitHub matrix also runs unittest directly, so adding a just recipe alone will not reach every CI path. `scripts/init_sidecar.py` renders a separate justfile for an upstream project. Changes to generated projects must account for their language and existing test runner rather than imposing Python instrumentation on every project.

## Define the helper and its invariants

1. Add a dependency-free, versioned `tests/perf_support.py` for copying into a consuming project. Add a `tests/perf/test_collector_work.py` pytest template and a Builds reference. Document source version, destination, updates, and ownership. Verify that packaged-provider and installed-consumer copies contain the intended version. Keep this repository's helper self-tests compatible with unittest.
2. Expose injected wrappers for file opens, metadata stat and directory listings, actual bytes returned by reads, archive decompressions, JSON parses, SQLite queries, subprocess launches, and network calls. Count per relative path or named operation where useful. Supply snapshot, delta, reset, and exact-key assertions, including absent paths. Patch dependencies where the application looks them up and cover alternate I/O paths. Count real results, not requested read sizes. Prove instrumentation sees each path before treating zero as evidence.
3. Create seeded fixtures with 250 and 1,000 distinct files, expected results, and count formulas. Assert cold-scan work and a byte bound based on fixture payload. Warm the collector. Then require complete, correct output and zero content reads, decompressions, and parses on an unchanged scan. Replace exactly one file with controlled distinct metadata and content. Require that path to be read and parsed exactly once, with no unrelated file or archive work. Test new files, deletion, and invalidation separately. State that metadata stat or listing can remain O(N). The O(changed) claim concerns content processing and other explicitly instrumented incremental work.
4. Test the helper and representative consumer with deliberate reread, reparse, unrelated archive work, missing-path, and reset faults. A full-buffer and retained-entry mutant must also fail the memory tests. Pin fixture seeds and check output correctness in every scenario. This prevents skipped work from passing as an optimization.

## Measure memory and other work without conflating scopes

Run Python allocation tests in an isolated measured process. Set up fixtures first, collect garbage, then start `tracemalloc`. At both fixture scales, assert a documented, generous fixed peak traced-allocation bound for streaming. Exclude output consumption or bound it explicitly. After warmup, compare post-`gc.collect()` current traced memory and cache cardinality after many identical and changed ticks. Require correct results and project-specific retained-growth bounds. Calibrate limits across supported environments with headroom before enforcement. `tracemalloc` covers Python-traced blocks, not all native allocations or RSS.

Count SQLite queries for named operations and verify indexed lookup plans for identified hot queries. Pin SQLite or use robust query-specific checks because [EXPLAIN QUERY PLAN output can change](https://sqlite.org/eqp.html). Do not ban all scans: some are appropriate. Record page-cache and lookaside counters where exposed. Count subprocess and network calls at injected boundaries and assert the expected operation-specific counts.

Use runtime-appropriate allocation instrumentation for Rust and C++; Python tracing cannot measure another process. Evaluate memray or pytest-memray for supported native-heavy Python paths. Verify native allocation coverage and platform support. Evaluate DHAT and Callgrind or gungraun for Rust and C++ allocation or instruction budgets, and cProfile call counts for Python. Lock the toolchain and workload. Establish stability before a required budget becomes a gate. If a selected required tool is missing, fail clearly. Optional tools remain diagnostics until adopted. Dependency choice, licensing, support, and scope require separate review.

For a real Linux daemon, collect controlled `/proc/PID/io` `rchar` deltas after startup and during warm and repeated ticks. Record child-process scope, permissions, filesystem, and kernel conditions. `rchar` includes cached and unrelated process reads. It is not disk bytes. Collect smaps and isolated cgroup `memory.stat` file and anon evidence to distinguish file cache from process memory. These measurements diagnose real behavior but do not replace deterministic counters. RSS, hardware counters, file/anon memory, wall time, and CodSpeed results depend on the environment. Use isolated controlled runners and calibrated bounds, or report them as advisory. Keep hyperfine and pytest-benchmark for measured optimization.

## Wire the practice into source skills and templates

| Owner and source | Required change | Verification |
| --- | --- | --- |
| Builds `plugin/skills/agent-practice-builds/SKILL.md` | Inventory input, scanning, streaming and retention paths; require seeded counts, unchanged and one-change rescans, peak and repeated-tick tests, and `just test-perf` in `just ci`. | Skill tests assert guidance and CI chain. |
| Builds `plugin/skills/agent-practice-builds/references/recipes.md` | Give runnable locked-pytest and scratch examples, helper copy/update instructions, limits, and clear failures for missing requirements. | Run examples in a fresh representative project. |
| Builds `plugin/skills/bug-fix/SKILL.md` | Require the original repro and a deterministic class regression for performance, caching, scans, and resource leaks in the gate. | Skill test checks both regression and gate guidance. |
| Builds `plugin/skills/create-verification-skill/SKILL.md` | Generated `.agents/skills/verify-app/SKILL.md` names the performance gate, fixture, bounds, and evidence separately from live runtime verification. | Generate and inspect a project skill. |
| Builds `plugin/skills/route-task/SKILL.md` and `plugin/skills/mutation-testing/SKILL.md` | Route new tools and performance fixes to this practice; add semantic reread, reparse, buffering, and retained-state mutants. | Skill tests and mutation checks exercise the routes and failures. |
| Builds `scripts/init_sidecar.py`, templates, fixtures, `tests/test_sidecar_build.py`, and `tests/test_skills.py` | Generate a language-appropriate `test-perf` and verify-app template, and prove the generated CI chain. Update applicable existing verify-app instances with their owners. | Generate a fresh scanner and confirm its CI invokes the gate; preserve non-Python and existing unittest paths. |
| Builds `justfile` and `.github/workflows/ci.yml` | Add locked pytest through the scratch wrapper, compose `test-perf` into `check` and `ci`, and add an explicit Linux CI step for the direct unittest matrix. | A missing pytest or required instrumentation fails; no blanket markers or optional skips hide the gate. |
| Sprawl `skills/performance-budgets/SKILL.md` | Require the same baseline and CI wiring beyond request-path caches. Existing count budgets complement exact invariants. | Sprawl skill tests and a representative project demonstrate both checks. |
| Shared-devtools source skills `writing-python`, `writing-rust`, and `writing-cpp` | Locate the canonical source repositories before editing; teach the applicable runtime measurements and link the project-specific strict-check handoffs. Update provider and consumer copies through their normal release flow. | Each skill's tests and installed-copy checks prove the guidance ships. |

Sprawl `perf --no-update` may be used only when its budget is separately configured and wired. CI must never silently seed or update a baseline. Indexed documentation changes follow each repository's reindex and strict-check rules.

## Deliver and verify in dependency order

1. Implement the helper, self-tests, fixture, and deliberate mutants. Prove exact counters and memory measurements locally before wiring a gate.
2. Pilot a fresh representative Python scanner generated from the template. Measure cross-platform bounds and retain evidence of correct outputs and mutant failures. Show the owner the working proof before adding gate enforcement.
3. Add the Builds recipes, sidecar generation, skills, and CI wiring. Update Sprawl and the canonical shared-devtools skills with their maintainers. Ship and inspect the provider and consumer copies. Record every inapplicable metric and its substitute.
4. Run each affected repository's required checks. In the fresh scanner, run `just ci`. Inject each named reread, reparse, unrelated archive, full-buffer, retained-entry, and applicable subprocess/network/query regression separately. Each must make CI fail. Restore the fixture after each test. Also verify deletion, new-file, invalidation, absent instrumentation, reset, and missing-tool failures.
5. Record fixture seeds, runtime and tool versions, expected formulas, calibrated limits, CI commands, and evidence in the project's verification skill. On failure, restore the prior template or skill release. Leave the new gate disabled until the failure is understood. Do not weaken bounds or seed a baseline merely to pass.

Acceptance requires a correct cold scan, zero repeated content work, bounded one-change work, correct results at both scales, stable memory limits, and CI failures for the deliberate regressions. Diagnostics and optional tools are reported with their coverage and platform limits; they cannot substitute for the deterministic assertions.

## Complexity budget

| Item | Budget | Planned | Over by | Reason |
| --- | --- | --- | --- | --- |
| New modules or packages | 1 | 1 | 0 | One copied test helper; fixture and tests remain test files. |
| New external services or daemons | 0 | 0 | 0 | Measurements run within tests or inspect an existing daemon. |
| New protocols or wire formats | 0 | 0 | 0 | Counters use local test data; no shared wire format is proposed. |
| New abstraction layers or wrappers around a framework | 0 | 0 | 0 | Injected measurement functions stay in the helper. |
| New lines | 0 | 0 | 0 | This docs-only dispatch adds no product code; implementation sizing is a separate task. |

Implementation owners must estimate and obtain any required grants for actual modules, dependencies, and code growth before they implement the plan. This table grants no implementation budget beyond this documentation task.

## Library search

Not needed: the first helper uses the Python standard library and introduces no dependency. The planned pytest template uses the consuming project's locked test dependency. Evaluate memray, pytest-memray, DHAT, Callgrind, and gungraun only for workloads that need their coverage. Compare support, maintenance, license, and cost before adoption. The named tools are candidates, not approved dependencies.
