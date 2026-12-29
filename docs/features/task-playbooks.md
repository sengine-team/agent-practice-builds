---
kind: feature
status: draft
last_verified: 2026-12-11
actors: [human, llm]
surfaces: [skill]
source_paths:
  - plugin/skills/route-task/**
  - plugin/skills/bug-fix/**
  - plugin/skills/investigate/**
  - plugin/skills/perf-hillclimb/**
  - plugin/skills/kill-comments/**
  - plugin/skills/local-code-review/**
  - scripts/perf_hillclimb.py
  - scripts/hillclimb/**
  - scripts/audit_comments.py
  - scripts/comment_audit/**
  - scripts/review_harness.py
  - scripts/review_state/**
---

# Choose and run a development playbook

## Agent Index

- **Kind:** feature
- **Status:** draft
- **Read when:** Choosing a skill for this task.

## Sub-features

- `feat.route-task` (`llm` / `skill`) Choose a playbook for an unclassified request.
- `feat.bug-fix` (`llm` / `skill`) Repair a reproducible defect.
- `feat.investigate` (`llm` / `skill`) Trace existing behavior.
- `feat.perf-hillclimb` (`llm` / `skill`) Measure a performance change.
- `feat.kill-comments` (`llm` / `skill`) Remove comments that restate the code.
- `feat.local-code-review` (`llm` / `skill`) Review a branch before opening a pull request.

## How to get to it

Open the target checkout in an agent host with the plugin installed. Name the skill in your request or ask `route-task` to choose one.

## Driving it

- `route-task` — “Route this flaky test failure.” Expect a bug-fix checklist. For “Split this test file and consolidate its duplicates,” expect the [test-cleanup workflow](project-verification.md#driving-it).
- `bug-fix` — Supply a failing input. Expect the original reproduction to pass after the fix, a regression test for that input, and either a named harness or check change that catches the whole class or a filed garden candidate.
- `investigate` — Ask where a setting takes effect. Expect file and line references with the working tree untouched.
- `perf-hillclimb` — Supply a repeatable slow command. Expect comparable before and after measurements for each retained change.
- `kill-comments` — Supply a diff. Expect a public API's requires and effects, and explanations of non-obvious constraints, to survive cleanup. An input precondition becomes a type, a raised or returned error, or a test, never an assert.
- `local-code-review` — Supply the base ref and checked commit. Expect findings tied to the reviewed revision. A bug fix with no new or updated fail-before and pass-after test is Important, as is a check-then-write race, a dropped unknown field, a missing outbound deadline, or an unbounded queue.

For a new feature or a UI or CLI change, ask for expert review of the changed flow.
For example, ask how a renamed CLI option affects a first run and recovery from invalid input.
Expect proof of the real outcome end to end before any judgment about usability or design.
For a CLI, keep the command transcript and the result the command produced.
The reviewer may consult an unchanged sibling command for comparison. Its own behavior stays
outside the review scope. Keep this judgment pass outside deterministic CI.
[Runtime behavior and design workflow](../../plugin/skills/local-code-review/references/runtime-expert-review.md)

<!-- judgment: feat.route-task feat.bug-fix feat.investigate feat.perf-hillclimb feat.kill-comments feat.local-code-review - interactive LLM skill prompts require a live host session -->

## Gotchas

Run deterministic checks before asking for local code review. Use the same workload for both performance measurements.

Package checks cover skill names and descriptions. Individual host sessions are Unrun (no host session exercised for each prompt).
