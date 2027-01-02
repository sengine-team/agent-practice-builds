---
name: strict-cpp-checks
description: Use when configuring or auditing C/C++ check stacks (Clang 23 -Wlifetime-safety-all, clang-tidy, clang-format, clang-query, ast-grep, ctest, sanitizers) and justfile recipes. Not for day-to-day C++ edits or fixing warnings under an existing gate (use writing-cpp).
---

# Strict C and C++ checks

Format-check, compile with Clang lifetime warnings as errors, run clang-tidy, structural matchers, tests, and sanitizers. Load `setup-strict-checks` first for the shared justfile conventions.

## Tools and versions

Use Clang 23 or later. Clang 23.1.5 accepts `-Wlifetime-safety-all`, the umbrella for lifetime-safety warnings, suggestions, and validations. A misspelled `-Wlifetime-safety-al` fails with `-Wunknown-warning-option`. Lifetime warnings print and still exit 0 unless they are errors: pass `-Werror=lifetime-safety-all` or `-Werror`.

| Check | Tool | What it catches |
| --- | --- | --- |
| Format | `clang-format --dry-run -Werror` | Formatting drift |
| Compile | `clang` / `clang++` with `-Werror -Wall -Wextra -Wconversion -Wlifetime-safety-all` | Warnings, dangling returns, use-after-scope |
| Tidy | `clang-tidy --warnings-as-errors='*'` | bugprone, analyzer, and project checks |
| Matchers | `clang-query -p <build>` | Project AST patterns |
| Structural rules | `ast-grep scan` | Patterns that do not need a compilation database |
| Tests | `ctest --output-on-failure --no-tests=error` | Failing tests, and a suite with no tests |
| Sanitizers | ASan + UBSan with `-fno-sanitize-recover=undefined` | Use-after-free, undefined behavior that exits 0 without that flag |

Pin the Clang toolchain in the project's compiler docs or CI image. clang-tidy needs `compile_commands.json` from a Clang configure (`CMAKE_EXPORT_COMPILE_COMMANDS=ON`). A GCC database can carry flags clang-tidy rejects.

CMake 3.26 or later provides `ctest --no-tests=error`. Plain `ctest` exits 0 when it finds no tests.

## Configuration

`.clang-format`: keep the project's style. The gate runs `--dry-run -Werror` and never rewrites files.

`.clang-tidy`:

```yaml
Checks: >
  -*,
  bugprone-*,
  clang-analyzer-*,
  cppcoreguidelines-*,
  performance-*,
  portability-*
WarningsAsErrors: '*'
HeaderFilterRegex: '.*'
```

Keep `NOLINT` comments named, scoped, and reasoned. Do not add `-Wno-` flags to pass the gate.

`clang-query` reads matcher commands from `clang-query.txt`, one command per line, and needs `-p` pointing at the build with `compile_commands.json`.

ast-grep uses the same `sgconfig.yml` layout as the HTML skill. C++ rules set `language: Cpp`.

Sanitizer builds use a separate directory. Never mix sanitizer objects with the ordinary build.

## Existing repositories

1. Count findings from format, the strict compile, clang-tidy, and ctest before changing code.
2. Fix lifetime and conversion warnings rather than disabling `-Wlifetime-safety-all`.
3. Add `compile_commands.json` before turning on clang-tidy or clang-query.
4. For a large warning backlog, follow the router's baseline and ratchet section.

## justfile recipes

Heavy compiles run through the project's build-scratch wrapper when that guidance applies. Check recipes never write source files.

```just
format-check-cpp:
    #!/bin/sh
    set -euf
    command -v clang-format >/dev/null || { echo "install clang-format" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.c' '*.h' '*.cc' '*.cpp' '*.cxx' '*.hpp' '*.hh')
    [ "$#" -gt 0 ] || { echo "format-check-cpp: no tracked C or C++ files" >&2; exit 1; }
    clang-format --dry-run -Werror "$@"

lint-cpp: lint-cpp-compile lint-cpp-tidy lint-cpp-query lint-cpp-ast

lint-cpp-compile:
    #!/bin/sh
    set -euf
    command -v clang++ >/dev/null || { echo "install clang 23 or later" >&2; exit 1; }
    clang++ --version | grep -q 'clang version 23' || { echo "install clang 23 or later" >&2; exit 1; }
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.c' '*.cc' '*.cpp' '*.cxx')
    [ "$#" -gt 0 ] || { echo "lint-cpp-compile: no tracked C or C++ sources" >&2; exit 1; }
    for f in "$@"; do
        case $f in
            *.c) clang -Werror -Wall -Wextra -Wconversion -Wlifetime-safety-all -c "$f" -o /dev/null ;;
            *) clang++ -std=c++20 -Werror -Wall -Wextra -Wconversion -Wlifetime-safety-all -c "$f" -o /dev/null ;;
        esac
    done

lint-cpp-tidy:
    #!/bin/sh
    set -euf
    command -v clang-tidy >/dev/null || { echo "install clang-tidy" >&2; exit 1; }
    test -f compile_commands.json -o -f build/compile_commands.json || { echo "configure with CMAKE_EXPORT_COMPILE_COMMANDS=ON" >&2; exit 1; }
    db=.
    test -f build/compile_commands.json && db=build
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.c' '*.cc' '*.cpp' '*.cxx')
    [ "$#" -gt 0 ] || { echo "lint-cpp-tidy: no tracked C or C++ sources" >&2; exit 1; }
    clang-tidy -p "$db" --warnings-as-errors='*' --quiet "$@"

lint-cpp-query:
    #!/bin/sh
    set -euf
    command -v clang-query >/dev/null || { echo "install clang-query" >&2; exit 1; }
    test -f clang-query.txt || { echo "lint-cpp-query: add clang-query.txt" >&2; exit 1; }
    db=.
    test -f build/compile_commands.json && db=build
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.c' '*.cc' '*.cpp' '*.cxx')
    [ "$#" -gt 0 ] || { echo "lint-cpp-query: no tracked C or C++ sources" >&2; exit 1; }
    clang-query -p "$db" -f clang-query.txt "$@"

lint-cpp-ast:
    #!/bin/sh
    set -euf
    command -v ast-grep >/dev/null || { echo "install ast-grep" >&2; exit 1; }
    test -f sgconfig.yml || { echo "lint-cpp-ast: add sgconfig.yml and rules/" >&2; exit 1; }
    ast-grep scan

test-cpp:
    #!/bin/sh
    set -eu
    command -v ctest >/dev/null || { echo "install ctest" >&2; exit 1; }
    ctest --test-dir build --output-on-failure --no-tests=error

test-sanitize-cpp:
    #!/bin/sh
    set -eu
    command -v cmake >/dev/null || { echo "install cmake" >&2; exit 1; }
    cmake -S . -B build-sanitize -DCMAKE_BUILD_TYPE=RelWithDebInfo \
        -DCMAKE_C_FLAGS="-fsanitize=address,undefined -fno-sanitize-recover=undefined" \
        -DCMAKE_CXX_FLAGS="-fsanitize=address,undefined -fno-sanitize-recover=undefined"
    cmake --build build-sanitize
    ctest --test-dir build-sanitize --output-on-failure --no-tests=error
```

A C++-only repository may compose these into bare `format-check`, `lint`, and `test`. Add `test-sanitize-cpp` to the composed gate after the sanitizer build passes. The router shows how to compose suffixed recipes into `check`. Keep `build/` and `build-sanitize/` out of git.

The compile recipe above checks each file in isolation. A CMake project should compile through its existing `build` recipe with the same warning flags in `CMAKE_C_FLAGS` and `CMAKE_CXX_FLAGS`, still with `-Werror`.

## Verify the gate fails

1. Run `just format-check-cpp lint-cpp test-cpp` and confirm it exits 0.
2. Return a `std::string_view` bound to a local `std::string`. Confirm `just lint-cpp-compile` reports `-Wlifetime-safety-return-stack-addr` and exits non-zero, then revert.
3. Mis-indent a function body. Confirm `just format-check-cpp` exits non-zero, then revert.
4. Run `just test-cpp` in a build with no tests and confirm `--no-tests=error` fails.
5. Run `just lint-cpp-tidy` with clang-tidy removed from `PATH` and confirm it prints `install clang-tidy` and fails.
6. Run the full gate and confirm it exits 0.
