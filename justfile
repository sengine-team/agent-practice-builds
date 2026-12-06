# Run just to list the recipes. Run just ci for the full gate.
set shell := ["sh", "-eu", "-c"]
set dotenv-filename := ".env.just"
set positional-arguments

# List available recipes.
default:
    @just --list --unsorted

# Install this checkout for one agent (claude, codex, grok, or agy).
install agent:
    @sh ./install.sh "$1"

# Exercise the plugin hook with each host's event format. Pass unittest names to select tests.
test *args:
    #!/bin/sh
    set -eu
    if [ "$#" -eq 0 ]; then set -- discover -s tests; fi
    exec scripts/with-build-scratch python3 -B -m unittest "$@"

# Check POSIX shell formatting and static diagnostics.
lint:
    shfmt -ln posix -d install.sh scripts/clean-build-scratch scripts/copy-build-scratch-env scripts/with-build-scratch
    shellcheck -s sh install.sh scripts/clean-build-scratch scripts/copy-build-scratch-env scripts/with-build-scratch

# Check indexed documentation.
docs:
    agent-practice-docs check --strict

# Compare the current code against the Agent Practice Sprawl baseline.
agent-practice-sprawl *ARGS:
    @agent-practice-sprawl check --no-update "$@"

# Run lint, tests and both repository checks.
check: lint test docs agent-practice-sprawl

# Full local and CI gate.
ci: check

# Reclaim completed test runs on the configured scratch disk.
clean:
    @scripts/clean-build-scratch agent-practice-builds

# Copy .env.just into each new git worktree of this checkout (idempotent).
install-worktree-hook:
    #!/bin/sh
    set -eu
    cmd='m=$(git worktree list --porcelain | sed -n "1s/^worktree //p"); f="$m/scripts/copy-build-scratch-env"; test ! -f "$f" || sh "$f"'
    git config --local hook.build-scratch-env.command "$cmd"
    git config --local --replace-all hook.build-scratch-env.event post-checkout
