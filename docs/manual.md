---
kind: guide
status: active
last_verified: 2026-12-13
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
skill finds and runs a project's existing checks. Eleven add strict linters,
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
needs, loads `mutation-testing`, `fuzz-testing`, and `property-ui-testing` when
the project needs them, wires the language-skill recipes into `just check` and
`just ci`, and keeps `mutate-*`, `fuzz`, and `test-ui-properties` outside
`just check` and `just test`.
Each language skill covers one toolchain:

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
- **Fuzz testing**: `fuzz-testing` wires a bounded `just fuzz` recipe that depends on `_wait-cpu` and stays outside `just check` and `just test`. Enforce a time cap, an iteration cap, or both. A recipe with no cap is incomplete. When `BUILD_SCRATCH_ROOT` is set, the recipe re-executes through the scratch wrapper so `TMPDIR` is the private run directory, then writes corpora, crash artifacts, and sanitizer output there. An empty `BUILD_SCRATCH_ROOT` fails the recipe. Otherwise it uses the recipe temp path. Do not write the live corpus into the source tree. Campaign tests stay out of the normal test recipe. Minimized crash seeds are committed and replayed by the normal test recipe under a per-input timeout, so a hang seed fails instead of stalling `just test`. After a fix, `just test` must fail on that seed before the fix and pass after it. A missing fuzzer fails with an install message. Hypothesis, `fast-check`, Radamsa, Schemathesis, CLI, and MCP recipes also fail with an install message when `timeout` is missing. Rust uses `cargo-fuzz`, `proptest`, or Bolero. C and C++ use libFuzzer with ASan and UBSan through a CMake preset, or Google FuzzTest. Go uses native `go test -fuzz` and commits seeds under `testdata/fuzz/`. Uninstrumentable compiled binaries can use AFL++ or Radamsa. AFL++ finds crashes. Radamsa checks CLI exit codes. AFL++ as a combined `afl-fuzz` program is AGPL-3.0-or-later. OpenAPI, GraphQL, and gRPC APIs use Schemathesis. JSON Schema describes the payloads inside those documents. A standalone JSON Schema file is not a Schemathesis location. CLI campaigns check exit codes, SIGPIPE, and timeouts with `CLI_FUZZ_MCP` unset. When the CLI implements `--json`, those campaigns also check `--json` schema and round-trips. MCP campaigns send only JSON-RPC on stdin, skip `--json`, and check JSON-RPC stdout purity with `CLI_FUZZ_MCP=1`. Those MCP campaigns also fail on crash exits, non-SIGPIPE signal deaths, and hangs. Python uses Hypothesis as a test-only MPL-2.0 dependency. Atheris 3.1.0 is documented for CPython 3.11 through 3.14, not 3.15. The 3.1.0 wheels on PyPI are CPython 3.12, 3.13, and 3.14, so Atheris is not the default. TypeScript and JavaScript use `fast-check`. `jazzer.js` is only an opt-in parser fuzzer pinned at 4.0.0, because upstream open-source maintenance stopped there.
- **Property UI testing**: `property-ui-testing` explores random valid UI action sequences against core invariants on web, desktop, and terminal UIs. It uses a bounded `just test-ui-properties` recipe that depends on `_wait-cpu`. When `BUILD_SCRATCH_ROOT` is set, the recipe re-executes through the scratch wrapper first so `TMPDIR` is the private run directory. It then writes traces, screenshots, and seeds under `$UI_PROPERTY_OUT` (default `$TMPDIR/ui-properties`, or `/tmp/ui-properties` when `TMPDIR` is empty) and enforces a step cap, a run cap, and a time cap. Fail when a cap is empty or not a positive integer. The recipe probes `timeout` and wraps the runner in `timeout --kill-after=5s` with a duration longer than the time cap. A missing `timeout` or other required UI tool fails with an install message. An empty `BUILD_SCRATCH_ROOT` fails the recipe. Keep that recipe outside `just check` and `just test`. Web UI campaigns use `fast-check` with Playwright, or Bombadil over CDP. TUI campaigns use in-process backends for fast model checks, then a real PTY and a virtual terminal for the compiled binary, including Bombadil, ratatui, Textual, Bubble Tea, and Ink drivers. Desktop Qt runs use offscreen plus accessibility, or `gui-sandbox` when a compositor is required. `gui-sandbox` also covers GTK and compositor TUI runs. Desktop campaigns check AT-SPI2 names, roles, and modal focus. Shrink each failure to a committed replay test. `just test` reruns that sequence under a timeout, so a hung sequence fails instead of stalling. Confirm `just test` fails on that replay before the fix and passes after it. Named user journeys stay with `verify-user-flow`.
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

## Reclaim stale temp and scratch directories

`clean-scratch` reclaims stale temporary and scratch files and directories.
From this checkout, run `scripts/clean-scratch`. `./install.sh` and
`just install-cpu-gate` copy `wait-for-cpu`, `build-queue`, `build_queue.py`,
`clean-scratch`, `clean_scratch.py`, `init-sidecar`, `init_sidecar.py`, and the
`practice_builds/` package they import into the user command directory `~/.local/bin`. Put that
directory on `PATH` to run `clean-scratch` and `init-sidecar` by name.

Both installers then delete the helper files that earlier versions copied there and this version
no longer uses, such as `heavy_lane.py`. They delete a file only when its SHA-256 matches a
published version in `scripts/dropped-helpers.sha256`. They leave any other file of that name in
place and print its path.

The command reads optional local settings from
`${XDG_CONFIG_HOME:-$HOME/.config}/agent-practice/host.toml`. A missing file is
valid. Paths in that file stay on the machine that owns them. The shared
tooling never hardcodes a host path. A configured `path` must already be an
accessible directory.

```toml
[fast_tmp]
path = "/path/to/tmp"
byte_watermark_pct = 85
inode_watermark_pct = 85
max_age_hours = 24
skip = ["other-tool-state"]
descend = ["my-ci-tmp"]

[disk_scratch]
path = "/path/to/scratch"
max_age_days = 14
max_size_gb = 50
```

If `[fast_tmp] path` is omitted, `TMPDIR` is used when it names a directory.
If `[disk_scratch] path` is omitted, `BUILD_SCRATCH_ROOT` is used the same
way. `--config PATH` reads another host file. When `max_age_hours` is omitted,
the default is 24. When `max_age_days` is omitted, the default is 14.

`byte_watermark_pct` and `inode_watermark_pct` are eviction limits: the
percent of the filesystem's bytes or inodes in use at which pressure eviction
starts. Leave them unset and the command never evicts under pressure. The
`warn_bytes_pct` and `warn_inodes_pct` keys in `[fast_tmp]` are spill-to-disk
warning levels for other tools. `clean-scratch` ignores them and never treats
them as eviction limits.

Only one `[fast_tmp]` and one `[disk_scratch]` table are supported. Writing
either as a list, such as `[[disk_scratch]]`, is an error. Other tables, and
top-level keys other than `fast_tmp` and `disk_scratch`, are ignored. Setting
those two names as top-level keys is an error, and so is a dotted key such as
`fast_tmp.path`. Every line in the file must still be a table header, a comment
or a one-line `key = value`, so an array that spans lines is an error even in
an ignored table.

Under `[fast_tmp]`, each child of the root is aged on its own by the newer of
mtime and ctime anywhere inside it. Children of `[disk_scratch]` are aged the
same way. A moved or re-permissioned file therefore counts as recent even when
its mtime is old. A child named `agent-ops` is never touched, because
`agent-ops clean` owns it. Children named `pytest-of-*`, `aoci` and `apd-ci`
are shared roots: the command keeps them and ages each of their children
separately. `skip` and `descend` add more glob patterns to those two lists.
Symlinks are left alone. The command lists each tree at most once per run. When
age is the only trigger, it stops reading a tree once it has seen an entry too
recent to remove. With a watermark or `max_size_gb` set, it reads every tree in full,
because it needs their sizes.

The default mode is `--dry-run`. It reports reclaimable bytes and inodes and
leaves files in place. `--apply` deletes eligible paths. `--json` writes the
same totals as JSON. Lock files, PIDs and sockets directly in a root protect
only themselves; only an exclusive flock on the root directory itself skips
the whole root. Cleanup skips a directory whose lock PID is still alive,
whose directory or lock file still holds an exclusive flock, or that still
has a live Unix socket. A leftover lock or socket whose owner process is gone
can be removed with its stale directory. If a watermark or `max_size_gb` is
set and the root is still over that limit after age cleanup, the command
removes the oldest remaining eligible children until usage is back under the
limit. It never evicts a child that changed within the last hour. Omitting
those keys leaves age as the only trigger.

A PID file is a regular file named `pid`, `.pid`, `lock`, `.lock` or anything
ending in `.pid`, directly inside the candidate directory. It counts only when
it is at most 64 bytes and holds one positive decimal number. Larger files and
other text, such as a package manager's lock file, name no process. Files
ending in `.lock` are checked only for a held flock, and their contents are
ignored.

### Why clean-scratch leaves /tmp alone

`clean-scratch` reports `/tmp` and skips it. Many programs share `/tmp`, and
nothing records who made a folder there.

Earlier versions had rules for `aoci.*` and `aobase.*` folders in `/tmp`, with
deletion turned off until each folder had a record of its maker. No program
makes those folders. People and agents typed the names by hand to get a short
`TMPDIR` for one test run, so nothing could write the record. The rules were
removed.

To have temporary folders cleaned automatically, put them under a
`[disk_scratch]` or `[fast_tmp]` root outside `/tmp`. For a one-off run, remove
the folder yourself when the run ends.

### Reclaim one finished owner's build runs

`with-build-scratch` also records who started each run. Under the run lock it
writes `.build-scratch-owner` beside `.build-scratch-project`. The file holds
one line: `dispatch:<id>` from `AGENT_OPS_DISPATCH_ID`, else `pane:<id>` from
`HERDR_PANE_ID`, else `session:<id>` from `CLAUDE_SESSION_ID`. The first set
variable wins. With none set, no owner marker is written. An ID outside
`[A-Za-z0-9._:-]{1,128}` is not recorded; the wrapper prints one warning and
the build still runs. Sidecars generated earlier gain the marker after
`init-sidecar --force`.

`clean-scratch --owner KIND:ID` acts only on runs whose owner marker equals
the argument exactly, at any age. It reads the same roots as age cleanup and
silently ignores unmarked children, children of other owners, symlinks and
directories not owned by the user. Each candidate still needs a free
exclusive flock, no live PID file and no live Unix socket. It is also skipped
while any of the user's processes has its cwd, an open file or a mapped file
inside it, or has `TMPDIR` set to it. Age cleanup uses the same cwd, fd, map
and `TMPDIR` checks. A process the command cannot inspect is logged. The
default is still a dry run; pass `--apply` to delete. A malformed owner
argument exits 2.

## Gate parallel builds on CPU load

When you set up or upgrade a repository to these build standards, add this
justfile recipe:

```just
_wait-cpu:
    @if command -v wait-for-cpu >/dev/null 2>&1; then wait-for-cpu; fi
```

Make `test`, `typecheck`, `check`, and `ci` depend on `_wait-cpu`. When the justfile has `fuzz` or `test-ui-properties`, those recipes depend on `_wait-cpu` too. A
language-suffixed public typecheck recipe, such as `typecheck-py`, depends on
it too. The recipe runs [wait-for-cpu](../scripts/wait-for-cpu) when that
command is on `PATH`, and it does nothing when the command is missing.
From this checkout, `just install-cpu-gate` copies `wait-for-cpu`,
`build-queue`, `build_queue.py`, and the `practice_builds/` package into `~/.local/bin`. Put
`~/.local/bin` on `PATH` so `_wait-cpu` can run it.

`wait-for-cpu` is a host-wide build queue. At most three heavy runs share the
machine at once. Higher priority goes first, and equal priority goes in
arrival order. A run starts only when `MemAvailable` covers its expected peak,
which the queue learns per repository and recipe from earlier runs. The
default estimate is 11 GiB. Under `just`, the slot stays held until the
outermost `just` exits, so one `just ci` holds one slot for the whole gate.
An anchored slot also releases after its anchor has no work descendants for
300 seconds by default. The anchor itself keeps running.

No timeout runs a queued job early. Pass `--max-wait SEC --fail-on-timeout`
to exit 124 without running anything, or pass `-- <command> [args...]` to run
one command in a slot. Pass `--lane heavy` (short alias `--heavy`) to serialize
full suites such as `just ci`, full `pytest`, or charter scans behind a
single host-wide heavy-check lock (`heavy-check.lock`) before acquiring a normal
queue slot; waiting heavy jobs do not occupy normal slots, nested calls from the
same anchor pass through without deadlock, and live holders are never cancelled.
Run `build-queue status` (or `--json`) to see who holds each slot, who holds or
waits on the `heavy_lane`, and for how long. To free a slot or the heavy lane
manually, use `build-queue release SLOT`, `build-queue release heavy` (or
`--lane heavy`), or `wait-for-cpu --release SLOT|heavy`. Release does not stop
the running work, so release only a lock that no longer needs to limit
concurrent work.
Set `slots`, `default_peak_gib`, `margin_gib`, `idle_anchor_seconds` and
the optional `cpu_gate_pct` in the `[build_queue]` table of `host.toml`.
If `host.toml` is damaged, `wait-for-cpu` names it, allows one slot and still runs the command.
Priorities come from the `[priority]` table of the Agent Ops config. The
section on gating parallel builds in the
[recipes reference](../plugin/skills/agent-practice-builds/references/recipes.md)
covers both tables, how a slot is anchored, and how the RAM check works.

## Build an unowned app from a sidecar

When you cannot commit a justfile or strict-check configs into an upstream
repository, initialize a companion sidecar directory with `init-sidecar`:

```sh
init-sidecar /path/to/upstream-repo /path/to/upstream-sidecar --require-clean
```

`init-sidecar` creates `sidecar.toml` recording `app_root`, a working sidecar
`justfile` (`APP_ROOT`, `_wait-cpu`, `BUILD_SCRATCH_ROOT` scratch routing,
`test`, `check`, `ci`, and `clean`), executable scratch wrappers under
`scripts/`, initial `docs/features/README.md` and
`.agents/skills/verify-app/SKILL.md`, and writes the local-only pointer
`<git-common-dir>/info/agent-practice-sidecar`. Because that pointer lives
inside Git's shared common directory, every linked worktree inherits it and
`git -C /path/to/upstream-repo status --porcelain` stays empty.

`plugin/hooks/remind.py`, `scripts/verify_features.py`,
`scripts/feature_drift.py`, and `scripts/audit_tests.py` resolve sidecars in
four tiers:

1. Explicit `--sidecar <dir>` flag or `AGENT_PRACTICE_SIDECAR` environment variable.
2. `<git-common-dir>/info/agent-practice-sidecar`.
3. Sidecar-side `sidecar.toml` when invoked from inside the sidecar directory.
4. Optional `[sidecars.*]` fallback in `~/.config/agent-ops/config.toml`.

See [the sidecar build feature guide](features/sidecar-build.md) for all flags
and automated verification examples.
