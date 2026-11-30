# Run just to list the recipes. Run just ci for the full gate.
set shell := ["sh", "-eu", "-c"]
set dotenv-filename := ".env.just"
set positional-arguments

# List available recipes.
default:
    @just --list --unsorted

# Install this checkout for one agent (claude, codex, grok, or agy).
install agent:
    #!/bin/sh
    set -eu
    case "$1" in
        claude) claude plugin install agentic-builds --marketplace "$PWD" ;;
        codex)
            codex plugin marketplace add "$PWD"
            codex plugin add agentic-builds@agentic-builds-local
            ;;
        agy) agy plugin install "$PWD/plugin" ;;
        grok) grok plugin install "$PWD/plugin" --trust ;;
        *) echo 'Usage: just install {claude|codex|grok|agy}' >&2; exit 2 ;;
    esac

# Exercise the plugin hook with each host's event format.
test:
    @scripts/with-build-scratch python3 -B -m unittest discover -s tests

# Check indexed documentation.
docs:
    docgraph check --strict

# Compare the current code against the Sprawl baseline.
sprawl *ARGS:
    @sprawl check --no-update "$@"

# Run tests and both repository checks.
check: test docs sprawl

# Full local and CI gate.
ci: check

# Reclaim completed test runs on the configured scratch disk.
clean:
    @scripts/clean-build-scratch agentic-builds
