---
kind: process
status: active
last_verified: 2026-12-11
---

# Agent Practice Builds features

Choose a feature by the task you want to perform. For repeatable checks, use the [project verification skill](../../.agents/skills/verify-app/SKILL.md).

## Coverage

Coverage is complete for the 19 shipped skills, the optional shell hook, host installation and the four build helpers.
The hook has direct input and output evidence. The three skill guides describe the packaged workflows. Their example prompts still need individual live host runs.

| Feature | What you can do | Actors | Surfaces |
| --- | --- | --- | --- |
| [Choose and run a development playbook](task-playbooks.md) | Choose among 6 skills for interactive development tasks. | human, llm | skill |
| [Set up strict repository checks](strict-checks.md) | Choose among 8 skills for language and config checks. | human, llm | skill |
| [Verify changes and maintain project recipes](project-verification.md) | Choose among 5 skills for verification and upkeep. | human, llm | skill |
| [Pytest reminders](pytest-reminders.md) | Opt in and get a recipe suggestion for a shell call. | human, llm | hook |
| [Build tools](build-tools.md) | Install the plugin, isolate scratch files and wait for CPU capacity. | human, llm | cli |
