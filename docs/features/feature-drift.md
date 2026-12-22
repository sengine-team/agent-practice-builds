---
kind: feature
status: draft
last_verified: 2026-12-11
actors: [human, llm]
surfaces: [cli]
source_paths:
  - scripts/feature_drift*.py
  - justfile
---

# Compare command help and just recipes with feature docs

## Agent Index

- **Kind:** feature
- **Status:** draft
- **Read when:** Checking that feature docs still name the public commands and recipes.

## Sub-features

- `feat.feature-drift` (`human` / `cli`) Report flags, subcommands and just recipes that feature docs omit or still name after removal.

## How to get to it

The checker compares one repository's command help and just recipes with the Markdown files in `docs/features/`.
Run it from this checkout with `just feature-drift` and the repository path. The same program is `python3 scripts/feature_drift.py`.
Pass `--command` once for each program to read. The checker splits that value on shell quoting, runs those arguments in the repository you pass, and appends `--help`. It does not invoke a shell.
When you omit `--command` and the repository contains `./install.sh`, that script is the only command. A repository with no `./install.sh` and no `--command` is checked for just recipes only.

## Driving it

- Run `just feature-drift .` in this checkout. Each finding is one line: `undocumented` or `removed`, then `flag`, `subcommand`, or `recipe`, then the name. A flag or subcommand line ends with the command in parentheses. An empty result writes nothing and exits 0. `just feature-drift --strict .` prints the same lines and exits 1 when any finding exists.
- A flag from `--help` is undocumented when that exact flag never appears in `docs/features/`. A flag is removed only when one line names both the command and the flag, and that command's help does not list the flag. A flag on a line that does not name the command is not removed.
- A subcommand comes from a `Commands:` or `Subcommands:` list, and from a `{add,remove}` group on a usage line. A group inside brackets, such as `[--host {auto,all}]`, is a set of option choices, not a list of subcommands. A subcommand is claimed only when the command token is immediately followed by that name, as in `./install.sh stage`. A flag or any other word between them blocks the claim. That next word is claimed even when it is ordinary prose, and it is removed when help does not list it.
- Recipe names are the first word of each indented line from `just --list --unsorted`. A recipe is documented only when `just` is immediately followed by that name on the same line, as in `just feature-drift`. Separate mentions of `just` and the name do not count. `just --list` does not name a recipe. A documented recipe missing from that list is removed, including when the repository has no justfile. A failed `just --list --unsorted` is an error, not a finding.
- `python3 scripts/feature_drift.py --help` prints usage and exits 0. The checker exits 2 and writes the reason to standard error when the path is not a directory, a command's `--help` fails, `--command` is empty, or `just --list --unsorted` fails. That last failure includes a missing `just` binary.

The following proof checks both exit codes against a recipe missing from the feature docs.

```sh verify feat.feature-drift
printf 'lint:\n    true\n' > "$SCRATCH_DIR/justfile"
just --justfile "$REPO_ROOT/justfile" feature-drift "$SCRATCH_DIR" > report
test "$(cat report)" = "undocumented recipe lint"
code=0
just --justfile "$REPO_ROOT/justfile" feature-drift --strict "$SCRATCH_DIR" > strict-report || code=$?
test "$code" -eq 1
cmp report strict-report
```

## Gotchas

Help text counts whether the command writes it to standard output or standard error.
`just feature-drift` is not part of the full local gate, so a drift report does not fail `just check` on its own.
The checker reads only `docs/features/*.md` in the repository you pass. A missing `docs/features` directory is empty input, so every live flag, subcommand, and recipe is undocumented. The checker does not follow links out of that directory.
