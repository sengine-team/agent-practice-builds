# Expert review of runtime behavior and design

First prove that the changed feature works end to end in the real app, CLI, or service.
Run this judgment pass during expert review after deterministic checks pass. Use it for new
features, changed user-facing behavior, and UI, TUI, or CLI changes.
Keep it outside `just ci`, deterministic feature proofs, and the code-review harness.
For changes with no affected runtime surface, record `Not applicable`.

## Scope the changed journeys

1. Compare the review base and target revision. List the changed feature IDs or entry points
   and the user goals they affect. Include a journey through another surface if the change
   affects a handoff, shared behavior, or a shared component there.
2. Take the expected behavior from `docs/features/`, the task, and applicable design guidance.
   Pick an unchanged sibling surface or base capture when it helps establish the app's conventions.
   Use it only as a reference. Findings and fixes apply to the changed behavior and its effects.

## Capture evidence from the running artifact

1. Follow the project's `.agents/skills/verify-app/SKILL.md` to launch and drive the target.
   If that skill is missing, record the equivalent project commands and isolation steps.
   Use a scratch profile, disposable fixtures, and isolated service endpoints as needed.
2. Drive the normal entry point from the user's starting state to the observable result.
   Exercise the relevant edge cases, including changed failure and recovery paths.
   Follow changed handoffs end to end, including the result at the receiving surface.
   Save proof of the outcome itself, such as a generated file, persisted state, or the result
   visible to the user. A screenshot counts as outcome evidence when it shows that result.
3. Capture the states the user encounters using the project's drivers.

   | Surface | Evidence to save |
   | --- | --- |
   | Web or desktop UI | Browser or `gui-sandbox` screenshots of changed states at representative window sizes. Save a short action trace when order or transitions matter. |
   | CLI or TUI | Exact commands or keys and a terminal transcript. For CLI calls, include stdout, stderr, and exit status. Capture a terminal image when layout matters. |
   | API, MCP, or service | Real requests and responses, plus the resulting state or output of the consuming surface. |

4. Keep the artifacts outside the source tree and preserve them through teardown.
   Record the target revision, artifact or build identity, environment, inputs, steps,
   expected result, and artifact paths. Use shareable fixtures and remove sensitive data
   before handing evidence to the reviewer.

## Ask an LLM expert to inspect the evidence

Give a read-only LLM reviewer the changed scope, expected results, evidence files, and
reference captures or design guidance. Select a reviewer that can open each artifact type
the review needs. Ask it to inspect the actual captures and apply these criteria in order.

1. **End-to-end behavior.** Does the real workflow reach the intended outcome, including
   the relevant edge cases? Check the final result and any changed error or recovery behavior.
   Mark the journey `Fail` when the outcome is wrong or `Unrun` when runtime evidence is
   missing. Mocked tests and screenshots of intermediate states cannot establish the outcome.
2. **Usability.** Can the user find the action, understand the feedback, and complete the
  task? Check relevant keyboard, focus, and accessibility behavior.
3. **Design fit.** Inspect hierarchy, legibility, spacing, and controls in screenshots.
  Inspect labels, layout, examples, and error wording in terminal output.
  Tie each concern to a specific state and its effect on the user.
4. **Consistency.** Compare terminology, interaction patterns, and outcomes across
  changed surfaces and relevant references. Identify where the changed surface stands
  out and what convention or user expectation it breaks.

## Record the verdict and recheck fixes

Ask for a verdict per changed journey and the artifact paths the reviewer opened.
Use `Pass` when the reviewer inspected the required evidence and found no material issue.
Use `Fail` for an observed material issue and `Unrun (<reason>)` when missing evidence
or reviewer capabilities prevent a judgment. For each issue, cite the artifact and
step, expected and observed behavior, user impact, and a concrete fix.

Report the reviewed revision, reviewer model, scope, verdicts, and evidence alongside the
code review result. A code review pass does not clear a runtime failure or unrun journey.
After a fix, recapture and re-review the affected journeys. Carry forward prior evidence
only when the intervening changes leave the reviewed scenarios and runtime inputs intact.
