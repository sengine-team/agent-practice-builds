---
name: mutation-testing
description: Use when verifying that behavioral tests actually detect bugs, setting up mutation testing, or wiring diff-scoped mutate recipes into a justfile. Not for read-only suite-wide ROI triage (use test-audit) or splitting/pruning test files (use test-cleanup).
---

# Mutation testing

Statement and branch coverage show which lines executed, not whether assertions catch bugs. Coding agents can easily write tests that hit every branch while missing behavioral checks. Mutation testing injects small faults (mutants) into the code under test and checks whether the test suite fails. A surviving mutant points to a gap in the tests.

Load `setup-strict-checks` first for the shared justfile conventions.

## 1. Mutate while writing tests

Whenever you write or change tests for behavioral logic, partition the legal inputs before mutants, then run a mutation pass before declaring the tests done:

1. **Partition legal inputs first.** Split the spec's legal inputs into disjoint subdomains that together cover every legal input, and cover each subdomain's boundaries. When a rule spans many inputs or histories, state one replayable property: a round-trip, an invariant, or a metamorphic relation. Keep a failing case replayable, including one from a known-bad implementation. Example: mutating a returned snapshot must not change the owner's state.
2. **Run the diff-scoped mutation recipe** (`just mutate`, or the language recipe such as `just mutate-py`, `just mutate-ts`, or `just mutate-rs`) against the files or diff you changed. Pass `--full` (for example `just mutate-py --full`) when you want a full-repository mutation scan across all configured targets.
3. **Inspect every surviving mutant:**
   - **Real gap:** strengthen or add a unit test that fails on the mutant, then re-run until it is killed.
   - **Equivalent mutant** (changes syntax without changing observable behavior): leave it alone or mark it with the tool's inline ignore annotation and a short reason.
   - **Dead weight:** if a slow test kills none of the sampled mutants, inspect its other obligations. Before removing it, follow [test-cleanup](../test-cleanup/SKILL.md) to verify what the remaining suite covers.
4. **When no mutation tool is configured yet** (or for languages without a native AST mutator): inject 2–3 targeted semantic mutants by hand—flip a boundary (`<` to `<=`), invert a condition, drop a branch or side effect, or reintroduce a past bug class from `git log`—run the unit test recipe to confirm the tests fail on each, and revert every mutant before finishing. Never leave a mutant in the working tree.

For deterministic performance tests, also inject relevant reread, reparse, unrelated archive work, full-buffer and retained-entry faults one at a time. Confirm each applicable work-count or memory assertion fails, restore the code after each run, and keep output correctness checks active. Follow `agent-practice-builds` for fixture and measurement scope.

## 2. Tools by language

Use the native AST or compiler-integrated tool for each language so invalid mutants are filtered out early and execution stays fast:

| Language | Tool | Skill / Recipe |
| --- | --- | --- |
| Python | `mutmut` | `strict-python-checks` (`mutate-py`) |
| TypeScript / JavaScript | `StrykerJS` (`@stryker-mutator/core`) | `strict-typescript-checks` (`mutate-ts`) |
| Rust | `cargo-mutants` | `strict-rust-checks` (`mutate-rs`) |
| Go | `gremlins` (`go-gremlins/gremlins`) | `mutate-go` (diff-scoped `gremlins unleash`) |
| Java / JVM | `PIT` (`pitest`) | Maven/Gradle plugin |
| C / C++ | `Mull` | LLVM plugin with `gitDiffRef` |
| Shell, Lua, QML, or polyglot | `universalmutator` or manual semantic mutants | `mutate-<lang>` or step 1.4 above |

## 3. Justfile and gate conventions

- **Keep `mutate` out of `just check`.** Mutation testing is slower than formatting, linting, typechecking, and unit tests. Expose `mutate-<lang>` (and optionally a composite `mutate:` recipe) as standalone recipes that agents run while authoring tests and CI can run on pull requests or nightly.
- **Scope to the diff by default, with a `--full` switch.** On local branches and pull requests, bare `just mutate-<lang>` should target only changed files or lines against the merge base (including uncommitted working-tree edits). Support `just mutate-<lang> --full` for a full-repository sweep (nightly, periodic, or baseline runs), and forward any other arguments directly to the underlying tool.
- **Run fast unit tests only.** Never run E2E, browser, or database-heavy integration suites under a mutation runner. Enable per-test coverage filtering where supported so each mutant only runs the tests covering that line.
- **Exclude non-logic code.** Keep tests, fixtures, generated code, migrations, and pure DTOs out of the mutation target list.
- **Use build scratch for heavy runs.** Route `cargo-mutants` and other disk-heavy runners through the project's build-scratch wrapper when the `agent-practice-builds` scratch guidance applies.
- **Fail when the tool is missing.** Follow `setup-strict-checks`: a missing mutation binary fails with an install message rather than silently skipping.

## 4. Thresholds and equivalent mutants

- **Ratchet, do not block day one.** Existing repositories often start below 40% mutation coverage. Measure a baseline, enforce high kill rates on *changed* code, and raise the threshold as tests improve.
- **Handle equivalent mutants explicitly.** 100% mutation coverage is rarely realistic. Use the tool's inline ignore comment with a brief reason for verified equivalent mutants instead of disabling the check.

## 5. Verify the mutation recipe

1. Run `just mutate-<lang>` on a clean tree and confirm it executes against the target code.
2. Temporarily remove or weaken one assertion in a unit test and confirm a mutant survives.
3. Restore the assertion and confirm the mutant is killed again.
