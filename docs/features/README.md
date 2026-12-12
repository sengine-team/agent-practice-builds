---
kind: process
status: active
last_verified: 2026-12-12
---

# Agent Practice Builds features

Choose a feature by the task you want to perform. Run `just verify-features` for automated fenced proof blocks, and see the [project verification skill](../../.agents/skills/verify-app/SKILL.md) for manual and judgment flows.

## Coverage

Coverage is complete for the 26 shipped skills, the optional shell hook, the unified four-host installer, the custom-lint replay, the six build helpers (including the sidecar build path), the deterministic feature proof runner (`scripts/verify_features.py`), the feature drift checker, and the static test-cleanup pre-check (`scripts/audit_tests.py`).
The hook, build helpers, custom-lint replay, feature runner, drift checker, and test auditor have automated fenced proof blocks executed by `just verify-features`. The installer and host-registration flows have substitute-host tests plus an explicit manual entry. The three skill guides mark their interactive LLM prompts explicitly as `judgment` blocks so automated runs never fake LLM checks.

| Feature | What you can do | Actors | Surfaces |
| --- | --- | --- | --- |
| [Choose and run a development playbook](task-playbooks.md) | Choose among 6 skills for interactive development tasks. | human, llm | skill |
| [Set up strict repository checks](strict-checks.md) | Choose among 12 skills for language and config checks, then replay a custom lint before adopting it. | human, llm | skill |
| [Verify changes and maintain project recipes](project-verification.md) | Choose among 8 skills for verification and upkeep. | human, llm | skill |
| [Pytest reminders](pytest-reminders.md) | Opt in and get a recipe suggestion for a shell call. | human, llm | hook |
| [Build tools](build-tools.md) | Install the plugin, isolate scratch files, wait for CPU capacity, reclaim stale temp directories, run feature proofs and statically audit tests. | human, llm | cli |
| [Sidecar build path](sidecar-build.md) | Initialize and auto-resolve a sidecar build directory and hook redirects for an unowned upstream repo. | human, llm | cli, hook |
| [Compare command help and just recipes with feature docs](feature-drift.md) | Report flags, subcommands and just recipes that feature docs omit or still name. | human, llm | cli |
