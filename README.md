---
kind: guide
status: active
last_verified: 2026-11-30
---

# Agentic Builds

Give contributors, CI, and coding agents one place to find the commands that actually verify your project. CI may use a wrapper to set up its Python environment. A bare `pytest` can pass while skipping that setup. Agentic Builds helps you put the working command behind a recipe such as `just test`. Everyone can run it, and the recipe preserves the project's tools, arguments, and environment.

The plugin gives an agent a skill for finding existing checks, writing recipes where needed, and recording which checks passed. An optional hook recognizes simple pytest calls and suggests the project's annotated recipe. For example, an agent running `pytest -k 'one or two' -v` can get a reminder to use `just test -k 'one or two' -v`. The agent decides whether to run it.

## Try it in your project

1. Clone Agentic Builds. From the checkout on macOS, Linux, or WSL, run `sh ./install.sh codex`. Substitute `claude`, `grok`, or `agy` for another host. On native Windows, use the [PowerShell commands](docs/install.md#install-directly-without-mise-or-just). The [installation guide](docs/install.md) also covers mise and checking that the skill loaded.
2. Open your own project in a fresh agent session and ask: **“Use Agentic Builds to find the checks CI runs. Show me how to run one focused test and how to verify the whole change.”** If a recipe is missing, ask the agent to wrap the existing command. See [how to adopt recipes](docs/manual.md#wrap-the-projects-existing-commands) and [examples by toolchain](plugin/skills/agentic-builds/references/recipes.md).
3. Run the commands the agent found. Contributors can use the recipes with just and the project's tools. To turn on pytest suggestions, [annotate your test recipe](docs/manual.md#point-agents-to-the-pytest-recipe). For a different agent host, use the [copyable project instructions](docs/custom-instructions.md).

## How it fits with the other Agentic projects

You can adopt Builds on its own. Its skill picks up checks that your repository already declares and includes them when [handing verification to an implementer](docs/manual.md#hand-verification-to-an-implementer).

| Project | Where it fits |
| --- | --- |
| [Agentic Docs](https://github.com/sengine-team/agentic-docs) | Checks indexed documentation. In this checkout, `just docs` runs `agentic-docs check --strict` as part of `just ci`. |
| [Agentic Sprawl](https://github.com/sengine-team/agentic-sprawl) | Checks code structure against a baseline. This checkout runs its `sprawl` command through `just sprawl` in the full check, with findings in observe mode. |
| [Agentic Architecture](https://github.com/sengine-team/agentic-architecture) | Provides design and verification skills. Its own justfile demonstrates the Builds integration by annotating its pytest recipe for focused tests. |
| [Agentic Writing Code](https://github.com/sengine-team/agentic-writing-code) | Supplies language-specific implementation and checking practices. Builds can expose a project's resulting lint and test commands through recipes. |
| [Agentic Diagramming](https://github.com/sengine-team/agentic-diagramming) | Supplies diagramming skills independently. The Builds installer and checks have no diagramming dependency. |

## Work on Agentic Builds

Run `just test` for the hook tests across all four host event formats. Run `just ci` or `just check` for the full check, including Agentic Docs 0.14 or later and the `sprawl` CLI from Agentic Sprawl v0.1.0. See the [repository instructions](AGENTS.md) before editing indexed docs.

For disk-heavy projects, the manual covers [optional Linux scratch storage](docs/manual.md#put-temporary-build-files-on-a-scratch-disk) and [how to verify cleanup](docs/manual.md#verify-what-cleanup-removes).

Agentic Builds uses the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) and [third-party notices](THIRD-PARTY-NOTICES) for attribution.
