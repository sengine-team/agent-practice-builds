---
kind: guide
status: active
last_verified: 2026-11-29
---

# Agent Practice Builds manual

Put the commands your project already uses behind `just` recipes. Start with
one working recipe and add scratch storage where disk use warrants it. Anyone
with `just` and the project's tools can run the recipes.

For agent setup, see [installation](install.md) or
[custom instructions for other agents](custom-instructions.md).

## Run on Linux, macOS, or WSL

Install `just` and the tools your project's recipes call. Run `just --list`
from the checkout to see what the project provides. See
[Just's package instructions](https://just.systems/man/en/packages.html).

| Environment | Setup | Scratch mode |
| --- | --- | --- |
| Linux | Install `just` with your distribution's package manager or another method from the package instructions. | Use the [scratch setup below](#put-temporary-build-files-on-a-scratch-disk) on a writable Linux filesystem with util-linux `flock` and the required utilities. |
| macOS | With Homebrew, run `brew install just`. | Keep `BUILD_SCRATCH_ROOT` unset and use the project's normal temporary storage. Scratch cleanup's `/dev/fd` identity check still needs a native macOS test. |
| WSL 2 | Install the Linux tools inside the WSL distribution and run recipes from its shell. | Use the Linux scratch setup. Put the checkout and scratch directory on WSL's Linux filesystem. |

In WSL 2, a path under your Linux home directory works for the checkout or
scratch. Windows-backed paths such as `/mnt/c` have different filesystem
and permission behavior. See [Microsoft's WSL file storage guidance](https://learn.microsoft.com/en-us/windows/wsl/setup/environment#file-storage)
and [WSL file permissions](https://learn.microsoft.com/en-us/windows/wsl/file-permissions).

To turn scratch mode off, remove the `BUILD_SCRATCH_ROOT` entry from
`.env.just` and run `unset BUILD_SCRATCH_ROOT` in your shell. An empty
setting produces an error. With the setting unset, the wrapper runs the
project command with its usual temporary storage.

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

Keep the project's ordinary defaults when no scratch root is configured. To
opt in on one machine, add `set dotenv-filename := ".env.just"` to the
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

On Linux, the scratch scripts use util-linux `flock` and a compatible
`mktemp -d`. Cleanup uses `/dev/fd` to check the locked directory. It also
needs `cmp` and GNU-compatible `test -O`, `test -ef`, and `rm --one-file-system`.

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

## Verify what cleanup removes

Document the cleanup rule in the adopting project. The example wrapper marks
each run directory and holds a lock while the command runs. Cleanup matches
candidates by filename prefix. Under the lock it checks that the directory
belongs to the current user and the marker contains the exact project name.
Cleaning `acme` preserves completed runs from `acme.api`.
The new marker filename also keeps older cleaners from reclaiming new runs.
Update both scripts together in each adopting project. Older runs with empty
`.build-scratch-run` markers stay on disk under the new cleaner. Inspect
those runs separately before removal. With the scratch root unset, the example cleanup exits without
removing anything.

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
test *args:
```

From the justfile directory, an agent shell call such as
`pytest -k 'one or two' -v` gets the suggestion
`just test -k 'one or two' -v`. The hook uses the name on the annotated recipe
and supports simple calls through `python -m pytest`, `python3 -m pytest`,
and `uv run`. It skips help, version checks, and shell syntax such as
pipelines or redirects. The host still handles execution and approval.
Antigravity delivers the reminder on the next model invocation in the same
conversation.

For a parameterized case such as `pytest 'tests/test_api.py::test_status[ok]'`,
the hook skips the reminder even when the brackets are quoted. Run
`just test 'tests/test_api.py::test_status[ok]'` directly if the marked
recipe is named `test`.

If the reminder stays quiet, check the hook's enablement and the shell
call's working directory. Check that the annotation is flush left and sits
directly above the variadic recipe. Remove the annotation to opt out for the
project. The recipe remains available when the hook is off.
