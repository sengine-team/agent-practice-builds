---
kind: guide
status: active
last_verified: 2026-11-29
---

# Install the Agentic Builds plugin

To clone the [Agentic Builds repository](https://github.com/sengine-team/agentic-builds),
authenticate Git with a GitHub account that has access to the private repository.
Run the install recipe from the checkout root.
You need `just` and your agent's CLI on `PATH`. The optional pytest reminder
also needs `python3` with Python 3.10 or later on the host's `PATH`.

Install `just` and the agent CLI in the environment where the agent will
run. For a WSL agent, run the install recipe from inside the same WSL
distribution. Check the [platform setup](manual.md#run-on-linux-macos-or-wsl)
for `just` installation and scratch settings.

## Choose your agent

Run one command for the agent you use.

| Agent | Command | What the recipe does |
| --- | --- | --- |
| Claude Code | `just install claude` | Installs `agentic-builds` from this checkout's marketplace. |
| Codex | `just install codex` | Registers this checkout as a marketplace, then adds `agentic-builds@agentic-builds-local`. |
| Grok | `just install grok` | Installs the local `plugin/` directory with `--trust`. |
| Antigravity | `just install agy` | Installs the local `plugin/` directory. |

The plugin contains an executable Python hook. Use your host's trust and
enablement controls if you want the reminder. The Grok install command
explicitly grants trust to this local plugin.

## Check the skill and reminder

1. Start a fresh session. Ask the agent to use the `agentic-builds`
   skill and check that it can find it.
2. To try the optional reminder, [annotate a pytest recipe](manual.md#point-agents-to-the-pytest-recipe)
   in a project with pytest installed. Ask the agent to run the following
   shell command from the justfile directory.

   ```sh
   pytest -k 'one or two' -v
   ```
3. Look for the suggestion to run the annotated `just` recipe with those
   arguments. In Antigravity, check the next model invocation in the same
   conversation.

If the install fails, check that you ran it from the Agentic Builds
checkout and that the named CLI is on `PATH`. If the skill loads but the
reminder stays quiet, check the host's hook controls and the
[annotation and command requirements](manual.md#point-agents-to-the-pytest-recipe).

For another agent, follow the [custom instructions](custom-instructions.md).
