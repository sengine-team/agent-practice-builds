---
kind: guide
status: active
last_verified: 2026-11-29
---

# Install the Agent Practice Builds plugin

To clone the [Agent Practice Builds repository](https://github.com/sengine-team/agent-practice-builds),
authenticate Git with a GitHub account that has access to the private repository.
Install Git and the CLI for the agent you use, then open a terminal in the same
environment as that agent. Clone once and keep the checkout available to the
local marketplace.

```sh
git clone https://github.com/sengine-team/agent-practice-builds.git
cd agent-practice-builds
```

## Install directly without mise or just

On macOS, Linux, or WSL, install the plugin for your agent from the checkout:

```sh
sh ./install.sh codex
```

Replace `codex` with `claude`, `grok`, or `agy` as needed. The installer
uses the agent CLI already on your PATH. Choosing `grok` grants trust to
the local plugin. After installation, start a fresh agent session.

If you already use Builds, replace its previous plugin registration with
the canonical entry for your host below. Point the registration to the new
checkout and remove the previous marketplace entry if your host has one.
Update annotated justfiles to use `# agent-practice-builds: pytest`.

Hosts and project checkouts can update at different times. An old hook reads
`# agentic-builds: pytest`. The current hook reads
`# agent-practice-builds: pytest`. A mixed pair gives no suggestion. During
the transition, run the annotated recipe by name and keep its existing test
command. In a fresh session after both updates, issue a direct pytest call
from the justfile directory and check that the suggestion names that recipe.

The equivalent CLI commands work from the checkout root and bypass the shell recipes.
For a native Windows agent, use PowerShell. For a WSL agent, clone and
install inside its WSL distribution. Run only the commands for your host.

| Agent | Commands in order |
| --- | --- |
| Claude Code | `claude plugin marketplace add ./` then `claude plugin install agent-practice-builds@agent-practice-builds-local` |
| Codex | `codex plugin marketplace add ./` then `codex plugin add agent-practice-builds@agent-practice-builds-local` |
| Grok | `grok plugin install ./plugin --trust` |
| Antigravity | `agy plugin install ./plugin` |

The skill works without Python. To enable the optional reminder, run
`python3 --version` in the agent's environment and check for Python 3.10
or newer. The hook invokes the executable named `python3`. On Windows,
having only the `py` launcher does not satisfy that requirement.

## Run recipes with mise

Use the recipes from a Linux, macOS, or WSL shell. On macOS with Homebrew,
run `brew install mise`. On Linux or inside WSL, install mise for your user:

```sh
installer=$(mktemp)
curl -fsSL https://mise.run -o "$installer" && sh "$installer"
rm "$installer"
export PATH="$HOME/.local/bin:$PATH"
```

From the checkout, run the following commands. Replace `codex` with your
agent from the table below. The explicit tool version works without changing
your shell startup files or selecting a global version.

```sh
mise --version
mise exec just@1.59.0 -- just --list
mise exec just@1.59.0 -- just install codex
```

For persistent shell setup, follow the [mise getting started guide](https://mise.jdx.dev/getting-started.html).

## Run recipes without mise

On macOS, run `brew install just`. On Linux or inside WSL, install the
`just` package using [the instructions for your distribution](https://just.systems/man/en/packages.html).
Check `just --version`, then use the table below. Leave `BUILD_SCRATCH_ROOT`
unset for ordinary installs. See the [manual](manual.md) for optional Linux scratch storage.

## Choose your agent

Run one command for the agent you use.

| Agent | Command | What the recipe does |
| --- | --- | --- |
| Claude Code | `just install claude` | Installs `agent-practice-builds` from this checkout's marketplace. |
| Codex | `just install codex` | Registers this checkout as a marketplace, then adds `agent-practice-builds@agent-practice-builds-local`. |
| Grok | `just install grok` | Installs the local `plugin/` directory with `--trust`. |
| Antigravity | `just install agy` | Installs the local `plugin/` directory. |

The plugin contains an executable Python hook. Use your host's trust and
enablement controls if you want the reminder. The Grok install command
explicitly grants trust to this local plugin.

## Check the skill and reminder

1. Start a fresh session. Ask the agent to use the `agent-practice-builds`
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

If the install fails, check that you ran it from the Agent Practice Builds
checkout and that the named CLI is on `PATH`. If the skill loads but the
reminder stays quiet, check the host's hook controls and the
[annotation and command requirements](manual.md#point-agents-to-the-pytest-recipe).

For another agent, follow the [custom instructions](custom-instructions.md).
