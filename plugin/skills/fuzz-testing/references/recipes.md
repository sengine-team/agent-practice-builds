# Fuzz recipe fragments

Merge these fragments into the project's justfile. Keep `fuzz` out of `check` and `test`. Make `fuzz` depend on `_wait-cpu`. Route corpora and artifacts through the project's scratch wrapper when that guidance applies.

LibFuzzer fragments use a 60-second or 100000-iteration cap. Hypothesis uses `max_examples`. `fast-check` uses `numRuns`. Change the numbers only when the project records a different cap.

## Shared `fuzz` entry

```just
# Bounded fuzzing. Keep out of check and test.
fuzz *args: _wait-cpu
    just fuzz-rs "$@"
```

Replace `fuzz-rs` with the language recipe the repository has. A polyglot repository keeps `fuzz *args` and forwards `"$@"`:

```just
fuzz *args: _wait-cpu
    just fuzz-rs "$@"
    just fuzz-py "$@"
```

Scratch helper used by the fragments below:

```sh
scratch=${BUILD_SCRATCH_ROOT:-${TMPDIR:-/tmp}}
mkdir -p "$scratch/fuzz-corpus" "$scratch/fuzz-artifacts"
```

## Rust: cargo-fuzz and proptest

Install `cargo-fuzz` with `cargo install cargo-fuzz --locked`. Add `proptest` as a dev-dependency for structured inputs.

```just
# Bounded cargo-fuzz run. Keep out of check and test.
fuzz-rs *args: _wait-cpu
    #!/bin/sh
    set -eu
    command -v cargo-fuzz >/dev/null || { echo "install cargo-fuzz" >&2; exit 1; }
    scratch=${BUILD_SCRATCH_ROOT:-${TMPDIR:-/tmp}}
    mkdir -p "$scratch/fuzz-corpus" "$scratch/fuzz-artifacts"
    target=${1:-parse}
    if [ "$#" -gt 0 ]; then
        shift
    fi
    cargo fuzz run "$target" "$scratch/fuzz-corpus" -- -max_total_time=60 -runs=100000 \
        -artifact_prefix="$scratch/fuzz-artifacts/" "$@"
```

Keep `proptest` cases inside the normal test recipe. Set `PROPTEST_CASES` only when the default case count is too small for a property the parser needs.

Replay committed crash seeds with a unit test that reads `fuzz/crashes/<target>/` and calls the same function the fuzz target calls.

## C and C++: libFuzzer with a CMake preset

Use a CMake preset that builds the fuzz target with libFuzzer, ASan, and UBSan. Keep that preset separate from the ordinary build. The recipe needs both a configure preset and a build preset named `fuzz`.

```json
{
  "version": 6,
  "configurePresets": [
    {
      "name": "fuzz",
      "binaryDir": "${sourceDir}/build-fuzz",
      "cacheVariables": {
        "CMAKE_C_COMPILER": "clang",
        "CMAKE_CXX_COMPILER": "clang++",
        "CMAKE_C_FLAGS": "-fsanitize=fuzzer,address,undefined -fno-sanitize-recover=undefined",
        "CMAKE_CXX_FLAGS": "-fsanitize=fuzzer,address,undefined -fno-sanitize-recover=undefined"
      }
    }
  ],
  "buildPresets": [
    {
      "name": "fuzz",
      "configurePreset": "fuzz"
    }
  ]
}
```

```just
# Bounded libFuzzer run. Keep out of check and test.
fuzz-cpp *args: _wait-cpu
    #!/bin/sh
    set -eu
    command -v cmake >/dev/null || { echo "install cmake" >&2; exit 1; }
    command -v clang >/dev/null || { echo "install clang" >&2; exit 1; }
    scratch=${BUILD_SCRATCH_ROOT:-${TMPDIR:-/tmp}}
    mkdir -p "$scratch/fuzz-corpus" "$scratch/fuzz-artifacts"
    cmake --preset fuzz
    cmake --build --preset fuzz
    binary=${1:-fuzz_target}
    if [ "$#" -gt 0 ]; then
        shift
    fi
    "./build-fuzz/$binary" -max_total_time=60 -runs=100000 \
        -artifact_prefix="$scratch/fuzz-artifacts/" \
        "$scratch/fuzz-corpus" "$@"
```

Replay committed seeds by running that same binary on each file in `fuzz/crashes/<target>/` from the normal test recipe, without `-max_total_time`.

## Python: Hypothesis

Add Hypothesis as a test-only dependency, for example `uv add --dev hypothesis`. Keep the MPL-2.0 license notice with the project's third-party notices. Keep the project's Python wrapper. The fragment below uses `uv run --locked`. A project without uv substitutes its own runner.

Put campaign tests in `tests/fuzz/`. Exclude that directory from the normal test recipe, for example `pytest --ignore=tests/fuzz`. Put crash-seed replay in a collected path such as `tests/test_fuzz_crashes.py`.

```just
# Bounded Hypothesis fuzz run. Keep out of check and test.
fuzz-py *args: _wait-cpu
    #!/bin/sh
    set -eu
    uv run --locked python3 -c 'import hypothesis' >/dev/null 2>&1 || { echo "install hypothesis" >&2; exit 1; }
    scratch=${BUILD_SCRATCH_ROOT:-${TMPDIR:-/tmp}}
    mkdir -p "$scratch/fuzz-artifacts"
    export HYPOTHESIS_DATABASE_FILE="$scratch/fuzz-artifacts/hypothesis.db"
    if command -v timeout >/dev/null 2>&1; then
        timeout 60 uv run --locked pytest tests/fuzz --hypothesis-seed=0 --maxfail=1 "$@"
    else
        uv run --locked pytest tests/fuzz --hypothesis-seed=0 --maxfail=1 "$@"
    fi
```

Set `max_examples=200` on the campaign tests. That iteration cap still applies when `timeout` is missing.

Atheris is not the default. Atheris 3.1.0 is documented for CPython 3.11 through 3.14, not 3.15. The 3.1.0 wheels published on PyPI are CPython 3.12, 3.13, and 3.14.

## TypeScript and JavaScript: fast-check

Add `fast-check` as a development dependency and pin it in the lockfile.

Put campaign tests in `tests/fuzz/`. Exclude that directory from the normal test recipe, for example `npx vitest run --exclude tests/fuzz`. Put crash-seed replay in ordinary unit tests that `just test` already runs.

```just
# Bounded fast-check run. Keep out of check and test.
fuzz-ts *args: _wait-cpu
    #!/bin/sh
    set -eu
    test -f node_modules/fast-check/package.json || { echo "install fast-check" >&2; exit 1; }
    scratch=${BUILD_SCRATCH_ROOT:-${TMPDIR:-/tmp}}
    mkdir -p "$scratch/fuzz-artifacts"
    if command -v timeout >/dev/null 2>&1; then
        timeout 60 npx vitest run tests/fuzz --reporter=dot "$@"
    else
        npx vitest run tests/fuzz --reporter=dot "$@"
    fi
```

Set `numRuns` on each property, for example `fc.assert(property, { numRuns: 1000 })`.

Use `jazzer.js` only as an opt-in coverage-guided parser fuzzer. Pin 4.0.0. Upstream open-source maintenance stopped at that version. Keep `fast-check` as the primary tool.
