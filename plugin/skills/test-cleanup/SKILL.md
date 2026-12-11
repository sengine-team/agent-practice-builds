---
name: test-cleanup
description: Use when a test file is a grab bag, tests duplicate each other or assert nothing, mocks replace the real contract, a unit test sleeps or uses the network, a flaky test needs an owner, or a cleanup must prove it kept regression coverage.
---

# Clean up a test suite

Split oversized test files along the same boundaries as the source modules, keep each test's intent in the test itself, and delete a test only after a remaining test still fails on the fault the deleted test caught.

Follow [mutation-testing](../mutation-testing/SKILL.md) for the mutate recipe and for hand mutants. This skill adds the cleanup order and the fail-before / pass-after proof. It does not restate how to install a mutation tool.

## 1. Split grab-bag files along module boundaries

Name the production module each test exercises. Put that test in a file named for that module.

When the repository has `agent-practice-sprawl.toml`, use each module's `paths` and `owns` as the boundary. A test file covers one module. Split a file that exercises two modules until it does not.

Move a test with the code it covers. A new `test_helpers` or `test_misc` file that imports several unrelated modules is still a grab bag.

## 2. Extract shared setup without hiding intent

Extract setup that is identical across tests into a fixture or a builder.

The test keeps two things:

- The input that makes this case different, passed at the call site.
- The assertion that names the outcome.

A builder returns a value. It does not assert. If you cannot tell what the test is checking without opening the helper, move that check back into the test.

```python
def member(**overrides: object) -> User:
    base = {"id": "u1", "role": "member", "active": True}
    return User(**(base | overrides))

def test_disabled_member_cannot_publish() -> None:
    with pytest.raises(PermissionError):
        publish(member(active=False), draft)
```

The helper supplies the boring fields. The test states `active=False` and the refusal.

## 3. Sort each test before you change it

| Kind | What you see | What to do |
| --- | --- | --- |
| Duplicate | One fault fails two tests, and reverting that fault makes both pass | Keep the test whose name states the rule. Delete the other in the edit step of section 6, after fail-before. |
| Dead | The production symbol is gone, the test is never collected, or it is skipped with no owner and no issue id | Delete it. Record the symbol or the skip reason. |
| Assertion-free | The test only calls code, or it only checks that a call returned or did not raise, while the behavior is a value, a side effect, or a refusal | Delete it, or add an assertion that names the outcome. |
| Mock-everything | Every collaborator is a mock, so a wrong collaborator implementation would still pass | Replace the mocks with a fake. See section 4. |
| Unhermetic unit | The unit test sleeps, opens a socket, resolves DNS, or reads the wall clock to decide a pass | Make it hermetic. See section 5. |
| Flaky | The same test sometimes fails with no production change | Quarantine it with an owner. See section 5. Do not delete it to make the suite green. |

A slow test is not a dead test. Keep it until a faster test fails on the same fault.

## 4. Replace mock-everything tests with a fake and a contract

A unit test that replaces every collaborator with a mock checks call order. It does not check the contract those collaborators implement.

Build a fake that does the collaborator's job in memory. Use the same operations the production code uses.

Cover that fake with the contract cases the real collaborator must pass: the same inputs and the same outcomes. When the real collaborator cannot run inside the unit suite, store those cases as inputs and expected outputs and run them against the fake.

Leave the type under test real. Do not mock the function the test claims to cover.

## 5. Keep unit tests hermetic, and quarantine flakes with an owner

A unit test does not sleep, poll the wall clock, open a socket, or resolve DNS. Pass time in as a value. Wait on a condition the test controls, with a bound the test sets.

Tests that need a real service belong in the integration suite, outside the unit recipe.

A flaky test stays in the tree. Mark it with the project's existing skip or quarantine marker. The marker text is one line and names both the failure mode and an owner. The owner is a person or an issue id. `team` and `later` are not owners.

```python
@pytest.mark.skip(reason="flaky: order-dependent clock; owner: issue 1204")
def test_report_uses_month_boundary() -> None:
    ...
```

Do not wrap a flaky test in a retry. In the change summary, say the quarantined test is not evidence the behavior works.

## 6. Prove the cleanup lost no regression coverage

Do this for every test you delete and for every assertion you narrow. A green suite does not prove this. Deleting an assertion also leaves the suite green.

1. **Fail-before.** On the unchanged suite, inject one fault the test should catch. Flip a boundary, drop a branch, or return the wrong value. The suite must fail. Record the failing test name and the fault in one sentence. Revert the fault before you edit tests.
2. **Edit.** Split, extract, rewrite, or delete, as sections 1–5 say.
3. **Fail-after the same fault.** Inject that same fault again. A remaining test must fail. If none does, the cleanup dropped coverage. Restore or add a test until one fails. Revert the fault.
4. **Pass-after.** Run the unit recipe with no fault in the tree. It must pass.
5. **Targeted mutation.** On the production code those tests cover, follow `mutation-testing`: the diff-scoped mutate recipe when the repository has one, otherwise two or three hand mutants. A mutant the old suite killed must still die. Revert every mutant before you finish, and before you start the next one.

Worked shape:

- Fault: in `parse_count`, change `n < 1` to `n <= 1`.
- Fail-before: `test_zero_is_rejected` fails. Revert.
- After deleting the duplicate `test_zero_is_rejected_too`, inject the same fault. `test_zero_is_rejected` still fails. Revert.
- Pass-after: the unit recipe passes.

## 7. Report the cleanup

Report these in the change summary:

- Files split, and the module each new file covers.
- Tests deleted, and whether each was a duplicate, dead, or assertion-free.
- Fakes that replaced mock-everything tests, and the contract cases they share.
- Quarantined tests, each with its owner and failure mode.
- Fail-before test name, fail-after test name, pass-after command result, and mutants killed.

The diff is tests, fixtures, and builders, unless the task also changed production behavior. A fault or mutant left in the tree means the proof is unfinished.
