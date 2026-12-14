---
kind: process
status: active
last_verified: 2026-12-12
---

# Agent Practice Builds features

Choose a feature by the task you want to perform. Run `just verify-features` for automated fenced proof blocks, and see the [project verification skill](../../.agents/skills/verify-app/SKILL.md) for manual and judgment flows.

## Coverage

The feature docs cover 26 shipped skills, the optional shell hook, and the four-host installer.
They also cover the six build helpers, including sidecar builds, plus custom-lint replay, the feature proof runner, the drift checker, the static test auditor, and install verification.

Run automated proofs with `just verify-features`. The installer and host-registration flows have substitute-host tests and a manual entry.
The live install flow requires a manual check. Interactive LLM prompts are marked as judgment checks.

| Feature | What you can do | Actors | Surfaces |
| --- | --- | --- | --- |
| [Choose and run a development playbook](task-playbooks.md) | Choose among 6 skills for interactive development tasks. | human, llm | skill |
| [Set up strict repository checks](strict-checks.md) | Choose among 12 skills for language and config checks, then replay a custom lint before adopting it. | human, llm | skill |
| [Verify changes and maintain project recipes](project-verification.md) | Choose among 8 skills for verification and upkeep. | human, llm | skill |
| [Pytest reminders](pytest-reminders.md) | Opt in and get a recipe suggestion for a shell call. | human, llm | hook |
| [Build tools](build-tools.md) | Install the plugin, isolate scratch files, wait for CPU capacity, reclaim stale temp directories, run feature proofs and statically audit tests. | human, llm | cli |
| [Sidecar build path](sidecar-build.md) | Initialize and auto-resolve a sidecar build directory and hook redirects for an unowned upstream repo. | human, llm | cli, hook |
| [Compare command help and just recipes with feature docs](feature-drift.md) | Report flags, subcommands and just recipes that feature docs omit or still name. | human, llm | cli |
| [Record and verify installation receipts](verification-receipt.md) | Record commands and artifacts and check whether changes have isolated install evidence. | human, llm | cli |
| [Find runtime paths that point into Git worktrees](check-live-links.md) | Scan a scratch install or audit the current home. | human, llm | cli |
| [Verify an isolated install before installing live](live-install-verification.md) | Test the installed copy, install with approval and capture live evidence. | human, llm | skill |
