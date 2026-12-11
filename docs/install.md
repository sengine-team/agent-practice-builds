---
kind: guide
status: active
last_verified: 2026-12-11
---

# Install the Agent Practice Builds plugin

Install the plugin by cloning this repository and running one command for your agent host. The command registers the checkout with the host, so keep the checkout where it is afterwards. This page covers what you need first, the command for each host, how to check that it worked, and how to update or remove it.

## What you need first

The skill itself needs only Git and your agent's CLI. The other tools are for the optional parts.

| Tool | Needed for | Check with |
| --- | --- | --- |
| Git | Cloning | `git --version` |
| The agent CLI: `claude`, `codex`, `grok` or `agy` | Installing | `claude --version`, or the same for your CLI |
| A POSIX `sh` | Running `install.sh` on Linux, macOS or WSL | `command -v sh` |
| Python 3.10 or newer, named `python3` | The optional pytest reminder hook | `python3 --version` |
| `just` | Running recipes, in this checkout and in your projects | `just --version` |
| Linux with util-linux `flock` | The optional scratch scripts | `flock --version` |

The hook runs the executable named `python3`. On Windows, the `py` launcher alone does not satisfy this. The scratch scripts need a few more utilities and have been tested on Linux only. See [scratch storage](manual.md#put-temporary-build-files-on-a-scratch-disk) for the full list and for macOS and WSL.

### Install just

On macOS with Homebrew, run `brew install just`. On Linux or inside WSL, use your distribution's package from [just's package list](https://just.systems/man/en/packages.html). If you use mise and prefer not to install just globally, prefix each command with a pinned version instead. Run these from the checkout after cloning:

```sh
mise exec just@1.59.0 -- just --list
mise exec just@1.59.0 -- just install codex
```

To install mise itself, follow the [mise getting started guide](https://mise.jdx.dev/getting-started.html).

## Clone the repository

The repository is private. Authenticate Git with a GitHub account that has access to it, then run this in the same environment as your agent. For a WSL agent, clone inside its WSL distribution.

```sh
git clone https://github.com/sengine-team/agent-practice-builds.git
cd agent-practice-builds
```

## Install directly without mise or just

On Linux, macOS or WSL, run the installer from the checkout with your host's name:

```sh
sh ./install.sh codex
```

Replace `codex` with `claude`, `grok` or `agy`. If you have just, `just install codex` runs the same script. The installer stops with exit status 127 if the named CLI is not on your PATH. Run it with no argument, or with `--help`, to see its usage:

```text
Usage: sh install.sh {claude|codex|grok|agy}
```

Each host gets a different command. All of them use the absolute path of this checkout.

| Host | `install.sh` runs | What changes |
| --- | --- | --- |
| Claude Code | `claude plugin install agent-practice-builds --marketplace <checkout>` | Adds the checkout as the marketplace `agent-practice-builds-local` in your user settings, then installs the plugin at user scope. |
| Codex | `codex plugin marketplace add <checkout>`, then `codex plugin add agent-practice-builds@agent-practice-builds-local` | Adds the checkout as the marketplace `agent-practice-builds-local` in Codex's configuration, then installs the plugin from it. |
| Grok | `grok plugin install <checkout>/plugin --trust` | Installs the local `plugin/` directory and trusts it without a confirmation prompt. |
| Antigravity | `agy plugin install <checkout>/plugin` | Installs the local `plugin/` directory. |

For Codex, `install.sh` then runs `agent-ops trust-codex-hooks --plugin agent-practice-builds@agent-practice-builds-local` so new sessions do not stop at "Hooks need review"; if `agent-ops` is missing or too old for `--plugin`, it prints one warning and continues, and if the trust command fails, the install fails.

Start a fresh agent session after installing. The plugin contains an executable Python hook. Choosing `grok` trusts it. For the other hosts, use the host's own hook trust and enablement controls if you want the reminder.

### Install on native Windows

`install.sh` needs a POSIX shell, so a native Windows agent uses its CLI directly. Open PowerShell in the checkout root and run only the commands for your host, in order:

| Host | Commands in order |
| --- | --- |
| Claude Code | `claude plugin marketplace add ./` then `claude plugin install agent-practice-builds@agent-practice-builds-local` |
| Codex | `codex plugin marketplace add ./` then `codex plugin add agent-practice-builds@agent-practice-builds-local` |
| Grok | `grok plugin install ./plugin --trust` |
| Antigravity | `agy plugin install ./plugin` |

These commands also work on Linux, macOS or WSL from the checkout root. For the reminder on Windows, install Python so that `python3` runs in the agent's environment. The recipes in this repository's justfile run under `sh`, and the scratch scripts are Linux-only.

## Check that the plugin loaded

1. **Find the plugin in the host's list.** Run the list command for your host and look for `agent-practice-builds` with version `0.1.12` or later.

   | Host | Command | Look for |
   | --- | --- | --- |
   | Claude Code | `claude plugin list` | `agent-practice-builds@agent-practice-builds-local`, `Status: ✔ enabled` |
   | Codex | `codex plugin list` | `agent-practice-builds@agent-practice-builds-local  installed, enabled` |
   | Grok | `grok plugin list` | `agent-practice-builds [local: <checkout>/plugin]` |
   | Antigravity | `agy plugin list` | `agent-practice-builds (enabled, 0.1.12)` and `Components: 20 skills, 1 hook` |

2. **Check the skill.** In a fresh session, ask: **“Use the agent-practice-builds skill. What does it cover?”** The agent should load the skill and describe handing off repository verification, setting up build and test recipes, and the pytest reminder.
3. **Check the reminder, if you want it.** In a project with pytest installed, [annotate the pytest recipe](manual.md#point-agents-to-the-pytest-recipe). Then ask the agent to run `pytest -k 'one or two' -v` from the justfile directory. The agent should see a note ending in `just test -k 'one or two' -v`, using your recipe's name. In Antigravity the note arrives on the next model call in the same conversation.

The [quickstart](quickstart.md#annotate-the-pytest-recipe-to-get-reminders) shows how to test the hook by hand, without an agent.

## Fix a failed install or a quiet reminder

- **The installer prints `Install the <host> CLI and make it available on PATH.`** The named CLI is not on PATH in this shell. Install it, or open the shell your agent uses.
- **The installer prints its usage line.** The host name was missing or misspelled. Use exactly one of `claude`, `codex`, `grok` or `agy`.
- **The install stopped partway.** For Codex, the marketplace can be added even if the plugin install then fails. Run the [uninstall commands](#uninstall-the-plugin) for your host, ignore errors about entries that do not exist, and run the installer again.
- **The skill loads but the reminder stays quiet.** First [test the hook by hand](quickstart.md#annotate-the-pytest-recipe-to-get-reminders). If it answers there, the host is not running it. Check that `python3 --version` reports 3.10 or newer in the agent's environment. Also check the host's own settings for plugin hooks. In Antigravity, `agy plugin list` should show `1 hook` for the plugin. Then check the [annotation and command requirements](manual.md#point-agents-to-the-pytest-recipe).

## Update the plugin

Pull the new version into the same checkout, then refresh your host's copy:

```sh
git pull
```

| Host | Commands |
| --- | --- |
| Claude Code | `claude plugin marketplace update agent-practice-builds-local` then `claude plugin update agent-practice-builds@agent-practice-builds-local` |
| Codex | `codex plugin remove agent-practice-builds@agent-practice-builds-local` then `codex plugin add agent-practice-builds@agent-practice-builds-local` |
| Grok | `grok plugin update agent-practice-builds` |
| Antigravity | `agy plugin uninstall agent-practice-builds` then `sh ./install.sh agy`, or `agy plugin install ./plugin` on native Windows |

Start a fresh session and run the host's list command again. If the version has not changed, uninstall as below and install again.

### Move from the earlier agentic-builds name

Before its rename, the plugin was called `agentic-builds` and its marketplace `agentic-builds-local`. If you installed it under those names, remove them first, then install from this checkout as above.

| Host | Commands to remove the old names |
| --- | --- |
| Claude Code | `claude plugin uninstall agentic-builds@agentic-builds-local` then `claude plugin marketplace remove agentic-builds-local` |
| Codex | `codex plugin remove agentic-builds@agentic-builds-local` then `codex plugin marketplace remove agentic-builds-local` |
| Grok | `grok plugin uninstall agentic-builds` |
| Antigravity | `agy plugin uninstall agentic-builds` |

Run the host's list command and check that `agentic-builds` no longer appears. Then update each annotated justfile to use `# agent-practice-builds: pytest`.

Hosts and project checkouts can update at different times. An old hook reads `# agentic-builds: pytest`, and the current hook reads `# agent-practice-builds: pytest`. A mismatched pair gives no suggestion, but the recipe still works. During the transition, run the annotated recipe by name. After both are updated, check in a fresh session that a direct pytest call from the justfile directory suggests the recipe.

## Uninstall the plugin

Run the commands for your host. Removing the marketplace entry is only needed for Claude Code and Codex.

| Host | Commands |
| --- | --- |
| Claude Code | `claude plugin uninstall agent-practice-builds@agent-practice-builds-local` then `claude plugin marketplace remove agent-practice-builds-local` |
| Codex | `codex plugin remove agent-practice-builds@agent-practice-builds-local` then `codex plugin marketplace remove agent-practice-builds-local` |
| Grok | `grok plugin uninstall agent-practice-builds` |
| Antigravity | `agy plugin uninstall agent-practice-builds` |

Run the host's list command and check that `agent-practice-builds` no longer appears. You can then delete the checkout. Recipes and `# agent-practice-builds: pytest` comments in your projects keep working without the plugin. Without the hook, the comment has no effect.

For an agent host that has no plugin support, use the [custom instructions](custom-instructions.md).
