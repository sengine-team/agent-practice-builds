# Expert review of runtime behavior and design

First prove that the changed feature works end to end in the real app, CLI, or service.
Run this judgment pass during expert review after deterministic checks pass. Use it for new
features, changed user-facing behavior, and UI, TUI, or CLI changes.
Keep it outside `just ci`, deterministic feature proofs, and the code-review harness.
For changes with no affected runtime surface, record `Not applicable`.

## Scope the changed journeys

Set `helper` to the absolute path to [runtime_review.py](../scripts/runtime_review.py)
in the installed or checked-out review skill. Run it from the target repository.
The helper compares committed trees.

```sh
python3 "$helper" scope --base "$base" --target "$target" > "$scope_file"
```

Each match names a feature document, a surface, and its changed paths. The helper uses
`kind: feature`, `surfaces`, and optional `source_paths` in Markdown frontmatter under
`docs/features/`. The feature document itself always maps to its declared surfaces.
Write `surfaces` and `source_paths` as simple inline or block lists. Use repository-relative
paths or case-sensitive shell patterns in `source_paths`. A wildcard can match across a
directory separator. Map shared files to every surface they affect. Split a feature's
mapping across documents if different paths should select different surfaces.

The helper inspects both the merge base and target so it can find removed paths and
feature declarations. Skip untouched features. Review each `unmapped_paths` entry and
each ambiguous match against the task and the diff. Add affected journeys, including
handoffs and shared behavior, when paths or feature docs alone cannot show the impact.
Record why an empty or unresolved scope is `Not applicable` or `Unrun`.

## Capture and verify the running artifact

1. Follow the project's `.agents/skills/verify-app/SKILL.md` to launch and drive the target.
   If that skill is missing, record the equivalent project commands and isolation steps.
   Use a scratch profile, disposable fixtures, and isolated endpoints as needed.
2. Use the [capture guides and templates](runtime-capture-guides.md) for desktop, web,
   TUI, CLI, MCP, and other surfaces. Save evidence outside the source tree.
   Remove sensitive data before sharing it.
3. Verify each bundle using the surface from the guide and the saved scope output.

   ```sh
   python3 "$helper" verify "$bundle" --surface "$surface" --scope "$scope_file"
   ```

   The helper matches the bundle's revision against the scope output. It checks for
   nonempty artifacts and checks the capture's health report for
   zero uncaught errors, crashes, and unexpected exits. For web it also checks the console
   and network error totals. It screens runtime and console logs for common fatal messages.
   A failed check keeps the bundle out of LLM review. Record an observed failure as
   `Fail`, or missing capture as `Unrun`, and recapture after correcting the issue.
   A clean check gives the reviewer evidence to inspect. The reviewer still has to open
   the captures and judge the outcome.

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
