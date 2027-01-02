---
name: strict-shell-checks
description: Use when configuring or auditing ShellCheck and shfmt check recipes for POSIX sh, Bash, or Bats scripts in a repository justfile. Not for writing or editing shell scripts under an existing gate (use writing-bash or writing-posix-shell).
---

# Strict shell checks

Run ShellCheck and shfmt over every tracked shell script, found by extension or shebang. Load `setup-strict-checks` first for the shared justfile conventions.

## Tools and versions

- `shellcheck` for lint. These recipes were tested with 0.11.0, which supports `--shell=bats`.
- `shfmt` for formatting. These recipes were tested with 3.14.1. `shfmt -f` also finds shell files, and the recipes use it to build the file list.

Both are standalone binaries. Pin them in `mise.toml` as the router's tool pinning section shows.

## Configuration

Both tools infer each file's dialect, so most scripts need no flags.

- **ShellCheck** reads the shebang (`#!/bin/sh`, `#!/usr/bin/env bash`, `#!/usr/bin/env bats`). A file with no shebang fails with SC2148. Add a shebang, or a `# shellcheck shell=sh` directive at the top of a sourced library.
- **shfmt** reads the shebang, then the extension. It falls back to Bash, so a `.sh` file with no shebang is parsed as Bash and Bash syntax passes. Add a shebang to POSIX files, or pass `-ln posix` to force the dialect.
- Pass `shellcheck -s <dialect>` only to force a dialect the file does not declare. `-s sh`, `-s bash`, and `-s bats` all work.
- Add `-x` to `shellcheck` when scripts `source` other files, so it follows them. Put repository-wide ShellCheck options in `.shellcheckrc`.
- shfmt reads indentation and other style settings from `.editorconfig` when no style flags are passed. Keep them there, not in the recipe.

## Existing repositories

1. Run `just lint-sh` and `just format-check-sh` once and count findings.
2. Fix quoting, word splitting, and unchecked exit statuses rather than disabling checks. A remaining `# shellcheck disable=SCxxxx` goes on the single line it covers, with a reason comment.
3. Apply `just format-sh` in its own commit, so formatting stays apart from logic changes.
4. Leave vendored scripts out with a pathspec, such as `git ls-files -z -- . ':!:vendor/'`.

## justfile recipes

`git ls-files -z | xargs -0 -r shfmt -f` keeps only tracked files that are shell scripts by extension or shebang, including extensionless scripts. The `-r` stops shfmt from walking the directory when nothing is tracked. Each check recipe fails when the list is empty or a tool is missing.

The `IFS` and `set -f` lines split the list on newlines only, so paths with spaces stay intact.

```just
# Lint tracked shell scripts, found by extension or shebang.
lint-sh:
    #!/bin/sh
    set -euf
    for t in shfmt shellcheck; do
        command -v "$t" >/dev/null || { echo "install $t" >&2; exit 1; }
    done
    IFS='
    '
    set -- $(git ls-files -z | xargs -0 -r shfmt -f)
    [ "$#" -gt 0 ] || { echo "lint-sh: no tracked shell scripts" >&2; exit 1; }
    shellcheck "$@"

# Check formatting of tracked shell scripts without writing.
format-check-sh:
    #!/bin/sh
    set -euf
    command -v shfmt >/dev/null || { echo "install shfmt" >&2; exit 1; }
    IFS='
    '
    set -- $(git ls-files -z | xargs -0 -r shfmt -f)
    [ "$#" -gt 0 ] || { echo "format-check-sh: no tracked shell scripts" >&2; exit 1; }
    shfmt -d "$@"

# Rewrite tracked shell scripts in place.
format-sh:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git ls-files -z | xargs -0 -r shfmt -f)
    [ "$#" -gt 0 ] || { echo "format-sh: no tracked shell scripts" >&2; exit 1; }
    shfmt -w "$@"
```

A shell-only repository may name these `lint`, `format-check`, and `format`. The router shows how to compose suffixed recipes into `check` and `ci`. For Bats tests, add a `test` recipe that runs `bats`, as in the [shell recipe example](../agent-practice-builds/references/recipes.md#shell-projects-with-shellcheck-shfmt-and-bats).

## Verify the gate fails

1. Run `just lint-sh format-check-sh` and confirm it exits 0.
2. Add `echo $1` to a script. Confirm `just lint-sh` reports SC2086 and exits non-zero, then revert.
3. Add `arr=(a b)` to a `#!/bin/sh` script. Confirm `just lint-sh` reports SC3030, then revert.
4. Write `if true;then` on one line. Confirm `just format-check-sh` exits non-zero, then revert.
5. Run `just lint-sh` with shfmt removed from `PATH` and confirm it prints `install shfmt` and fails.
6. Run the full gate and confirm it exits 0.
