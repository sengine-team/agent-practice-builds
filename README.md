---
kind: guide
status: active
last_verified: 2026-11-29
---

# Agentic Builds

Agentic Builds helps you give contributors, CI, and coding agents the same
`just` commands for builds, tests, installation, and cleanup. The skill guides
you through wrapping a project's existing tools. The optional pytest reminder
points agents to the project's test recipe.

- [Manual](docs/manual.md) walks through adopting recipes, setting up scratch
  space, and checking cleanup.
- [Platform setup](docs/manual.md#run-on-linux-macos-or-wsl) covers Linux,
  macOS, and WSL 2.
- [Installation](docs/install.md) covers Windows, macOS, and Linux, with direct CLI commands
  and optional setup using mise or just.
- [Custom agent instructions](docs/custom-instructions.md) are ready to copy
  into another agent's project instructions.
- [Skill](plugin/skills/agentic-builds/SKILL.md) contains the checklist that
  supported agents load.

Contributors only need `just` and the project's build and test tools to run
the recipes. For this repository, run `just test` to exercise the hook with all
four host event formats. Run `just ci` or `just check` for the full gate, which
also requires the `docgraph` command from DocGraph and the `sprawl` command
from Agentic Sprawl v0.1.0 on `PATH`. See the [repository instructions](AGENTS.md)
before changing indexed docs.

Agentic Builds is licensed under the [Apache License 2.0](LICENSE).
See [NOTICE](NOTICE) for attribution.
