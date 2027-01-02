---
name: upgrade-deps
description: Use when adding a just upgrade-deps recipe or previewing and safely upgrading locked dependencies and pinned tool versions (Python, TypeScript/JS, Rust, mise). Not for adding new third-party dependencies or linter setup (use setup-strict-checks).
---

# Upgrade dependencies safely

Expose a repeatable `just upgrade-deps` recipe (kept **outside `just check` and the full gate**) so contributors and agents can preview outdated packages, refresh lockfiles within constraints, and verify the repository before committing.

Load `setup-strict-checks` first for the shared justfile conventions (`set shell := ["sh", "-eu", "-c"]`, `set positional-arguments`, POSIX `sh` bodies, and failing when a required tool is missing).

## 1. Rules for every `upgrade-deps` recipe

- **Keep out of `check` and the full gate.** Upgrading dependencies mutates lockfiles and hits the network; it must never run automatically during normal verification.
- **Require a clean tree before mutating.** Before upgrading lockfiles, fail fast when tracked files have uncommitted edits (allow `--check` / preview mode on any tree).
- **Support `--check` (preview) vs upgrade.** Bare `just upgrade-deps` refreshes lockfiles within declared version ranges; `just upgrade-deps --check` lists outdated packages without writing files.
- **Keep major/breaking bumps opt-in.** Default to compatible lockfile upgrades (`uv lock --upgrade`, `cargo update`, `npm update`). Treat major version bumps across constraints as an explicit, separate step with changelog review.
- **One selected version.** Do not leave two versions of one dependency selected, except during a migration that names its end date.
- **Always verify with the full gate afterward.** After upgrading, inspect `git diff` on lockfiles/manifests and run the repository's full gate before committing. Never bundle dependency upgrades with unrelated feature or bugfix commits.
- **Fail when the tool is missing.** Follow `setup-strict-checks`: a missing `uv`, `npm`, `cargo`, or `mise` binary exits non-zero with an install message.

## 2. Recipe fragments by toolchain

Name per-toolchain recipes with the shared suffixes (`-py`, `-ts`, `-rs`, `-tools`) and compose them under a single `upgrade-deps` entry point:

```just
# Preview (--check) or upgrade locked dependencies across all toolchains (keep out of check).
upgrade-deps *args:
    just upgrade-deps-py "$@"
    just upgrade-deps-tools "$@"
```

### Python (`uv`)

```just
# Preview (--check) or upgrade locked Python dependencies (keep out of check; see upgrade-deps).
upgrade-deps-py *args:
    #!/bin/sh
    set -eu
    command -v uv >/dev/null || { echo "install uv" >&2; exit 1; }
    if [ "${1-}" = "--check" ]; then
        exec uv tree --outdated
    fi
    if [ -n "$(git status --porcelain -- pyproject.toml uv.lock)" ]; then
        echo "commit or stash pyproject.toml/uv.lock changes before upgrading" >&2
        exit 1
    fi
    uv lock --upgrade "$@"
    uv sync --locked
```

### TypeScript / JavaScript (`npm`, `pnpm`, or `bun`)

Match the package manager the repository already uses (`package-lock.json`, `pnpm-lock.yaml`, or `bun.lock`):

```just
# Preview (--check) or upgrade locked JS/TS dependencies (keep out of check; see upgrade-deps).
upgrade-deps-ts *args:
    #!/bin/sh
    set -eu
    command -v npm >/dev/null || { echo "install npm" >&2; exit 1; }
    if [ "${1-}" = "--check" ]; then
        npm outdated || true
        exit 0
    fi
    if [ -n "$(git status --porcelain -- package.json package-lock.json)" ]; then
        echo "commit or stash package.json/lockfile changes before upgrading" >&2
        exit 1
    fi
    npm update "$@"
```

### Rust (`cargo`)

```just
# Preview (--check) or upgrade Cargo.lock (keep out of check; see upgrade-deps).
upgrade-deps-rs *args:
    #!/bin/sh
    set -eu
    command -v cargo >/dev/null || { echo "install cargo" >&2; exit 1; }
    if [ "${1-}" = "--check" ]; then
        if command -v cargo-outdated >/dev/null; then
            exec cargo outdated --root-deps-only
        fi
        exec cargo update --dry-run
    fi
    if [ -n "$(git status --porcelain -- Cargo.toml Cargo.lock)" ]; then
        echo "commit or stash Cargo.toml/Cargo.lock changes before upgrading" >&2
        exit 1
    fi
    cargo update "$@"
```

### Pinned standalone tools (`mise.toml`)

```just
# Preview (--check) or upgrade tools pinned in mise.toml (keep out of check; see upgrade-deps).
upgrade-deps-tools *args:
    #!/bin/sh
    set -eu
    command -v mise >/dev/null || { echo "install mise" >&2; exit 1; }
    if [ "${1-}" = "--check" ]; then
        exec mise outdated --bump
    fi
    if [ -n "$(git status --porcelain -- mise.toml)" ]; then
        echo "commit or stash mise.toml changes before upgrading" >&2
        exit 1
    fi
    mise upgrade --bump "$@"
```

## 3. Standard upgrade workflow

1. Start from a clean branch (`git status -sb`).
2. Preview what will change: `just upgrade-deps --check`.
3. Run the upgrade: `just upgrade-deps` (or one toolchain such as `just upgrade-deps-py`).
4. Review the manifest and lockfile diff (`git diff`), checking for unexpected major bumps or removed packages.
5. Run the repository's full gate (and `just mutate-<lang>` if behavioral dependencies changed).
6. Commit the dependency upgrade on its own commit (for example `chore(deps): upgrade locked dependencies`).
