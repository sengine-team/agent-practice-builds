# Just recipe examples

Wrap the commands the project already runs. Use the matching example and keep
the project's tools, flags, working directories, and output paths.

Pick a section for the tools in use. Merge its settings and recipes into the
project's justfile. Keep the project's default recipe first.

## List recipes and forward focused tests

Use a listing as the default when the project needs an entry point that
leaves files alone. This example assumes the project already uses
`python3 -m pytest`. Keep its environment wrapper if it has one.

```just
set shell := ["sh", "-eu", "-c"]
set positional-arguments

default:
    @just --list --unsorted

test *args:
    python3 -m pytest "$@"
```

Run `just` to see available recipes and `just test` to run the default
suite. Run `just test -k 'one or two' -v` to pass a selector containing
spaces. The variadic parameter and `"$@"` keep each shell argument intact.

If the project opts into the plugin's pytest reminder, put
`# agent-practice-builds: pytest` immediately above the existing variadic test
recipe. Keep its command, including any wrapper that sets up scratch space.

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

typecheck:
    uv run --locked basedpyright

test *args:
    uv run --locked pytest "$@"

check: lint format-check typecheck test

ci: check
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
setup:
    npm ci

lint:
    npm run lint:check

format-check:
    npm run format:check

format:
    npm run format

typecheck:
    npm run typecheck

test:
    npm test

build:
    npm run build

check: lint format-check typecheck test
```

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

test:
    cargo test --workspace --locked

build:
    cargo build --release --locked

install:
    cargo install --path . --locked

check: format-check lint test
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

test *args: build
    ctest --test-dir build --output-on-failure --no-tests=error "$@"

install prefix: build
    cmake --install build --prefix "$1"

check: test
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

test:
    bats tests

check: format-check lint test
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
```

Run `just agent-practice-sprawl` for the default check or `just agent-practice-sprawl --format json` when
another tool needs to read the result.

## Mixed repositories with package justfiles

Let each package own its commands, environment, and checks. Expose package
operations at the root when contributors or CI need them. This example
assumes both packages already provide `check` and the API provides a
variadic `test`. The delegated recipes resolve paths from their own
justfile directories.

```just
set positional-arguments

test-api *args:
    just --justfile services/api/justfile test "$@"

check-api:
    just --justfile services/api/justfile check

check-web:
    just --justfile frontend/justfile check

check: check-api check-web
```

Use `ci: check` when CI and the local gate run the same checks. If CI has a
different scope, give it its own dependencies.
