# Just recipe examples

Wrap the commands the project already runs. Use the matching example and keep
the project's tools, flags, working directories, and output paths.

Pick a section for the tools in use. Merge its settings and recipes into the
project's justfile. Keep the project's default recipe first.

When setting up or upgrading a repository to these standards, merge this
recipe first. Make `test`, `typecheck`, `check`, and `ci` depend on it.
A language-suffixed public typecheck recipe, such as `typecheck-py`, depends
on it too. If `wait-for-cpu` is absent from `PATH`, the recipe does nothing.

```just
_wait-cpu:
    @if command -v wait-for-cpu >/dev/null 2>&1; then wait-for-cpu; fi
```

## List recipes and forward focused tests

Use a listing as the default when the project needs an entry point that
leaves files alone. This example assumes the project already uses
`python3 -m pytest`. Keep its environment wrapper if it has one.

```just
set shell := ["sh", "-eu", "-c"]
set positional-arguments

default:
    @just --list --unsorted

test *args: _wait-cpu
    python3 -m pytest "$@"
```

Run `just` to see available recipes and `just test` to run the default
suite. Run `just test -k 'one or two' -v` to pass a selector containing
spaces. The variadic parameter and `"$@"` keep each shell argument intact.

If the project opts into the plugin's pytest reminder, put
`# agent-practice-builds: pytest` immediately above the existing variadic test
recipe. Keep its command, including any wrapper that sets up scratch space.
Otherwise `just --list` shows the marker as the recipe's description. Put a
`[doc("...")]` attribute between the marker and the recipe to set the
description; the hook skips attribute lines.

## Python with uv, Ruff, basedpyright, and pytest

Use this justfile in a project that already uses uv, tracks `uv.lock`, and
declares these tools in its default development dependencies. `setup` syncs
the project environment. Every tool recipe uses that environment from a
fresh shell. `uv run --locked` can sync the environment and fails if the
lockfile needs an update. See [uv's locking and syncing guide](https://docs.astral.sh/uv/concepts/projects/sync/).

```just
set shell := ["sh", "-eu", "-c"]
set positional-arguments

default:
    @just --list --unsorted

setup:
    uv sync --locked

lint:
    uv run --locked ruff check --no-fix --no-fix-only .

lint-fix:
    uv run --locked ruff check --fix .

format-check:
    uv run --locked ruff format --check .

format:
    uv run --locked ruff format .

typecheck: _wait-cpu
    uv run --locked basedpyright

test *args: _wait-cpu
    uv run --locked pytest "$@"

check: _wait-cpu format-check lint typecheck test

ci: _wait-cpu check
```

Use `just lint` for diagnostics and `just lint-fix` to apply Ruff fixes.
Use `just format-check` to detect formatting changes and `just format`
to apply them. Run `just typecheck` for basedpyright and
`just test -k 'one or two' -v` for a focused test run.

Keep the paths and arguments each existing check covers. For projects with
other uv dependency groups, keep the group's options in setup and in the
recipes that need it. For a project using mypy or a different environment
runner, wrap its existing command.

Run `just check` and `just ci` from a fresh checkout with the project's
dependencies installed. Make a disposable test or lint failure and confirm
that both commands return a failing status.

## Node and TypeScript with npm

Use the project's checked-in `package.json` scripts and lockfile. Run
`just setup` to install the locked dependencies with `npm ci`. The example
assumes the package defines each script shown. Have the project's Node
version and npm on `PATH`. See [npm's clean install guide](https://docs.npmjs.com/cli/v11/commands/npm-ci/).

```just
set positional-arguments

default:
    @just --list --unsorted

setup:
    npm ci

lint:
    npm run lint:check

format-check:
    npm run format:check

format:
    npm run format

typecheck: _wait-cpu
    npm run typecheck

test *args: _wait-cpu
    npm test -- "$@"

build:
    npm run build

check: _wait-cpu format-check lint typecheck test
```

In a new checkout, bare `just` lists recipes and leaves installed modules in
place. For a test script that runs `node --test`, compare
`just test one.test.js` with `just test`. The first runs the selected file
and the second discovers the suite.

Keep the project's existing package manager, script names, and Node
version wrapper in every recipe. If the project uses mise, for example,
run `mise exec -- npm ci` in setup and prefix each tool recipe the same
way. For a pnpm project, keep its frozen-lockfile install and use its pnpm
scripts. Check what each script does before adding it to the gate. A test
script may build artifacts as part of verification.

## Rust with Cargo

This example is for a Rust CLI project that already uses a committed lockfile
and a toolchain with rustfmt and Clippy. `setup` fetches dependencies.
`build` creates a release binary. `install` puts the CLI in Cargo's
installation location.

```just
setup:
    cargo fetch --locked

format-check:
    cargo fmt --all -- --check

format:
    cargo fmt --all

lint:
    cargo clippy --workspace --all-targets --locked -- -D warnings

test: _wait-cpu
    cargo test --workspace --locked

build:
    cargo build --release --locked

install:
    cargo install --path . --locked

check: _wait-cpu format-check lint test
```

Keep the project's crate or workspace scope and warning policy. Preserve
its recipe names, such as `fmt-check` or `clippy`, if contributors or CI
already use them. Keep the existing artifact location and install scope.
Verify that the built artifact runs where the project expects it.
To exercise this Cargo install recipe without changing your normal
installation, set `CARGO_INSTALL_ROOT` to a disposable directory and run
the installed binary there.

## C or C++ with CMake and CTest

This example assumes CMake, Ninja, and a compiler are on `PATH` and the
project has a CTest suite. CMake 3.26 or later provides `--no-tests=error`.
Keep the project's generator, compiler settings, build directory, and
install rules. If the project uses a toolchain wrapper, use it for
configuration, build, test, and install. The build recipe configures
the directory first. Tests use that build and fail if no tests match.
See [CTest's test-selection options](https://cmake.org/cmake/help/latest/manual/ctest.1.html#cmdoption-ctest-no-tests).

```just
set positional-arguments

configure:
    cmake -S . -B build -G Ninja -DCMAKE_EXPORT_COMPILE_COMMANDS=ON

build: configure
    cmake --build build

test *args: _wait-cpu build
    ctest --test-dir build --output-on-failure --no-tests=error "$@"

install prefix: build
    cmake --install build --prefix "$1"

check: _wait-cpu test
```

Run `just test -R smoke` to select tests by name. Use the install recipe
when the project has CMake install rules and supply the intended prefix.
If the project already runs clang-tidy, give it a separate recipe that uses
the compilation database from the configured build.

## Shell projects with ShellCheck, shfmt, and Bats

This example assumes the project's shell files live in `scripts/` with
`.sh` extensions and the Bats tests live in `tests/`. Use the project's
file paths and shell dialect. Run `format` when you want to edit files.

```just
format-check:
    shfmt -d scripts/*.sh tests/*.bats

format:
    shfmt -w scripts/*.sh tests/*.bats

lint:
    shellcheck scripts/*.sh
    shellcheck --shell=bats tests/*.bats

test: _wait-cpu
    bats tests

check: _wait-cpu format-check lint test
```

If the project already uses Agent Practice Docs or Agent Practice Sprawl, expose those operations
too. Add existing documentation, growth, or integration checks to the gate
that owns them. The Agent Practice Sprawl recipe uses positional arguments so options stay
separate. Add `set positional-arguments` if the justfile lacks it.

```just
docs:
    agent-practice-docs check --strict

agent-practice-sprawl *args:
    agent-practice-sprawl check --no-update "$@"

sprawl-audit *args:
    agent-practice-sprawl audit "$@"
```

Run `just agent-practice-sprawl` for the default check or `just agent-practice-sprawl --format json` when
another tool needs to read the result. Run `just sprawl-audit` (kept outside `check`) for a read-only
audit against per-language base standards and integration-point complexity.

## QML projects with Qt 6 qmllint and qmltestrunner

The `lint-qml` recipe in the [strict-qml-checks skill](../../strict-qml-checks/SKILL.md)
finds `qmllint`, lists files with `git ls-files`, and passes
`--max-warnings 0` so warnings fail the gate. Pair it with an offscreen
`qmltestrunner` run. `QMLTESTRUNNER` overrides the Arch path. Pass
`-import` for local modules and host stubs, such as Quickshell `qs.*` stubs.

```just
test-qml *args: _wait-cpu
    QT_QPA_PLATFORM=offscreen "${QMLTESTRUNNER:-/usr/lib/qt6/bin/qmltestrunner}" -input tests/qml -import tests/qml/stubs "$@"

check: _wait-cpu lint-qml test-qml
```

## Lua projects with luac, luacheck, stylua, and lua-language-server

Use the recipes in the [strict-lua-checks skill](../../strict-lua-checks/SKILL.md).
They parse with `luac -p`, lint with luacheck, check formatting with stylua,
and typecheck with lua-language-server 3.13.6 or later. Declare embedded host
globals, such as Hyprland `hl` or Yazi `ya` and `cx`, in `.luacheckrc` and
`.luarc.json` rather than disabling undefined-global checks.

## Mixed repositories with package justfiles

Let each package own its commands, environment, and checks. Expose package
operations at the root when contributors or CI need them. This example
assumes both packages already provide `check` and the API provides a
variadic `test`. The delegated recipes resolve paths from their own
justfile directories.

```just
set positional-arguments

test-api *args: _wait-cpu
    just --justfile services/api/justfile test "$@"

check-api:
    just --justfile services/api/justfile check

check-web:
    just --justfile frontend/justfile check

check: _wait-cpu check-api check-web
```

Use `ci: check` when CI and the local gate run the same checks. If CI has a
different scope, give it its own dependencies.

## Worked build decisions

### Which command can close a verification handoff?

A contributor changes how the hook handles a quoted test selector. In the
Agent Practice Builds checkout, `just test` runs the host-event tests.
The root justfile defines `ci: check` and `check: lint test docs agent-practice-sprawl`.
Use `just test` while editing for a shorter feedback loop. Record
`just ci` from the checkout root as the required handoff. Its extra cost buys
three checks the test run skips. If the host tests pass but the strict docs
check exits nonzero, report the tests as passing and CI as failed. Rerun
CI after the fix. Run `just --show check` to verify that the dependency list
still matches the handoff.

### Can cleanup run while another build is active?

Two test invocations share a scratch root. One has finished. The other still
uses its temporary files. Both directories carry the same project prefix and
marker, so neither detail tells the cleaner which run has finished. The
wrapper holds an exclusive directory lock during the command. The cleaner
tries that lock without waiting. This lets cleanup finish promptly, at the
cost of retaining the busy directory until a later cleanup.

To check the choice on Linux, run this from the Agent Practice Builds root
in a shell with `flock`. The example creates its own scratch root.

```sh
(
    set -eu
    BUILD_SCRATCH_ROOT=$(mktemp -d "$PWD/.scratch-example.XXXXXXXX")
    export BUILD_SCRATCH_ROOT
    trap 'rm -rf -- "$BUILD_SCRATCH_ROOT"' EXIT
    sed 's/project=agent-practice-builds/project=agent-practice-builds.api/' \
        scripts/with-build-scratch > "$BUILD_SCRATCH_ROOT/with-api"
    sh "$BUILD_SCRATCH_ROOT/with-api" sh -ec 'echo "$TMPDIR" > "$BUILD_SCRATCH_ROOT/api"'
    scripts/with-build-scratch sh -ec 'echo "$TMPDIR" > "$BUILD_SCRATCH_ROOT/done"'
    scripts/with-build-scratch sh -ec '
        finished=$(cat "$BUILD_SCRATCH_ROOT/done")
        scripts/clean-build-scratch agent-practice-builds
        test -d "$TMPDIR"
        test ! -e "$finished"
        echo "$TMPDIR" > "$BUILD_SCRATCH_ROOT/active"
    '
    scripts/clean-build-scratch agent-practice-builds
    test ! -e "$(cat "$BUILD_SCRATCH_ROOT/active")"
    test -d "$(cat "$BUILD_SCRATCH_ROOT/api")"
    scripts/clean-build-scratch agent-practice-builds.api
    test ! -e "$(cat "$BUILD_SCRATCH_ROOT/api")"
    scripts/clean-build-scratch agent-practice-builds
)
```

The checks run while the second command holds its lock and again after it
exits. A zero exit covers removal of the finished run, survival of the
active run, its later removal, and a repeated cleanup. A second project
whose name shares the prefix survives until its own cleanup runs.

### What changes when a repo copies the shared scratch scripts?

Copy `scripts/with-build-scratch` and `scripts/clean-build-scratch` from
Agent Practice Builds and change only the `project=` line. Check two things
before the first commit.

First, older wrappers marked runs differently, for example with an empty
`.build-scratch-run` file. The shared cleaner reads only
`.build-scratch-project`, so it skips those runs and they stay on disk. Run the
old cleaner once before replacing it, and confirm the old runs are gone.

Second, the two scripts are about 130 lines together. If
`agent-practice-sprawl.toml` gives `scripts/*` a smaller line budget, raise it
and say why in the commit. Sprawl does not count files without an extension
in some configurations, so check the report before changing the budget.

### Why does a new worktree write to the system temp directory?

`git worktree add` copies tracked files only. The ignored `.env.just` stays in
the main checkout, so the new worktree has no `BUILD_SCRATCH_ROOT` and its
tests write to the system temp directory. On a machine where `/tmp` is a
memory-backed tmpfs with a per-user quota, a few parallel gates can fill it
and stop every tool that needs a temp file.

Copy `scripts/copy-build-scratch-env` from Agent Practice Builds next to the
scratch scripts, add the `install-worktree-hook` recipe, and run
`just install-worktree-hook` once per clone. The recipe stores a
`post-checkout` hook in the repository's git config, which every worktree of
the clone shares. The hook runs the main checkout's copy of the script, so a
worktree on an older branch without the script still gets `.env.just`. When
the main checkout lacks the script, the hook does nothing and checkout still
succeeds. `git worktree add --no-checkout` runs no `post-checkout` hook, so
afterward check out the files, then run `scripts/copy-build-scratch-env 0000000000000000000000000000000000000000 HEAD 1`
in the new worktree by hand, or copy the file. A clone made with
`--separate-git-dir` gets no copy either, because git then lists the git
directory, not the checkout, as the main worktree; copy the file by hand there.

The script copies `.env.just` only into a new worktree, only when the target
is missing, and only when git ignores it there. It never overwrites a file and
never fails a checkout. It sits beside the hooks that pre-commit installs in
`.git/hooks`, because git runs configured hooks in addition to those.

Check it in a throwaway worktree: confirm `.env.just` arrived, then run the
test recipe and confirm its run directory is under `BUILD_SCRATCH_ROOT`.

### When can the hook suggest a focused test command?

A host receives `uv run python3 -m pytest -k 'one or two' -v`. In the
host-event fixture, the project marks a variadic recipe named
`verify-tests`. Use the marked name and preserve the selector as one
argument. The expected suggestion is `just verify-tests -k 'one or two' -v`.
If the justfile contains two marked entries, omit the suggestion. This
forgoes a reminder until the mapping is clear and avoids guessing which
recipe the contributor intended. Run `just test` in this checkout.
The host-event tests check the quoted suggestion across four payload
shapes and check for an empty response with a duplicated mapping.

### Does a passing consumer test prove the provider ships the named skill?

Agent Practice Architecture sends a standalone PlantUML request to Agent
Practice Diagramming. Architecture's `test_diagram_handoff` checks that
its drawing reference contains three qualified skill names. Its package
check also resolves local Markdown links. A provider can rename a skill
while both consumer checks still pass.

For a Codex handoff, check the consumer text against the provider's plugin
name and shipped skill names. This small check costs a read of the provider
revision. It answers whether the documented names match that package.
Rendering a diagram or loading the plugin in a host requires a separate test.

To repeat this case, start in the Builds checkout with sibling Git checkouts
named `agent-practice-architecture` and `agent-practice-diagramming`. Use
Linux with Git, tar, Bash, Python 3, just, uv, and access to pytest through
uv. The sample reads each checkout's fetched `origin/master`. It creates a temporary copy
of Architecture so its tests and dependency cache stay in the Builds checkout.

```python
import json
import os
from pathlib import Path
import subprocess
import tempfile

consumer = Path("../agent-practice-architecture").resolve()
provider = Path("../agent-practice-diagramming").resolve()
consumer_rev = "origin/master"
provider_rev = "origin/master"

def provider_file(path):
    return subprocess.check_output(
        ["git", "-C", provider, "show", f"{provider_rev}:{path}"], text=True
    )

with tempfile.TemporaryDirectory(dir=".") as temp:
    root = Path(temp).resolve()
    archive = subprocess.check_output(["git", "-C", consumer, "archive", consumer_rev])
    subprocess.run(["tar", "-xC", root], input=archive, check=True)
    env = dict(os.environ, TMPDIR=str(root), UV_CACHE_DIR=str(root / ".uv-cache"),
               UV_PYTHON_DOWNLOADS="never")
    env.pop("BUILD_SCRATCH_ROOT", None)
    selector = "plugin/tests/test_diagram_handoff.py::test_diagram_handoff"
    subprocess.run(["just", "test", selector], cwd=root, env=env, check=True)

    manifest = json.loads(provider_file("plugin/.codex-plugin/plugin.json"))
    plugin = manifest["name"]
    skills = Path("plugin") / manifest["skills"]
    reference = root / "plugin/skills/design-a-user-flow/references/drawing-designs.md"
    handoff = reference.read_text()
    for skill in ("explain-with-plantuml", "illustrate-doc", "scan-diagrams"):
        assert f"`{plugin}:{skill}`" in handoff
        frontmatter = provider_file(skills / skill / "SKILL.md").split("---", 2)[1]
        assert f"name: {skill}" in frontmatter.splitlines()
        print(f"Matched {plugin}:{skill}")
```

Use `python3` with assertions enabled. Expect the focused tests to
pass, and three matched names. If the provider revision is
unavailable, record the consumer result and leave the package match
unverified. Keep this comparison in the handoff when a change affects the
shared names.

### Can a host and its project migrate on different days?

The Builds rename changed the comment a project's justfile uses to opt
into pytest reminders. The host supplies the hook and the repository
supplies the comment. Check all four pairs before deciding whether their
owners need a coordinated switch. These results use a Codex-shaped shell
event for `pytest -k one -q` and one marked recipe named `verify-tests`.

| Hook revision | Project marker | Hook output |
| --- | --- | --- |
| `c7f27df` | `# agentic-builds: pytest` | Suggests `just verify-tests -k one -q` |
| `c7f27df` | `# agent-practice-builds: pytest` | Empty |
| `5166362` | `# agentic-builds: pytest` | Empty |
| `5166362` | `# agent-practice-builds: pytest` | Suggests `just verify-tests -k one -q` |

To repeat the check, use a disposable pytest project with two tests named
`test_one` and `test_other`. Set `set positional-arguments` in its justfile.
Put the indicated comment immediately above `verify-tests *args:` and have
that recipe run the project's pytest command with `"$@"`. From the Builds
checkout, export each hook with `git show REV:plugin/hooks/remind.py`,
substituting the revision from the table and redirecting stdout to a file.
From the fixture directory, pipe the following event to `python3 -I` with
the exported hook path as its script argument.

```json
{"tool_input":{"cmd":"pytest -k one -q"}}
```

In every pairing, also run `just verify-tests -k one -q`. Expect one pass
and one deselection. Teams can stagger the updates if they can use that
explicit command while the reminder is quiet. Teams that rely on the hint
should change the registration and marker together and verify the suggestion
in a fresh session. This fixture exercises hook output and argument forwarding.

## Layer 3 runtime smoke recipes (`just smoke`)

Static checks and mocked unit tests do not prove the built artifact actually runs. Expose a `smoke` recipe whenever a repo ships a CLI, service, or desktop/web UI, and include it in `just ci` whenever it is fast and hermetic.

### CLI or installer smoke

```just
[doc("Run end-to-end CLI smoke checks against a disposable temp dir.")]
smoke:
    bash tests/smoke.bash
```

Run the real compiled binary or entrypoint inside a `mktemp -d` sandbox, assert exit status and real stdout/stderr, and clean up with `trap 'rm -rf -- "$tmp"' EXIT`.

### Web or HTTP service smoke

```just
[doc("Start the local service on an ephemeral port and run health + Playwright smoke checks.")]
smoke:
    sh scripts/smoke-web.sh
```

Bind to `127.0.0.1:0` (ephemeral port), wait for `/health`, exercise one critical user journey via `curl` or headless Playwright, and terminate the server in `trap`.

### Desktop GUI app smoke (`gui-sandbox`)

```just
[doc("Launch the built app inside gui-sandbox and verify it renders and exits cleanly.")]
smoke:
    sh scripts/smoke-gui.sh
```

Start inside `gui-sandbox` (never the live desktop session), point writable paths at scratch, verify the window appears and responds, and run `gui-sandbox down` in `trap`.

Exception: after an explicit live install that passed its isolated-install receipt, take a read-only capture of the live surface: screenshots, logs and state queries only. Send no input, reload, restart, config write or property-UI run to the live session.

## Verify an installed copy (`just verify-install`)

Run the repo's real installer in isolation and start the real runtime there. Ship a `just verify-install` recipe outside `just ci`, since the recipe needs a desktop sandbox or a container and its image. An installer that ships both a plugin and user units runs both flows.

Run from a clean commit. Use `verification-receipt record --stage sandbox-install --surface <feature-slug> --install-kind <kind> --step install -- <wrapped installer>` for the install. Use `verification-receipt record --append <receipt> --step <name> -- <command>` for later steps. Place `--artifact <path>` or `--capture-stdout` before `--` to preserve evidence. Keep receipts, screenshots and logs out of Git.

After the install, require exit 0 from `check-live-links` for the scratch HOME. The scratch target does not inherit the live allow file. Review `pip install -e`, `npm link`, tool-specific hook directories and units outside `~/.config/systemd/user` manually. Call tools by name in installers. An absolute path such as `/usr/bin/systemctl` bypasses the GUI sandbox's shim.

### Omarchy plugin in gui-sandbox

1. Copy the shell tree the live bar uses into scratch. Pass `--runtime-source <shell-tree> --runtime-copy <shell-copy>` when starting the receipt. This records the source path, commit, dirty state and copy path.
2. Start `gui-sandbox up` and use its ID throughout. Arrange `gui-sandbox down <id>` in a `trap`.
3. Install with `gui-sandbox env-home <id> <scratch-home> -- ./install.sh --bar-only`. This sets HOME, the XDG paths and the sandbox session addresses. The shim logs calls to `systemctl` by name to `<scratch-home>/systemctl.log`. Use the scratch HOME even when the XDG directories are already private, because the shell finds plugins under HOME.
4. Record `link-check` with `check-live-links home <scratch-home> --repo <repo>`.
5. Record `launch` with `gui-sandbox launch <id> --home <scratch-home> -- quickshell -n -p <shell-copy>`. Use the shell's own plugin loader. Feed fixtures through a documented test hook and leave the installed copy intact.
6. Record `validate` by running `omarchy plugin validate` against the installed copy in the sandbox. Capture a screenshot with `gui-sandbox exec <id> -- grim <path>`, attach it to the receipt and keep the shell log.

### User units and CLI in rootless Podman

1. Start the pinned Arch image with `podman run --systemd=always`, with systemd as PID 1 and lingering enabled for the unprivileged `tester` user. Copy in a clean checkout at the receipt commit with its Git metadata and the same repository directory name as on the host. Give `tester` ownership.
2. Run the receipt recorder from that checkout inside the container. Wrap the installer and each recorded command with `systemd-run --machine=tester@.host --user --pipe --wait -- <command>` so it reaches the container's user bus.
3. Run `systemd-analyze --user verify` on each installed unit, where the installed binaries are available. For each unit the installer enabled, record `systemctl --user start <unit>` as a separate `start` step. Then record `systemctl --user show -p Result,ExecMainStatus <unit>` as `unit-start` with `--capture-stdout`. Check for `Result=success` and a successful exit status. For a CLI, record a `smoke` step that runs the installed command.
4. Record `link-check` with `check-live-links home /home/tester` inside the container. Mark checks that require host-only resources such as the GPU or a data disk as `Unrun (<reason>)`. Keep live paths out of the container.
5. Copy the receipt and its artifact directory to the corresponding paths in the host receipt store before removing the container. The store is under `${XDG_STATE_HOME:-$HOME/.local/state}/agent-practice/receipts/`.

### Host config in gui-sandbox

1. Use `gui-sandbox up --seed <path> --hypr-include <file>` to copy needed config into the sandbox and load the Hyprland config it depends on. Arrange `gui-sandbox down <id>` in a `trap`.
2. Record the install through `gui-sandbox env-home` so the installer writes to the private `XDG_CONFIG_HOME`. Record `link-check` for the same scratch HOME.
3. Exercise the config in the real runtime inside the sandbox. Launch the affected app there when the config targets an app. For compositor config, exercise the affected bind or rule in the nested compositor. Record the screenshot with `gui-sandbox exec <id> -- grim <path>` and attach it to the receipt.

Root and system installers need a VM and fall outside these recipes.

### Install live explicitly and capture the result

Run `just install` or `./install.sh` as a separate, approved step. The installer applies the live precondition only when the target HOME matches the real home from `getent passwd "$USER"`. Before writing to that target, it must:

1. Refuse a nonempty `git status --porcelain`.
2. Refuse if `verification-receipt` is missing from PATH.
3. Run `verification-receipt verify --repo . --sha HEAD --base <installed-sha>`. Read the installed SHA from install state. On first install, use the empty tree from `git hash-object -t tree /dev/null`. Stop on a nonzero exit, show the verifier's output and tell the operator to run `just verify-install` at the commit they intend to install.

A passing receipt can carry to a later commit when the receipt's commit is an ancestor and the verifier finds no change to the surface paths. Record the explicit install as `live-install` and its read-only capture as `live-capture`. The verifier checks `sandbox-install` receipts. Cite the two live receipts by path as evidence.

- For a plugin, use `grim` to capture the bar and any popup the owner opened. Keep the shell log since the install. Send no reload, `--set` or synthetic input.
- For user units, query `systemctl --user show` and `systemctl --user list-timers`. After the next scheduled run, collect `journalctl --user -u <unit> --since <install-time>`.
- For host config, capture the affected surface and read its state with `hyprctl` queries. Send no reload or keyword writes.

Compare the live capture with the approved sandbox screenshot when the surface has one. Use judgment because live data can differ. Include the capture and observed differences in the install brief.

## Verify a systemd user install in rootless Podman

Run the real installer against the container's own systemd user manager. Put the flow in
`just verify-install`, outside `just ci`, because it needs rootless Podman with cgroup v2 and
an Arch image. Keep the container free of host mounts, including the host HOME and session bus.

Build the ephemeral verification image inside the same trapped script using `--layers=false --force-rm`,
and remove its `$image` ID in the `EXIT` trap after removing the container. Rootless Podman stores
unnamed images and intermediate overlay layers under `~/.local/share/containers/storage/overlay`,
where leftover layers can cause host backups (such as `restic-backup.service`) to fail. Removing
only the ephemeral `$image` ID preserves the pinned Arch base image for subsequent runs and avoids
interfering with concurrent builds.

1. From the consuming repo root, run the following as a shell script. Set `builds` to the path of a
   Builds checkout, `surface` to the feature doc basename without `.md`, and `runtime_packages` to
   the consuming repo's space-separated Arch package names (passed as `RUNTIME_PACKAGES` to the
   Containerfile, which pins the official Arch base for x86-64 and adds systemd, uv, and the
   verification commands). List the installed services and timers on the `set --` line, including
   each timer's paired service. Report a unit that needs a host resource such as the GPU or
   a data disk as `Unrun (<reason>)` and leave it out of the list.

   Use an installer entry point that can run by absolute path from the tester's home. The Git
   bundle keeps the commit and its metadata available to the installer and receipt recorder.
   The recorder runs as container root to open the tester's bus. The user manager runs the
   installer and checks as `tester`.

   ```sh
   set -eu
   : "${builds:?Set builds to the path of an agent-practice-builds checkout}"
   surface=example
   runtime_packages='just'
   set -- example.service example.timer
   repo=$(basename "$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")")
   sha=$(git rev-parse HEAD)
   test -z "$(git status --porcelain)"
   test "$(podman info --format '{{.Host.Security.Rootless}}')" = true
   scratch=$(mktemp -d)
   image=
   container=
   cleanup() {
       result=$?
       if [ -n "$container" ]; then podman rm --force "$container" || result=1; fi
       if [ -n "$image" ]; then podman rmi "$image" || result=1; fi
       rm -rf -- "$scratch" || result=1
       exit "$result"
   }
   trap cleanup EXIT
   trap 'exit 1' HUP INT TERM

   image=$(podman build --quiet --layers=false --force-rm \
       --build-arg "RUNTIME_PACKAGES=$runtime_packages" \
       --file "$builds/containers/systemd-user/Containerfile" "$builds")

   git bundle create "$scratch/source.bundle" HEAD
   container=$(podman run --detach --pull=never --systemd=always "$image")
   podman exec "$container" timeout 30 sh -c '
       until systemctl start systemd-logind.service; do sleep 1; done
   '
   uid=$(podman exec "$container" id -u tester)
   podman exec "$container" systemctl start "user-runtime-dir@$uid.service"
   podman exec "$container" sh -ec '
       # The user manager needs this path for a socket. Some systemd builds create a directory here.
       if [ -d "$1/notify" ]; then rmdir "$1/notify"; fi
       install -d -o tester -g tester "$1"
   ' sh "/run/user/$uid/systemd"
   podman exec "$container" loginctl enable-linger tester
   podman exec "$container" systemctl start "user@$uid.service"

   checkout="/home/tester/$repo"
   podman exec --interactive --user tester "$container" sh -c '
       set -eu
       cat > /tmp/source.bundle
       git init -q "$1"
       git -C "$1" fetch -q /tmp/source.bundle HEAD
       git -C "$1" checkout -q --detach "$2"
   ' sh "$checkout" "$sha" <"$scratch/source.bundle"

   record() {
       podman exec --workdir "$checkout" --env XDG_STATE_HOME=/tmp/receipt-state \
           --env GIT_CONFIG_COUNT=1 --env GIT_CONFIG_KEY_0=safe.directory \
           --env GIT_CONFIG_VALUE_0="$checkout" \
           "$container" verification-receipt record "$@"
   }
   receipt_dir="agent-practice/receipts/$repo/$sha"
   receipt="sandbox-install--$surface"
   inside="/tmp/receipt-state/$receipt_dir/$receipt.json"
   append() {
       record --append "$inside" "$@"
   }

   record --stage sandbox-install --surface "$surface" --install-kind systemd-user --step install \
       -- systemd-run --machine=tester@.host --user --pipe --wait -- "$checkout/install.sh"
   for unit; do
       append --step unit-verify -- systemd-run --machine=tester@.host --user --pipe --wait -- \
           systemd-analyze --user verify "/home/tester/.config/systemd/user/$unit"
       append --step start -- systemd-run --machine=tester@.host --user --pipe --wait -- \
           systemctl --user start "$unit"
       case "$unit" in
           *.timer)
               append --step timer-active -- systemd-run --machine=tester@.host --user --pipe --wait -- \
                   systemctl --user is-active "$unit"
               ;;
           *.service)
               status=$(append --step unit-start --capture-stdout -- \
                   systemd-run --machine=tester@.host --user --pipe --wait -- \
                   systemctl --user show -p Result -p ExecMainStatus "$unit")
               printf '%s\n' "$status"
               printf '%s\n' "$status" | grep -qx 'Result=success'
               printf '%s\n' "$status" | grep -qx 'ExecMainStatus=0'
               ;;
       esac
   done
   append --step link-check -- systemd-run --machine=tester@.host --user --pipe --wait -- \
       check-live-links home /home/tester

   podman cp "$container:$inside" "$scratch/"
   podman cp "$container:/tmp/receipt-state/$receipt_dir/$receipt" "$scratch/"
   state="${XDG_STATE_HOME:-$HOME/.local/state}/$receipt_dir"
   mkdir -p "$state"
   cp -R "$scratch/$receipt" "$state/"
   cp "$scratch/$receipt.json" "$state/"
   ```

2. Verify the receipt on the host with `verification-receipt verify --repo . --sha "$sha"
   --base <installed-sha>`. Use the empty tree as the base for a first install. The receipt needs
   a passing service status. Starting a timer's paired service directly lets the recipe check it
   without waiting for the schedule.

## Gate parallel builds on CPU load (`wait-for-cpu`)

`wait-for-cpu` puts heavy commands in a host-wide build queue. At most N run at once (default 3), higher priority goes first, equal priority goes in arrival order, and a job starts only when RAM covers its expected peak. No timeout ever runs a queued job early.

When setting up or upgrading a repository, add `_wait-cpu` as a prerequisite of `test`, `typecheck`, `check`, and `ci`. Install the helpers from this repository with `just install-cpu-gate` or `./install.sh`. Both copy `wait-for-cpu`, `build-queue`, `build_queue.py`, and `heavy_lane.py` into `~/.local/bin`, beside `clean-scratch` and `clean_scratch.py`. The four queue files must stay together.

```just
set shell := ["sh", "-eu", "-c"]
set positional-arguments

_wait-cpu:
    @if command -v wait-for-cpu >/dev/null 2>&1; then wait-for-cpu; fi

test *args: _wait-cpu
    cargo test "$@"

typecheck: _wait-cpu
check: _wait-cpu
ci: _wait-cpu check
```

`just` runs `_wait-cpu` once per invocation. If `wait-for-cpu` is absent from `PATH`, the recipe does nothing.

### How long a slot stays held

The slot belongs to the process that will run the heavy work, called the anchor:

- Under `just`, the anchor is the outermost `just` run that called `_wait-cpu`. The slot stays held until that `just` exits, so `just ci` holds one slot for the whole gate.
- In a shell such as `sh -c 'wait-for-cpu && just ci'`, the anchor is that shell. A shell running a script, such as `bash build.sh`, is the anchor too.
- With `wait-for-cpu -- COMMAND`, COMMAND runs in the slot, and `wait-for-cpu` exits with COMMAND's status.
- A bare `wait-for-cpu`, run as its own agent command or typed in a terminal, waits its turn and then keeps a claim for 60 seconds. The next `wait-for-cpu` from the same agent or terminal, such as the one in `_wait-cpu`, takes over the claim. An unused claim expires.

A `wait-for-cpu` under a process that already anchors a slot returns at once, even while it waits in line, so `wait-for-cpu && just ci` and a recipe that runs a nested `just` do not deadlock. A detached holder process keeps the slot's `flock`. When the holder or the anchor dies, the kernel frees the slot with no cleanup.

An anchored slot also releases when its anchor has no work descendants for `idle_anchor_seconds`, 300 seconds by default. The anchor keeps running. New work descendants reset the idle timer. Set `BUILD_QUEUE_IDLE_ANCHOR_SECONDS` to override the host setting; the minimum is 0.1 seconds.

### Priority, RAM and the CPU gate

Priority comes from the optional `[priority]` table in `${XDG_CONFIG_HOME:-$HOME/.config}/agent-ops/config.toml`. Values are `high`, `normal` or `low`. A repository name wins over its division, and then over the division's parents from `[divisions.<name>].parent`. The repository is `AGENT_OPS_REPO` when set, otherwise the main checkout's folder name, so worktrees share it. A waiting job rises one level for every 30 minutes it waits.

Each job has a RAM estimate per repository and command class, such as `web-app|test`. The holder measures the job's peak anonymous RAM, summed over its process tree. The estimate is the largest of the last five peaks plus 10%. With no history it is `default_peak_gib`. The first job in line starts when `MemAvailable`, minus the growth still expected from running jobs, covers its estimate. A job waiting for RAM holds back the jobs behind it, so it cannot starve. When no slot is held, the first job starts anyway.

Set the queue in `${XDG_CONFIG_HOME:-$HOME/.config}/agent-practice/host.toml`. Every key is optional:

```toml
[build_queue]
slots = 3
default_peak_gib = 11
margin_gib = 4        # caps estimates at MemTotal minus this
cpu_gate_pct = 0      # above 0, also wait until the 1-minute load average is below this share of the cores
idle_anchor_seconds = 300 # release an anchored slot after this long without work descendants
```

### Flags and status

- `--lane LANE` selects the queue lane: `normal` (default) or `heavy` (single-holder host-wide `flock` on `heavy-check.lock`). `--heavy` is a short alias for `--lane heavy`. A heavy caller waits for `heavy-check.lock` in aged-priority then arrival order before requesting a normal queue slot, so waiting heavy jobs do not block normal slots. Once held, it acquires one normal slot and respects the RAM check. Nested `--lane heavy` calls under the same anchor pass through without deadlock, and live holders are never cancelled.
- `--threshold PCT` turns on the CPU gate for this call.
- `--max-wait SEC` with `--fail-on-timeout` exits `124` after SEC seconds without running anything. Without `--fail-on-timeout`, the call waits as long as it takes.
- `--window` and `--poll` are accepted for old recipes and ignored.
- `--no-queue` runs at once without a slot.
- `--status`, or `build-queue status`, prints each held slot, each waiter, and the `heavy_lane` holder and waiters, with repository, command class, priority and time held or waited. Add `--json` for JSON.
- `build-queue release SLOT`, `build-queue release heavy` (or `build-queue release --lane heavy`), or `wait-for-cpu --release SLOT|heavy`, verifies the holder and asks it to release that lock. The work continues, so check status and release only a lock that no longer needs to limit concurrent work.

While it waits, `wait-for-cpu` prints one stderr line a minute with its position and what it waits for. When the state folder `${XDG_STATE_HOME:-$HOME/.local/state}/build-queue` cannot be set up, or `/proc` does not show the caller, it warns once and runs unqueued. A failure after that, such as a full disk, exits 1 without running anything. A holder that fails writes the reason to `holder-errors.log` in that folder.
