---
kind: feature
status: draft
last_verified: 2026-12-12
actors: [human, llm]
surfaces: [skill]
---

# Verify changes and maintain project recipes

## Agent Index

- **Kind:** feature
- **Status:** draft
- **Read when:** Choosing a skill for this task.

## Sub-features

- `feat.agent-practice-builds` (`llm` / `skill`) Find the project’s checks and expose them as recipes.
- `feat.mutation-testing` (`llm` / `skill`) Check whether tests catch changes in behavior.
- `feat.fuzz-testing` (`llm` / `skill`) Search parsers and decoders with bounded generated inputs.
- `feat.property-ui-testing` (`llm` / `skill`) Explore random valid UI actions for invariant violations.
- `feat.test-cleanup` (`llm` / `skill`) Split and prune tests without losing regressions.
- `feat.upgrade-deps` (`llm` / `skill`) Preview and update locked dependencies and pinned tools.
- `feat.create-verification-skill` (`llm` / `skill`) Create a repeatable runtime check for a project.
- `feat.migrate-features` (`llm` / `skill`) Map capabilities that already ship.

## How to get to it

Name the skill in a request from the target project. For runtime verification, start with its feature index and follow the local verify-app skill.

## Driving it

- `agent-practice-builds` — Ask for a focused test and the full CI command. Expect recipes that preserve the project’s arguments and environment, plus a `_wait-cpu` prerequisite on `test`, `typecheck`, `check`, and `ci`. For an unowned app, expect a sidecar justfile with `APP_ROOT`, sidecar `docs/features/`, and sidecar verify-app and strict-check configs that leave the upstream git status empty.
- `mutation-testing` — Supply changed tests and the code they cover. Expect legal inputs split into disjoint subdomains and boundaries before a diff-scoped mutation run, one replayable property when a rule spans inputs or histories, and an explanation or stronger test for each survivor.
- `fuzz-testing` — Ask to fuzz a parser or decoder. Expect a bounded `just fuzz` recipe that waits for CPU and writes corpora to scratch. The recipe stays out of `just check` and `just test`. Minimized crash seeds are committed, and `just test` replays them.
- `property-ui-testing` — Ask for UI invariant exploration. Expect random valid action sequences, a bounded `test-ui-properties` recipe that depends on `_wait-cpu`, writes traces, screenshots, and seeds under scratch, and enforces a step cap, a run cap, and a time cap. Expect that recipe to stay outside `just check` and `just test`, and a shrunk failing sequence committed so `just test` replays it. Expect `verify-user-flow` to stay the named-journey skill.
- `test-cleanup` — Ask to split a mixed suite and consolidate duplicates. Expect a before-and-after case inventory and a retained test that fails on each sampled fault the deleted cases caught.
- `upgrade-deps` — Ask for an upgrade preview. Expect an on-demand recipe accepting `--check`, a separate path to apply upgrades, and a single selected version of each dependency outside a dated migration.
- `create-verification-skill` — Ask the agent to exercise a public entry point on scratch data. Expect a local verify-app skill with commands and evidence.
- `migrate-features` — Ask for a feature inventory. Expect operator instructions, stable IDs and an explicit record of unrun behavior.

<!-- judgment: feat.agent-practice-builds feat.mutation-testing feat.fuzz-testing feat.property-ui-testing feat.test-cleanup feat.upgrade-deps feat.create-verification-skill feat.migrate-features - interactive LLM skill prompts require a live host session -->

## Gotchas

Run mutation tests and dependency upgrades on demand. A test cleanup needs fail-before and pass-after evidence, not only a green suite. Use disposable data for live feature checks.

Package checks cover skill names and descriptions. Individual host sessions are Unrun (no host session exercised for each prompt).
