---
kind: guide
status: active
last_verified: 2026-12-12
---

# Agent Practice Builds manual

This manual explains how to put the commands your project already uses behind
`just` recipes, and how to use them for verification, scratch storage and
agent reminders. Start with one working recipe and add the rest when the
project needs it. Anyone with `just` and the project's tools can run the
recipes, with or without the plugin.

For a first run in a practice project, follow the [quickstart](quickstart.md).
To set up an agent, see [installation](install.md) or the
[custom instructions for other agents](custom-instructions.md).

## Wrap the project's existing commands

1. Find the commands contributors and CI run today. Record their working
   directory, environment, arguments, exit status, and output paths.
2. Add recipes for operations the project supports. Use `just check` for full
   local verification, `just test` for tests that can accept a focused
   selection, `just build` for producing a usable artifact, and
   `just install` for installation where applicable.
3. Run each recipe from a fresh checkout. Check that failures reach the caller
   and that outputs appear where other tools expect them. Point contributors
   and CI to the same recipes once the checks pass.

For a Python project that already runs tests with `python3 -m pytest`, put
this in the root justfile. If your project uses a virtual environment wrapper
such as `uv run`, keep that wrapper in the recipe. If the justfile already
has settings, merge these settings with it.

```just
set positional-arguments

test *args:
    python3 -m pytest "$@"
```

Run `just test` for the suite and `just test -k 'one or two' -v` for a focused
run. The shell passes the selector as one argument through `"$@"`. In a
project that gives `test` a different name, use that name throughout.

See the [skill's recipe examples](../plugin/skills/agent-practice-builds/references/recipes.md)
for more ways to wrap existing project commands.

## Add strict linters and typecheckers

The plugin ships nineteen skills in this section. The `agent-practice-builds`
skill finds and runs a project's existing checks. Twelve add strict linters,
formatters and typecheckers to a new project, or to an existing one without
reformatting the whole tree.

The remaining skills cover test strength, generated inputs, UI invariants,
cleanup, review, and upgrades. `mutation-testing` verifies that new or changed
tests catch bugs. `fuzz-testing` searches parsers and decoders with bounded
generated inputs. `property-ui-testing` explores random valid UI actions for
invariant violations. `test-cleanup` splits grab-bag tests and checks that
retained tests still catch the sampled faults. `local-code-review` runs a
repo-aware pre-PR review after deterministic checks pass. `upgrade-deps` wires
safe on-demand dependency and tool upgrade recipes.

Start with `setup-strict-checks`. It picks the language skills the project
needs and wires their recipes into `just check` and `just ci`. Each language
skill covers one toolchain:

- **Python**: `strict-python-checks` sets up strict Ruff and basedpyright with `typeCheckingMode = "strict"`, `reportUnannotatedClassAttribute`, `reportUnnecessaryTypeIgnoreComment`, `reportImplicitOverride` and `failOnWarnings`.
- **TypeScript and JavaScript**: `strict-typescript-checks` sets up a strict `tsconfig.json` and a flat `eslint.config.mjs` with `typescript-eslint`, or ESLint for plain or Qt JavaScript.
- **Standalone JavaScript**: `strict-js-checks` sets up oxlint, `node --check`, `tsc --allowJs --checkJs --noEmit`, and HTML `<script>` extraction when the project has no TypeScript toolchain.
- **HTML**: `strict-html-checks` picks a `web-app` or `epub-standard-ebooks` profile, then sets up html-validate, `xmllint` for XHTML5 and EPUB, `lychee --offline --include-fragments`, ast-grep, and optional vnu.
- **CSS**: `strict-css-checks` picks a `web-app` or `epub-standard-ebooks` profile, then sets up Stylelint 18 or later, Biome, and a separate EPUB and print profile.
- **C and C++**: `strict-cpp-checks` sets up Clang 23 `-Wlifetime-safety-all`, clang-tidy, clang-format, clang-query, ast-grep, ctest and sanitizers.
- **Rust**: `strict-rust-checks` sets up `Cargo.toml` lint tables with `unsafe_code = "deny"` and `clippy::pedantic`, `clippy.toml`, `rustfmt` and `cargo clippy -- -D warnings`.
- **Shell**: `strict-shell-checks` sets up `shellcheck` and `shfmt` to match POSIX `sh`, Bash or Bats.
- **QML**: `strict-qml-checks` sets up Qt 6 `qmllint` with `-I` import paths and host stubs.
- **Lua**: `strict-lua-checks` sets up `luac -p`, `luacheck` or `selene`, `stylua` and `lua-language-server --check` with declared host globals.
- **Config files**: `strict-config-checks` checks the justfile, GitHub Actions workflows, Markdown, YAML, TOML and Dockerfiles.
- **Mutation testing**: `mutation-testing` runs diff-scoped `mutate-*` recipes (kept outside `just check`) or targeted semantic mutants when writing or changing tests.
- **Fuzz testing**: `fuzz-testing` wires a bounded `just fuzz` recipe that depends on `_wait-cpu`, writes corpora to scratch, and stays outside `just check` and `just test`. Minimized crash seeds are committed and replayed by the normal test recipe. Rust uses `cargo-fuzz` and `proptest`. C and C++ use libFuzzer with ASan and UBSan through a CMake preset. Python uses Hypothesis as a test-only MPL-2.0 dependency. Atheris 3.1.0 is documented for CPython 3.11 through 3.14, not 3.15. The 3.1.0 wheels on PyPI are CPython 3.12, 3.13, and 3.14, so Atheris is not the default. TypeScript and JavaScript use `fast-check`. `jazzer.js` is only an opt-in parser fuzzer pinned at 4.0.0, because upstream open-source maintenance stopped there.
- **Property UI testing**: `property-ui-testing` explores random valid UI action sequences against core invariants. It uses a bounded `just test-ui-properties` recipe that depends on `_wait-cpu`, writes traces, screenshots, and seeds under scratch, and enforces a step cap, a run cap, and a time cap. Keep that recipe outside `just check` and `just test`. Shrink each failure to a committed replay test. Named user journeys stay with `verify-user-flow`.
- **Test cleanup**: `test-cleanup` splits oversized test files along module boundaries, checks test doubles against their contracts, and compares collected cases and repeats sampled faults before and after cleanup.
- **Local code review**: `local-code-review` runs a tiered (`fast` -> `standard` -> `deep`, plus opt-in `frontier` at elevated reasoning effort), two-stage, repo-aware pre-PR review with base-branch rule pinning, `Important`/`Nit`/`Pre-existing` tags, and a bounded incremental re-review loop.
- **Dependency upgrades**: `upgrade-deps` wires on-demand `just upgrade-deps` recipes (with `--check` preview and clean-tree guards, kept outside `just check`) for `uv`, `npm`, `cargo`, and `mise`. Two versions of one dependency are allowed only during a migration that names its end date.

A test that only checks skill names does not prove a custom lint rule. Replay the rule with the fail-closed procedure in `setup-strict-checks` before promoting it.

Keep check-only recipes such as `lint`, `format-check` and `typecheck` separate
from recipes that change files, such as `lint-fix` and `format`. Only the
check-only recipes go into `check` and `ci`.

## Hand verification to an implementer

Use the Agent Practice Builds skill to find the repository's existing checks
before writing the verification steps. With Agent Practice Builds alone,
record the commands in your plan or task brief. With a planning plugin,
ask it to use the skill's “Hand off repository verification” section in its
verification steps.

When a check has no recipe, use the existing native command or CI step.
For example, if CI runs `make verify`, keep its working directory, arguments,
and environment. Record the CI file that declares it.

In this repository, `AGENTS.md` requires `just ci` from the checkout root.
That recipe already runs the tests, Agent Practice Docs, and Agent Practice Sprawl. Other repositories
include those tools only if they have adopted them.

Record whether each check is required, what it should report, and whether
it passed, failed, was unavailable, or was absent. A passing focused test
can help diagnose a failed required gate. Verification remains open until
every required gate passes.

## Put temporary build files on a scratch disk

Scratch storage is optional and set per machine. With no scratch root
configured, the wrapper runs the command with the project's ordinary
temporary storage.

| Environment | Scratch mode |
| --- | --- |
| Linux | Supported on a writable Linux filesystem with util-linux `flock` and the utilities listed below. |
| macOS | Supported with `flock`, `python3`, and GNU `rm`. Cleanup uses `python3` when `test -ef` cannot see the open directory through `/dev/fd`. |
| WSL 2 | Use the Linux setup, with the checkout and scratch directory on WSL's Linux filesystem, such as under your Linux home directory. |

Windows-backed paths in WSL, such as `/mnt/c`, behave differently for files
and permissions. See [Microsoft's WSL file storage guidance](https://learn.microsoft.com/en-us/windows/wsl/setup/environment#file-storage)
and [WSL file permissions](https://learn.microsoft.com/en-us/windows/wsl/file-permissions).

To opt in on one machine, add `set dotenv-filename := ".env.just"` to the
justfile, make sure Git ignores `.env.just`, and set the scratch root in
that file. Create the directory first and make it writable by the account
running the recipes.

```dotenv
BUILD_SCRATCH_ROOT=/absolute/path/to/build-scratch
```

Make the recipe invoke a wrapper that reads the setting. This repository's
[wrapper](../scripts/with-build-scratch) uses POSIX `sh`. It creates a
private directory for each run, exports `TMPDIR`, and reports an error if
the configured root is unusable.

The scratch scripts use `flock` and `mktemp -d`. Cleanup locks the run
directory and checks that the open descriptor still names that directory.
Linux uses `test -ef` on `/dev/fd`. macOS does not, so cleanup uses `python3`
to compare `fstat` of the descriptor with `stat` of the path. Cleanup also
needs `cmp`, `test -O`, and `rm --one-file-system`.

1. Copy both [scratch scripts](../scripts/) and keep them executable.
2. Replace the `project` value `agent-practice-builds` in the wrapper with your project's
   name. Pass the same name to the cleanup script in the `clean` recipe.

For the Python example, invoke the wrapper inside the test recipe:

```just
test *args:
    scripts/with-build-scratch python3 -m pytest "$@"

clean:
    scripts/clean-build-scratch my-project
```

Ensure the prefix in the wrapper is `my-project` if you copy this recipe.
If you pass pytest `--basetemp`, give it a unique child directory for each
invocation. Put reusable compiler output in a separate checkout-specific
directory and let the tool that owns each dependency cache manage it.

To turn scratch mode off, delete the `BUILD_SCRATCH_ROOT` line from
`.env.just` and run `unset BUILD_SCRATCH_ROOT` in your shell. An empty
setting produces an error. With the setting unset, the wrapper runs the
project command with its usual temporary storage, and the cleanup script
exits without removing anything.

## Verify what cleanup removes

Document the cleanup rule in the adopting project. The example wrapper marks
each run directory and holds a lock while the command runs. Cleanup matches
candidates by filename prefix. Under the lock it checks that the directory
belongs to the current user and the marker contains the exact project name.
Cleaning `acme` preserves completed runs from `acme.api`.
With the scratch root unset, the example cleanup exits without
removing anything.

The new marker filename also keeps older cleaners from reclaiming new runs.
Update both scripts together in each adopting project. Older runs with empty
`.build-scratch-run` markers stay on disk under the new cleaner. Inspect
those runs separately before removal.

Use a disposable scratch root to test the rule. Start two overlapping runs
and check that they get distinct directories. Run cleanup while at least one
is active and check that its directory survives. After both finish, run
cleanup twice and confirm both completed run directories are gone. Check that
any reusable output survives and that the build artifact still works where
the project expects it. If the scratch disk fills, check free bytes and free
inodes with `df -h <path>` and `df -i <path>`.

## Point agents to the pytest recipe

Install the plugin and enable its hook through the host's hook controls.
Place this comment immediately above exactly one variadic pytest recipe in
the root justfile. Keep the existing recipe body, including any scratch
wrapper.

```just
# agent-practice-builds: pytest
[doc("Run pytest. Pass options or paths.")]
test *args:
```

The `[doc]` attribute gives `just --list` a real description; without it,
just lists the marker comment. The hook skips attribute lines between the
marker and the recipe.

From the justfile directory, an agent shell call such as
`pytest -k 'one or two' -v` gets this note:

```text
Use the project's scratch settings with just test -k 'one or two' -v
```

The note uses the name of the annotated recipe and keeps each argument as
the agent wrote it. The hook does not run anything; the host still handles
execution and approval. Antigravity delivers the note on the next model
invocation in the same conversation.

The hook checks only shell-command tool calls: `Bash`, `exec_command`,
`shell_command` and `run_terminal_command`, or `run_command` in Antigravity.
It recognizes a plain `pytest` call, also through `python -m pytest`,
`python3 -m pytest` or a leading `uv run`. It stays quiet in these cases:

- The call asks for help or the version, with `-h`, `--help` or `--version`.
- The command contains shell syntax: a pipe, redirect, `;`, `&`, parentheses,
  backticks, `$`, `*`, `?`, square brackets, `#`, `~`, a backslash or a line break.
- The working directory has no `justfile`, `Justfile` or `.justfile`, or
  that file marks no recipe or more than one.
- The marked recipe does not have exactly one parameter, a `*` variadic one,
  written as in `test *args:`. Recipes such as `test target *args:` or
  `test +args:` get no reminder.

The [quickstart](quickstart.md#annotate-the-pytest-recipe-to-get-reminders)
shows how to feed the hook a test event by hand.

For a parameterized case such as `pytest 'tests/test_api.py::test_status[ok]'`,
the hook skips the reminder even when the brackets are quoted. Run
`just test 'tests/test_api.py::test_status[ok]'` directly if the marked
recipe is named `test`.

If the reminder stays quiet, check the hook's enablement and the shell
call's working directory. Check that the annotation is flush left and sits
directly above the variadic recipe. Remove the annotation to opt out for the
project. The recipe remains available when the hook is off.

## Gate parallel builds on CPU load

When you set up or upgrade a repository to these build standards, add this
justfile recipe:

```just
_wait-cpu:
    @if command -v wait-for-cpu >/dev/null 2>&1; then wait-for-cpu; fi
```

Make `test`, `typecheck`, `check`, and `ci` depend on `_wait-cpu`. A
language-suffixed public typecheck recipe, such as `typecheck-py`, depends on
it too. The recipe runs [wait-for-cpu](../scripts/wait-for-cpu) when that
command is on `PATH`, and it does nothing when the command is missing.
`wait-for-cpu` reads Linux `/proc/stat`. If that file is unreadable, the
recipe fails. From this checkout, `just install-cpu-gate` copies
`scripts/wait-for-cpu` to the installed command at
`~/.local/bin/wait-for-cpu`. Put `~/.local/bin` on `PATH` so `_wait-cpu` can
run it. Parallel workers then hold new builds while CPU load is high.

By default, `wait-for-cpu` averages CPU utilization from `/proc/stat` over
15 seconds (`--window 15`). If utilization is at or above 85% (`--threshold 85`),
it polls every 30 seconds (`--poll 30`) up to a bounded wait of 300 seconds
(`--max-wait 300`) before warning on stderr and proceeding. Pass
`--fail-on-timeout` to exit 124 instead of proceeding when `--max-wait`
expires, or pass `-- <command> [args...]` to run a command once the gate
clears.
