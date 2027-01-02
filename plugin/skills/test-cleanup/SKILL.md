---
name: test-cleanup
description: Use when splitting test files, removing duplicate tests, simplifying fixtures or test doubles, or preserving regression coverage during suite cleanup. Not for read-only suite triage (use test-audit) or designing new test architecture from scratch (use design-test-boundaries).
---

# Clean up a test suite

Before editing, run the affected suite through its usual recipe. Record the collected cases, including parameter values, skips and expected failures. For an existing intermittent failure, record the failure and use [bug-fix](../bug-fix/SKILL.md) to investigate it. An unrelated failure cannot serve as proof that a test detected a fault.

## Run the static pre-check first

Before opening test files for manual inspection, run the deterministic pre-check `audit-tests` (or `just test-audit` when wired into the repository) across the target paths. It scans Python, Bash/Bats, TypeScript/JavaScript, and Rust test files and flags four structural candidates immediately:

- `monolithic-file`: files exceeding line or test-count limits (`--max-lines`, `--max-tests`), ready to split by behavior.
- `assertionless-test`: test cases with no explicit assertion or expected-panic/error check.
- `sleep-flakiness`: `sleep`, `setTimeout`, or timer waits inside test code.
- `tautological-assertion`: constant truthy checks, self-comparisons (`x == x`), or `|| true` neutralized checks.

Use `--json` for structured triage or `--exit-zero` during advisory scans, and open only the flagged files plus any suite files the user asked to reorganize.

## Split by the behavior under test

When a test file reaches a line limit or Sprawl budget, never drop or weaken a regression assertion to fit. Split the tests into focused files or subpackages that mirror the source modules, such as `tests/<area>/`. Extract shared fixtures and helpers while keeping each case's inputs and assertions visible.

Group unit tests by the production module or public behavior they exercise. Follow the repository's test naming and discovery conventions. Where a Sprawl module map exists, check its source paths, test paths and ownership descriptions. Keep an integration or end-to-end scenario together when the interaction between modules is what it verifies.

Move each case with its parameterization, markers, setup and teardown. Check relative test data paths, snapshots, fixture visibility and CI selectors that name the old file. Extract repeated setup into a fixture or builder that gives each test fresh mutable state. Keep the input that distinguishes the case and the assertion about its outcome visible in the test. For comment-only edits, use [kill-comments](../kill-comments/SKILL.md). Preserve runner directives and recorded reasons for skips.

## Decide what each candidate covers

| Candidate | Action |
| --- | --- |
| Possible duplicate | Map every distinct input boundary, assertion, side effect and regression in the candidate to a retained case at the appropriate test level. Two cases failing on one fault may still protect different behavior. |
| Test without an explicit assertion | Check whether successful completion, an expected exception, a fixture check or a runner-provided snapshot is the contract. Preserve that check. If the contract is a returned value or side effect, assert it directly. |
| Skipped or undiscovered case | Check the intended platform, markers, CI jobs and issue history. Restore discovery or track the live obligation. Delete an obsolete case only with evidence that its contract was retired. Record that evidence separately from executed tests. |
| Slow case | Keep it unless a faster case covers its distinct obligations, including any real integration it exercises. |
| Mock-heavy case | Keep interactions that are part of the contract, such as sending a notification exactly once. Prefer real local collaborators or a small fake for incidental dependencies. Verify a fake and the real implementation with shared contract cases, running the real side in the integration suite when needed. Record any unverified contract. |
| Unit test that depends on time or a service | Use a controlled clock, a local double or a bounded signal the test controls. Keep real-service checks in the integration suite and confirm they still run there. |
| Flaky case | Reproduce and fix the cause when possible. If quarantine is necessary, follow the project's quarantine process, record the failure, owner or tracking issue, and how to rerun the case and remove the marker. Report the loss of active coverage. |

## Verify the change

1. For each distinct obligation affected by a deletion or weaker assertion, introduce a representative fault on the original tests. Run the candidate and confirm it fails for the expected reason. Record the input, fault and failing assertion. Undo only the fault. If the original case never checked the obligation, record that gap and strengthen the test for a live contract.
2. Make the cleanup. Repeat each fault with the revised suite and identify the retained case that fails for the same reason. Restore or strengthen a case if the fault now passes. Revert each fault before trying the next.
3. Follow [mutation-testing](../mutation-testing/SKILL.md) for changed behavioral tests. A tests-only diff may select zero production lines. Target the exercised production functions explicitly or use the skill's manual mutants. Reuse the before-and-after fault checks when they cover those targets. Record the faults exercised and any survivors.
4. With faults removed, compare collected cases to the baseline. Account for renames, parameterized variants, deletions and changed skips. Run the moved files independently and together to expose shared state or order dependencies, then run the affected unit or integration recipes and the repository gate.

For example, suppose a parser rejects counts below one. Changing `n < 1` to `n <= 1` makes the original `test_one_is_valid` fail on input one. Revert the fault, consolidate that case into a parameterized boundary test, then repeat the fault. The retained case for one must fail on the same rejection. Restore the comparison and confirm that case passes.

Report where the tests moved, which obligations justified each deletion, the failing cases before and after each fault, and the clean-suite commands and results. Name any excluded or quarantined cases and any behavior whose coverage remains unverified.
