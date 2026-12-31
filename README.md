---
kind: guide
status: active
last_verified: 2026-12-12
---

# Agent Practice Builds

Agent Practice Builds helps coding agents, contributors and CI run the same commands to verify a project. It is a plugin for Claude Code, Codex, Grok and Antigravity. It gives the agent skills for finding a project's existing checks, adding strict language-specific linters and typecheckers to new or existing repositories, putting them behind `just` recipes such as `just test` and `just ci`, and recording which checks passed.

The recipe keeps the project's real command, with its tools, arguments and environment. This matters because a bare `pytest` can pass while skipping setup that CI relies on. Anyone with `just` and the project's tools can run the recipes, with or without the plugin.

An optional hook adds a reminder and guards raw test or build runners. When an agent runs a plain pytest command such as `pytest -k 'one or two' -v`, the hook suggests the project's annotated recipe instead, here `just test -k 'one or two' -v`. For unowned upstream repositories with no local justfile, the hook and CLI tools auto-resolve a companion [sidecar build directory](docs/features/sidecar-build.md) and redirect cleanly to `just --justfile <sidecar>/justfile ...` while keeping upstream `git status` empty.

## Get started in three steps

1. **Install the plugin.** Clone this repository. From the checkout on Linux, macOS or WSL, run `./install.sh --host codex`. Use `claude`, `grok` or `agy` for Claude Code, Grok or Antigravity. Then start a fresh agent session. The [installation guide](docs/install.md) covers prerequisites, native Windows, checking that the skill loaded, updating and uninstalling.
2. **Ask the agent to find your checks.** Open your own project and ask: **“Use Agent Practice Builds to find the checks CI runs. Show me how to run one focused test and how to verify the whole change.”** If a check has no recipe yet, ask the agent to wrap the existing command in one.
3. **Run the commands it found.** For example, run `just test -k 'one or two' -v` for one focused selection and `just check` for the full gate. To turn on the pytest reminder, add one comment line to the test recipe.

The [quickstart](docs/quickstart.md) walks through these steps in a small project, with the output you should see.

## Find the rest of the documentation

- [Installation](docs/install.md): prerequisites, install commands for each host, how to check the skill and hook loaded, update and uninstall.
- [Feature map](docs/features/README.md) lists the shipped skills, hook and build tools.
- [Sidecar build path](docs/features/sidecar-build.md): initialize and resolve a sidecar build directory (`init-sidecar`) for unowned upstream checkouts without dirtying Git status.
- [Quickstart](docs/quickstart.md): a ten-minute walkthrough from an empty project to recipes, the reminder and scratch cleanup.
- [Manual](docs/manual.md): how to wrap existing commands, hand verification to an implementer, put temporary files on a scratch disk and annotate the pytest recipe.
- [Recipe examples by toolchain](plugin/skills/agent-practice-builds/references/recipes.md): Python, Node, Rust, CMake, shell, QML, Lua and mixed repositories.
- [Strict checks](docs/manual.md#add-strict-linters-and-typecheckers): the `setup-strict-checks` skill, eleven language and config skills, `mutation-testing`, `fuzz-testing`, `property-ui-testing`, `test-audit`, `test-cleanup`, `local-code-review`, `upgrade-deps`, the runtime verification and feature-map skills (`create-verification-skill`, `migrate-features`), and the four interactive playbooks (`route-task`, `bug-fix`, `investigate`, `kill-comments`; performance playbooks live in `agent-practice-perf`).
  `strict-python-checks` covers Ruff and basedpyright. `strict-typescript-checks` covers TypeScript and ESLint. `strict-js-checks` covers standalone vanilla JavaScript. `strict-html-checks` covers HTML5, XHTML5 and EPUB. `strict-css-checks` covers web, EPUB and print CSS. `strict-cpp-checks` covers Clang 23, clang-tidy and sanitizers. `strict-rust-checks` covers Clippy and rustfmt. `strict-shell-checks` covers ShellCheck and shfmt. `strict-qml-checks` covers Qt 6 `qmllint`. `strict-lua-checks` covers the Lua linters and typecheckers. `strict-config-checks` covers justfiles, GitHub Actions, Markdown, YAML, TOML and Dockerfiles.
  `mutation-testing` covers diff-scoped mutation testing when writing or changing tests. `fuzz-testing` covers bounded `just fuzz` recipes for parsers, decoders, CLIs, MCP/stdio servers, OpenAPI, GraphQL, and gRPC APIs, and unsafe boundaries. That recipe stays outside `just check` and `just test`. Minimized crash seeds are committed and replayed in `just test`. `property-ui-testing` covers bounded random valid UI action sequences on web, desktop, and terminal UIs, including TUI PTY runs and desktop accessibility checks, that shrink to a committed replay test. `just test-ui-properties` stays outside `just check` and `just test`. `just test` replays the committed sequence. `test-audit` runs a read-only 4-phase test ROI audit (timing capture, static quality and speed-hazard checks, Pareto mutation probe, and Q1–Q4 triage table). `test-cleanup` covers splitting grab-bag test files and checking that retained tests still catch the sampled faults. `local-code-review` covers repo-aware pre-PR code review with base-branch rule pinning and bounded incremental re-review. `upgrade-deps` covers safe on-demand `just upgrade-deps` recipes for lockfiles and pinned tools. `route-task` routes everyday single-session work into `bug-fix`, `investigate`, `perf-analysis`/`perf-hillclimb` (in `agent-practice-perf`), `kill-comments`, `test-audit`, `test-cleanup`, feature, refactor, or `start-project-run` with a runtime proof gate.
- [Instructions for other agents](docs/custom-instructions.md): a copyable block for an agent host without a plugin.
- [Architecture](docs/architecture.md): how the skills, hook, installer and scratch scripts fit together.

## How it fits with other Agent Practices

You can adopt Builds on its own. Its skill picks up checks that a repository already declares, including those from the projects below, and lists them when [handing verification to an implementer](docs/manual.md#hand-verification-to-an-implementer).

| Project | Where it fits |
| --- | --- |
| [Agent Practice Docs](https://github.com/sengine-team/agent-practice-docs) | Checks indexed documentation. In this checkout, `just docs` runs `agent-practice-docs check --strict` as part of `just ci`. |
| [Agent Practice Sprawl](https://github.com/sengine-team/agent-practice-sprawl) | Checks code structure against a baseline. In this checkout, `just agent-practice-sprawl` runs `agent-practice-sprawl check --no-update` in enforce mode. |
| [Agent Practice Architecture](https://github.com/sengine-team/agent-practice-architecture) | Provides design and verification skills. Its own justfile demonstrates the Builds integration by annotating its pytest recipe for focused tests. |
| [Agent Practice Writing Code](https://github.com/sengine-team/agent-practice-writing-code) | Supplies language-specific implementation and checking practices. Builds can expose a project's resulting lint and test commands through recipes. |
| [Agent Practice Diagramming](https://github.com/sengine-team/agent-practice-diagramming) | Supplies diagramming skills independently. The Builds installer and checks have no diagramming dependency. |

## Work on Agent Practice Builds

Run `just test` to test the hook against all four host event formats. For the full gate, run `mise install` once to get the pinned shfmt, ShellCheck, taplo, markdownlint-cli2 and yamllint from [mise.toml](mise.toml), put `uv`, `agent-practice-docs` and `agent-practice-sprawl` on your PATH, and run `just ci`. The companion repositories above provide the last two. uv installs Ruff, basedpyright, pytest and mutmut (for optional `just mutate-py`) from [uv.lock](uv.lock) on first use, and the tests need `python3` 3.12 or newer. In a new clone or worktree, run `mise trust` first, because mise ignores an untrusted `mise.toml`. Read the [repository instructions](AGENTS.md) before editing indexed docs.

Agent Practice Builds uses the [Apache License 2.0](LICENSE). See [NOTICE](NOTICE) and [third-party notices](THIRD-PARTY-NOTICES) for attribution.
