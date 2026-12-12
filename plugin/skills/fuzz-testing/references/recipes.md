# Fuzz recipe fragments

Merge these fragments into the project's justfile. The justfile needs `set positional-arguments` so extra `just fuzz` arguments reach the language recipes. Keep `fuzz` out of `check` and `test`. Make `fuzz` depend on `_wait-cpu`. When `BUILD_SCRATCH_ROOT` is set, re-execute through `scripts/with-build-scratch` so corpora and artifacts land in the private run directory. An empty `BUILD_SCRATCH_ROOT` fails the recipe.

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

Scratch helper used by the fragments below. Re-execute first when scratch is configured, then write under the private `$TMPDIR`:

```sh
if [ "${BUILD_SCRATCH_ROOT+x}" = x ]; then
    test -n "$BUILD_SCRATCH_ROOT" || { echo "BUILD_SCRATCH_ROOT is empty" >&2; exit 1; }
    if [ -z "${FUZZ_IN_SCRATCH:-}" ]; then
        test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
        FUZZ_IN_SCRATCH=1
        export FUZZ_IN_SCRATCH
        exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
    fi
fi
scratch=${TMPDIR:-/tmp}
mkdir -p "$scratch/fuzz-corpus" "$scratch/fuzz-artifacts"
```

## Rust: cargo-fuzz and proptest

Install `cargo-fuzz` with `cargo install cargo-fuzz --locked`. The default sanitizer-backed `cargo fuzz` path needs a nightly Rust toolchain. `--sanitizer none` can run on stable, but that mode skips sanitizer findings. Add `proptest` as a dev-dependency for structured inputs.

```just
# Bounded cargo-fuzz run. Keep out of check and test.
fuzz-rs *args: _wait-cpu
    #!/bin/sh
    set -eu
    if [ "${BUILD_SCRATCH_ROOT+x}" = x ]; then
        test -n "$BUILD_SCRATCH_ROOT" || { echo "BUILD_SCRATCH_ROOT is empty" >&2; exit 1; }
        if [ -z "${FUZZ_IN_SCRATCH:-}" ]; then
            test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
            FUZZ_IN_SCRATCH=1
            export FUZZ_IN_SCRATCH
            exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
        fi
    fi
    command -v cargo-fuzz >/dev/null || { echo "install cargo-fuzz" >&2; exit 1; }
    command -v rustup >/dev/null || { echo "install nightly rust toolchain" >&2; exit 1; }
    rustup run nightly rustc --version >/dev/null 2>&1 || { echo "install nightly rust toolchain" >&2; exit 1; }
    scratch=${TMPDIR:-/tmp}
    mkdir -p "$scratch/fuzz-corpus" "$scratch/fuzz-artifacts"
    target=${1:-parse}
    if [ "$#" -gt 0 ]; then
        shift
    fi
    cargo +nightly fuzz run "$target" "$scratch/fuzz-corpus" -- -max_total_time=60 -timeout=5 -runs=100000 \
        -artifact_prefix="$scratch/fuzz-artifacts/" "$@"
```

Keep `proptest` cases inside the normal test recipe. Set `PROPTEST_CASES` only when the default case count is too small for a property the parser needs.

Replay committed crash seeds with a unit test that reads `fuzz/crashes/<target>/` and calls the same function the fuzz target calls. Bound each replay so a hang seed fails instead of stalling `just test`.

## C and C++: libFuzzer with a CMake preset

Use a CMake preset that builds only fuzz targets with libFuzzer, ASan, and UBSan. Keep that preset separate from the ordinary build. The recipe needs both a configure preset and a build preset named `fuzz`. Build the named fuzz binary, not every target in the tree.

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
        "CMAKE_CXX_FLAGS": "-fsanitize=fuzzer,address,undefined -fno-sanitize-recover=undefined",
        "CMAKE_EXE_LINKER_FLAGS": "-fsanitize=fuzzer,address,undefined -fno-sanitize-recover=undefined",
        "CMAKE_SHARED_LINKER_FLAGS": "-fsanitize=fuzzer,address,undefined -fno-sanitize-recover=undefined"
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
    if [ "${BUILD_SCRATCH_ROOT+x}" = x ]; then
        test -n "$BUILD_SCRATCH_ROOT" || { echo "BUILD_SCRATCH_ROOT is empty" >&2; exit 1; }
        if [ -z "${FUZZ_IN_SCRATCH:-}" ]; then
            test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
            FUZZ_IN_SCRATCH=1
            export FUZZ_IN_SCRATCH
            exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
        fi
    fi
    command -v cmake >/dev/null || { echo "install cmake" >&2; exit 1; }
    command -v clang >/dev/null || { echo "install clang" >&2; exit 1; }
    command -v clang++ >/dev/null || { echo "install clang++" >&2; exit 1; }
    scratch=${TMPDIR:-/tmp}
    mkdir -p "$scratch/fuzz-corpus" "$scratch/fuzz-artifacts"
    cmake --preset fuzz
    binary=${1:-fuzz_target}
    cmake --build --preset fuzz --target "$binary"
    if [ "$#" -gt 0 ]; then
        shift
    fi
    export ASAN_OPTIONS="log_path=$scratch/fuzz-artifacts/asan${ASAN_OPTIONS:+:$ASAN_OPTIONS}"
    export UBSAN_OPTIONS="log_path=$scratch/fuzz-artifacts/ubsan:print_stacktrace=1${UBSAN_OPTIONS:+:$UBSAN_OPTIONS}"
    "./build-fuzz/$binary" -max_total_time=60 -timeout=5 -runs=100000 \
        -artifact_prefix="$scratch/fuzz-artifacts/" \
        "$scratch/fuzz-corpus" "$@"
```

Replay committed seeds by running that same binary on each file in `fuzz/crashes/<target>/` from the normal test recipe, with `-timeout=5` and without `-max_total_time`. A hang seed must fail that replay instead of stalling `just test`.

## Python: Hypothesis

Add Hypothesis as a test-only dependency, for example `uv add --dev hypothesis`. Keep the MPL-2.0 license notice with the project's third-party notices. Keep the project's Python wrapper. The fragment below uses `uv run --locked`. A project without uv substitutes its own runner.

Put campaign tests in `tests/fuzz/`. Exclude that directory from the normal test recipe, for example `pytest --ignore=tests/fuzz`. Put crash-seed replay in a collected path such as `tests/test_fuzz_crashes.py`. Bound each replay with a per-input timeout so a hang seed fails instead of stalling `just test`.

```just
# Bounded Hypothesis fuzz run. Keep out of check and test.
fuzz-py *args: _wait-cpu
    #!/bin/sh
    set -eu
    if [ "${BUILD_SCRATCH_ROOT+x}" = x ]; then
        test -n "$BUILD_SCRATCH_ROOT" || { echo "BUILD_SCRATCH_ROOT is empty" >&2; exit 1; }
        if [ -z "${FUZZ_IN_SCRATCH:-}" ]; then
            test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
            FUZZ_IN_SCRATCH=1
            export FUZZ_IN_SCRATCH
            exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
        fi
    fi
    command -v uv >/dev/null || { echo "install uv" >&2; exit 1; }
    uv run --locked python3 -c 'import hypothesis' >/dev/null 2>&1 || { echo "install hypothesis" >&2; exit 1; }
    command -v timeout >/dev/null || { echo "install timeout" >&2; exit 1; }
    scratch=${TMPDIR:-/tmp}
    mkdir -p "$scratch/fuzz-artifacts"
    export HYPOTHESIS_DATABASE_FILE="$scratch/fuzz-artifacts/hypothesis.db"
    timeout --kill-after=5s 60 uv run --locked pytest tests/fuzz --hypothesis-seed=0 --maxfail=1 "$@"
```

Set `max_examples=200` on the campaign tests. The `timeout --kill-after=5s 60` wrapper still fails a hung example, including one that ignores SIGTERM.

Atheris is not the default. Atheris 3.1.0 is documented for CPython 3.11 through 3.14, not 3.15. The 3.1.0 wheels published on PyPI are CPython 3.12, 3.13, and 3.14.

## TypeScript and JavaScript: fast-check

Add `fast-check` as a development dependency and pin it in the lockfile.

Put campaign tests in `tests/fuzz/`. Exclude that directory from the normal test recipe, for example `npx vitest run --exclude tests/fuzz`. Put crash-seed replay in ordinary unit tests that `just test` already runs. Bound each replay with a per-input timeout so a hang seed fails instead of stalling `just test`.

```just
# Bounded fast-check run. Keep out of check and test.
fuzz-ts *args: _wait-cpu
    #!/bin/sh
    set -eu
    if [ "${BUILD_SCRATCH_ROOT+x}" = x ]; then
        test -n "$BUILD_SCRATCH_ROOT" || { echo "BUILD_SCRATCH_ROOT is empty" >&2; exit 1; }
        if [ -z "${FUZZ_IN_SCRATCH:-}" ]; then
            test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
            FUZZ_IN_SCRATCH=1
            export FUZZ_IN_SCRATCH
            exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
        fi
    fi
    test -f node_modules/fast-check/package.json || { echo "install fast-check" >&2; exit 1; }
    command -v timeout >/dev/null || { echo "install timeout" >&2; exit 1; }
    scratch=${TMPDIR:-/tmp}
    mkdir -p "$scratch/fuzz-artifacts"
    timeout --kill-after=5s 60 npx vitest run tests/fuzz --reporter=dot "$@"
```

Set `numRuns` on each property, for example `fc.assert(property, { numRuns: 1000 })`.

Use `jazzer.js` only as an opt-in coverage-guided parser fuzzer. Pin 4.0.0. Upstream open-source maintenance stopped at that version. Keep `fast-check` as the primary tool.

## Rust: Bolero

Add `bolero` as a dev-dependency. Install the driver with `cargo install cargo-bolero --locked`. One harness can run under `cargo test`, then under libFuzzer, AFL, Honggfuzz, or Kani with `cargo bolero test --engine`. cargo-bolero 0.13.5 defaults `--sanitizer` to `address`, which needs a nightly toolchain. Cap the campaign with `--time` and `--runs`. Keep the live corpus and crashes in scratch with `--corpus-dir` and `--crashes-dir`.

```just
# Bounded Bolero fuzz run. Keep out of check and test.
fuzz-bolero *args: _wait-cpu
    #!/bin/sh
    set -eu
    if [ "${BUILD_SCRATCH_ROOT+x}" = x ]; then
        test -n "$BUILD_SCRATCH_ROOT" || { echo "BUILD_SCRATCH_ROOT is empty" >&2; exit 1; }
        if [ -z "${FUZZ_IN_SCRATCH:-}" ]; then
            test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
            FUZZ_IN_SCRATCH=1
            export FUZZ_IN_SCRATCH
            exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
        fi
    fi
    command -v cargo-bolero >/dev/null || { echo "install cargo-bolero" >&2; exit 1; }
    command -v rustup >/dev/null || { echo "install nightly rust toolchain" >&2; exit 1; }
    rustup run nightly rustc --version >/dev/null 2>&1 || { echo "install nightly rust toolchain" >&2; exit 1; }
    scratch=${TMPDIR:-/tmp}
    mkdir -p "$scratch/fuzz-corpus" "$scratch/fuzz-artifacts"
    target=${1:-parse}
    if [ "$#" -gt 0 ]; then
        shift
    fi
    cargo bolero test --engine libfuzzer --toolchain nightly --time 60s --timeout 5s --runs 100000 \
        --corpus-dir "$scratch/fuzz-corpus" \
        --crashes-dir "$scratch/fuzz-artifacts" \
        "$target" "$@"
```

Keep the same harness in `just test` as a unit or property test. Replay committed seeds from that test under a per-input timeout so a hang seed fails instead of stalling `just test`.

## C++: Google FuzzTest

Add FuzzTest and GoogleTest. Write typed domains with `FUZZ_TEST`. Keep this preset separate from the libFuzzer `fuzz` preset. Call `fuzztest_setup_fuzzing_flags()` before `add_executable` for the FuzzTest binary. Configure with `-DFUZZTEST_FUZZING_MODE=on`. Run with FuzzTest flags, not libFuzzer flags. `--fuzz_for=60s` fuzzes every `FUZZ_TEST` in the binary. Set `FUZZTEST_NAME` to one test name, such as `Parse.RoundTrip`, when the campaign should fuzz only that test.

```json
{
  "version": 6,
  "configurePresets": [
    {
      "name": "fuzztest",
      "binaryDir": "${sourceDir}/build-fuzztest",
      "cacheVariables": {
        "CMAKE_C_COMPILER": "clang",
        "CMAKE_CXX_COMPILER": "clang++",
        "FUZZTEST_FUZZING_MODE": "on"
      }
    }
  ],
  "buildPresets": [
    {
      "name": "fuzztest",
      "configurePreset": "fuzztest"
    }
  ]
}
```

```just
# Bounded FuzzTest run. Keep out of check and test.
fuzz-fuzztest *args: _wait-cpu
    #!/bin/sh
    set -eu
    if [ "${BUILD_SCRATCH_ROOT+x}" = x ]; then
        test -n "$BUILD_SCRATCH_ROOT" || { echo "BUILD_SCRATCH_ROOT is empty" >&2; exit 1; }
        if [ -z "${FUZZ_IN_SCRATCH:-}" ]; then
            test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
            FUZZ_IN_SCRATCH=1
            export FUZZ_IN_SCRATCH
            exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
        fi
    fi
    command -v cmake >/dev/null || { echo "install cmake" >&2; exit 1; }
    command -v clang >/dev/null || { echo "install clang" >&2; exit 1; }
    command -v clang++ >/dev/null || { echo "install clang++" >&2; exit 1; }
    scratch=${TMPDIR:-/tmp}
    mkdir -p "$scratch/fuzz-corpus" "$scratch/fuzz-artifacts"
    cmake --preset fuzztest
    cmake --build --preset fuzztest
    binary=${1:-fuzztest_target}
    if [ "$#" -gt 0 ]; then
        shift
    fi
    export ASAN_OPTIONS="log_path=$scratch/fuzz-artifacts/asan${ASAN_OPTIONS:+:$ASAN_OPTIONS}"
    export UBSAN_OPTIONS="log_path=$scratch/fuzz-artifacts/ubsan:print_stacktrace=1${UBSAN_OPTIONS:+:$UBSAN_OPTIONS}"
    if [ -n "${FUZZTEST_NAME:-}" ]; then
        "./build-fuzztest/$binary" --fuzz="$FUZZTEST_NAME" --fuzz_for=60s \
            --time_limit_per_input=5s --corpus_database="$scratch/fuzz-corpus" "$@"
    else
        "./build-fuzztest/$binary" --fuzz_for=60s --time_limit_per_input=5s \
            --corpus_database="$scratch/fuzz-corpus" "$@"
    fi
```

Replay committed seeds from the ordinary GoogleTest binary in `just test`, with a per-input timeout so a hang seed fails instead of stalling `just test`.

## Go: native `go test -fuzz`

Name each target `FuzzXxx`. Cap the campaign with `-fuzztime`. `go test -fuzz` accepts one package. The fragment defaults to `.`. Set `GO_FUZZ_PACKAGE` when the fuzz target lives in another package. Extra recipe arguments are passed after that package. Go writes a minimized failing input to `testdata/fuzz/<FuzzName>/`. Commit that file. Ordinary `go test` replays it.

```just
# Bounded Go fuzz run. Keep out of check and test.
fuzz-go *args: _wait-cpu
    #!/bin/sh
    set -eu
    if [ "${BUILD_SCRATCH_ROOT+x}" = x ]; then
        test -n "$BUILD_SCRATCH_ROOT" || { echo "BUILD_SCRATCH_ROOT is empty" >&2; exit 1; }
        if [ -z "${FUZZ_IN_SCRATCH:-}" ]; then
            test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
            FUZZ_IN_SCRATCH=1
            export FUZZ_IN_SCRATCH
            exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
        fi
    fi
    command -v go >/dev/null || { echo "install go" >&2; exit 1; }
    scratch=${TMPDIR:-/tmp}
    mkdir -p "$scratch/fuzz-artifacts"
    target=${1:-FuzzParse}
    if [ "$#" -gt 0 ]; then
        shift
    fi
    pkg=${GO_FUZZ_PACKAGE:-.}
    GOCACHE="$scratch/fuzz-artifacts/gocache" go test "$pkg" -run='^$' -fuzz="$target" -fuzztime=60s -fuzzminimizetime=10s -timeout=3m "$@"
```

Do not commit `$GOCACHE/fuzz`. Commit only the minimized files under `testdata/fuzz/`. `-fuzz` runs after ordinary tests, so the fragment uses `-run='^$'` to skip those tests. `-timeout` still caps the whole package. The default `-fuzzminimizetime` is 60 seconds, so a 60-second campaign plus minimization can exceed `-timeout=2m`. The fragment caps minimization at 10 seconds and the package at 3 minutes. During `-fuzz`, a hung target fails after 1 second. Ordinary `go test` replays committed seeds under the package timeout, which defaults to 10 minutes. Do not set that suite timeout to 10 seconds. Replay the committed fuzz seeds with `-run` matching the fuzz target and a short `-timeout`, such as `go test "$pkg" -run="$target" -timeout=10s`, so a hang seed fails quickly without starving ordinary tests.

## Black-box binaries: AFL++ and Radamsa

Use AFL++ when the binary can run under `afl-fuzz`. Use Radamsa when a mutator plus a process harness is enough. AFL++ as a combined `afl-fuzz` program is AGPL-3.0-or-later. Radamsa is MIT.

Seed the AFL++ corpus before the run. An empty `-i` directory fails. Cap the campaign with `-V 60` and each input with `-t 5000`. Use `-Q` when `afl-qemu-trace` is on `PATH`. Otherwise use dumb mode `-n`. Pass `@@` when the binary reads a file. Leave `@@` off when the binary reads stdin. Start each campaign from a fresh AFL++ output directory. AFL++ reuses an existing `-o` directory when the previous run stayed under 25 minutes, and it refuses that directory after a longer run unless the session is resumed. `afl-fuzz` can exit 0 after a crash or hang. After it returns, fail the recipe when the output directory contains a crash or hang file.

```just
# Bounded black-box binary fuzz run. Keep out of check and test.
fuzz-bin *args: _wait-cpu
    #!/bin/sh
    set -eu
    if [ "${BUILD_SCRATCH_ROOT+x}" = x ]; then
        test -n "$BUILD_SCRATCH_ROOT" || { echo "BUILD_SCRATCH_ROOT is empty" >&2; exit 1; }
        if [ -z "${FUZZ_IN_SCRATCH:-}" ]; then
            test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
            FUZZ_IN_SCRATCH=1
            export FUZZ_IN_SCRATCH
            exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
        fi
    fi
    command -v afl-fuzz >/dev/null || { echo "install afl-fuzz" >&2; exit 1; }
    scratch=${TMPDIR:-/tmp}
    mkdir -p "$scratch/fuzz-corpus" "$scratch/fuzz-artifacts"
    afl_out="$scratch/fuzz-artifacts/afl"
    rm -rf "$afl_out"
    mkdir -p "$afl_out"
    if [ -z "$(ls -A "$scratch/fuzz-corpus" 2>/dev/null)" ]; then
        printf 'seed\n' > "$scratch/fuzz-corpus/seed"
    fi
    binary=${1:-./build/app}
    if [ "$#" -gt 0 ]; then
        shift
    fi
    mode=-n
    if command -v afl-qemu-trace >/dev/null 2>&1; then
        mode=-Q
    fi
    file_input=@@
    if [ "${AFL_STDIN:-}" = 1 ]; then
        file_input=
    fi
    case " $* " in
        *" @@ "*) file_input= ;;
    esac
    if [ -n "$file_input" ]; then
        afl-fuzz -V 60 -t 5000 "$mode" -i "$scratch/fuzz-corpus" -o "$afl_out" -- "$binary" "$@" "$file_input"
    else
        afl-fuzz -V 60 -t 5000 "$mode" -i "$scratch/fuzz-corpus" -o "$afl_out" -- "$binary" "$@"
    fi
    found=$(find "$afl_out" -type f \( -path '*/crashes/*' -o -path '*/hangs/*' \) ! -name 'README.txt') || {
        echo "AFL++ crash scan failed" >&2
        exit 1
    }
    if [ -n "$found" ]; then
        echo "AFL++ found a crash or hang" >&2
        exit 1
    fi
```

A Radamsa campaign mutates seed files, runs the binary under `timeout --kill-after=1s 5`, and applies the CLI exit-code invariants. Leave `RADAMSA_STDIN` unset when the binary reads a file argument. Set `RADAMSA_STDIN=1` when the binary reads stdin. Replay each crashing file from `just test` under `timeout --kill-after=1s 5` so a hang seed fails instead of stalling `just test`.

```just
# Bounded Radamsa binary fuzz run. Keep out of check and test.
fuzz-radamsa *args: _wait-cpu
    #!/bin/sh
    set -eu
    if [ "${BUILD_SCRATCH_ROOT+x}" = x ]; then
        test -n "$BUILD_SCRATCH_ROOT" || { echo "BUILD_SCRATCH_ROOT is empty" >&2; exit 1; }
        if [ -z "${FUZZ_IN_SCRATCH:-}" ]; then
            test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
            FUZZ_IN_SCRATCH=1
            export FUZZ_IN_SCRATCH
            exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
        fi
    fi
    command -v radamsa >/dev/null || { echo "install radamsa" >&2; exit 1; }
    command -v timeout >/dev/null || { echo "install timeout" >&2; exit 1; }
    scratch=${TMPDIR:-/tmp}
    mkdir -p "$scratch/fuzz-corpus" "$scratch/fuzz-artifacts"
    if [ -z "$(ls -A "$scratch/fuzz-corpus" 2>/dev/null)" ]; then
        printf 'seed\n' > "$scratch/fuzz-corpus/seed"
    fi
    binary=${1:-./build/app}
    if [ "$#" -gt 0 ]; then
        shift
    fi
    end=$(( $(date +%s) + 60 ))
    n=0
    for seed in "$scratch/fuzz-corpus"/*; do
        while [ "$(date +%s)" -lt "$end" ] && [ "$n" -lt 200 ]; do
            n=$((n + 1))
            casefile="$scratch/fuzz-artifacts/case-$n"
            radamsa -s "$n" "$seed" > "$casefile"
            set +e
            if [ "${RADAMSA_STDIN:-}" = 1 ]; then
                timeout --kill-after=1s 5 "$binary" "$@" < "$casefile"
            else
                timeout --kill-after=1s 5 "$binary" "$casefile" "$@"
            fi
            status=$?
            set -e
            case "$status" in
                0|1|2|141) ;;
                *)
                    echo "Radamsa case $n failed with status $status" >&2
                    exit 1
                    ;;
            esac
        done
    done
```

Treat Radamsa status 141 as a clean SIGPIPE result when the binary writes to a closed pipe. A successful command exits 0. An expected usage or input error exits 1 or 2. Any other status fails the run.

## Schemathesis for schema APIs

Install Schemathesis as a test-only MIT dependency. The fragment uses the Schemathesis 4 `run` flags. Point it at an OpenAPI file or URL, a GraphQL SDL file or URL, or a gRPC descriptor or reflection target. JSON Schema describes the payloads inside those documents. A standalone JSON Schema file is not a Schemathesis location. A file schema needs `--url`. `--report` selects formats. `--report-dir` is the output directory. `--generation-database` defaults to `.hypothesis/examples` in the working directory. The cache defaults to `.schemathesis/<slug>/cache/` in the working directory. `--config-file` is a global flag and must come before `run`. Keep the campaign bounded with `--max-examples` and `--max-time`. `--request-timeout` defaults to 10 seconds per request. Wrap the process in `timeout --kill-after=5s 90` so a hung runner fails `just fuzz`. Include the stateful phase so later calls reuse IDs from earlier responses.

```just
# Bounded Schemathesis run. Keep out of check and test.
fuzz-api *args: _wait-cpu
    #!/bin/sh
    set -eu
    if [ "${BUILD_SCRATCH_ROOT+x}" = x ]; then
        test -n "$BUILD_SCRATCH_ROOT" || { echo "BUILD_SCRATCH_ROOT is empty" >&2; exit 1; }
        if [ -z "${FUZZ_IN_SCRATCH:-}" ]; then
            test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
            FUZZ_IN_SCRATCH=1
            export FUZZ_IN_SCRATCH
            exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
        fi
    fi
    command -v uv >/dev/null || { echo "install uv" >&2; exit 1; }
    uv run --locked python3 -c 'import schemathesis' >/dev/null 2>&1 || { echo "install schemathesis" >&2; exit 1; }
    command -v timeout >/dev/null || { echo "install timeout" >&2; exit 1; }
    scratch=${TMPDIR:-/tmp}
    mkdir -p "$scratch/fuzz-artifacts/schemathesis/cache" "$scratch/fuzz-artifacts/schemathesis/examples"
    config="$scratch/fuzz-artifacts/schemathesis/schemathesis.toml"
    cat > "$config" <<EOF
[cache]
directory = "$scratch/fuzz-artifacts/schemathesis/cache"
EOF
    schema=${1:-openapi.json}
    if [ "$#" -gt 0 ]; then
        shift
    fi
    url=${SCHEMA_API_URL:-http://127.0.0.1:8000}
    timeout --kill-after=5s 90 uv run --locked schemathesis --config-file "$config" run "$schema" --url "$url" \
        --generation-database "$scratch/fuzz-artifacts/schemathesis/examples" \
        --max-examples 100 --max-time 60 \
        --phases examples,coverage,fuzzing,stateful \
        --report junit --report-dir "$scratch/fuzz-artifacts/schemathesis" "$@"
```

Commit a failing request sequence as a replay test. Ordinary `just test` reruns that sequence without a new campaign, under a per-request timeout so a hang fails instead of stalling `just test`.

## CLI and MCP/stdio harness

Drive the built binary. Leave `CLI_FUZZ_MCP` unset for a CLI. Then generate flags, arguments, UTF-8 text, NUL bytes, paths, config files, and stdin. Probe `--json` once. If that run exits 0, fail on a `--json` schema or round-trip break. If `--json` exits 1 or 2, skip the `--json` checks. Set `CLI_FUZZ_MCP=1` for an MCP/stdio server. Then send only newline-delimited JSON-RPC on stdin and fail on any stdout line that is not JSON-RPC. Bound each child with a timeout. Fail on exit 139, on a hang, and on any signal death other than SIGPIPE/141.

Write this harness to scratch, or copy it into the project. It writes only its own diagnostics to stderr. Replay each minimized argv, stdin, or JSON-RPC seed from `just test` under the same 5-second child timeout.

```python
import base64
import json
import os
import random
import signal
import subprocess
import sys
import time
from pathlib import Path

binary = sys.argv[1]
out = Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
deadline = time.monotonic() + 50
rng = random.Random(0)
flags = ["--help", "--json", "--verbose", "-h", "--config"]
argv_texts = ["", "ok", "\u2603", "../etc/passwd", "x" * 64]
byte_texts = [*argv_texts, "a\x00b"]
schema_path = Path(sys.argv[3]) if len(sys.argv) > 3 else Path("tests/fuzz/cli_json_schema.json")
extra = sys.argv[4:]
mcp = os.environ.get("CLI_FUZZ_MCP") == "1"
json_ok = 0
json_required = False
mcp_ok = 0
active_child: int | None = None
jsonschema = None
if not mcp:
    try:
        import jsonschema
    except ImportError:
        jsonschema = None


def stop_child(signum: int, _frame: object) -> None:
    if active_child is not None:
        try:
            os.killpg(active_child, signal.SIGKILL)
        except ProcessLookupError:
            pass
    raise SystemExit(128 + signum)


signal.signal(signal.SIGTERM, stop_child)
signal.signal(signal.SIGINT, stop_child)


def random_flag() -> str:
    if rng.random() < 0.5:
        return rng.choice(flags)
    body = "".join(rng.choice("abcdefghijklmnopqrstuvwxyz") for _ in range(rng.randint(1, 8)))
    prefix = "--" if rng.random() < 0.7 else "-"
    return prefix + body


def is_jsonrpc(message: object) -> bool:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
        return False
    if "params" in message and not isinstance(message["params"], (dict, list)):
        return False
    has_result = "result" in message
    has_error = "error" in message
    if "method" in message:
        if not isinstance(message.get("method"), str) or has_result or has_error:
            return False
        if "id" in message and not (message["id"] is None or type(message["id"]) in (str, int, float)):
            return False
        return True
    if has_result == has_error or "id" not in message:
        return False
    if not (message["id"] is None or type(message["id"]) in (str, int, float)):
        return False
    if has_error:
        err = message["error"]
        return (
            isinstance(err, dict)
            and type(err.get("code")) is int
            and isinstance(err.get("message"), str)
        )
    return True


def json_text(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def fail(message: str, seed: dict[str, object]) -> None:
    (out / "crash-seed.json").write_text(json.dumps(seed), encoding="utf-8")
    print(message, file=sys.stderr)
    raise SystemExit(1)


def invoke(
    argv: list[str],
    stdin: bytes,
    seed: dict[str, object],
    *,
    check_json: bool = True,
) -> subprocess.CompletedProcess[bytes] | None:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return None
    global active_child
    proc = subprocess.Popen(
        argv,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    active_child = proc.pid
    try:
        stdout, stderr = proc.communicate(input=stdin, timeout=min(5.0, remaining))
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()
        fail("hang", seed)
    finally:
        active_child = None
    proc = subprocess.CompletedProcess(argv, proc.returncode, stdout, stderr)
    code = proc.returncode
    if code in (139, -11):
        fail("crash 139", seed)
    if code < 0 and code != -13:
        fail(f"signal {-code}", seed)
    if code not in (0, 1, 2, 141, -13):
        fail(f"unexpected exit {code}", seed)
    if check_json and not mcp and "--json" in argv and code == 0:
        if not proc.stdout.strip():
            fail("--json produced empty stdout", seed)
        if not schema_path.is_file():
            fail(f"missing --json schema: {schema_path}", seed)
        if jsonschema is None:
            fail("install jsonschema", seed)
        try:
            schema = json.loads(schema_path.read_text(encoding="utf-8"))
            value = json.loads(proc.stdout.decode("utf-8"))
            jsonschema.validate(value, schema)
        except (
            OSError,
            UnicodeDecodeError,
            json.JSONDecodeError,
            jsonschema.ValidationError,
            jsonschema.SchemaError,
        ) as exc:
            fail(f"--json schema/round-trip: {exc}", seed)
        again = invoke(argv, stdin, seed, check_json=False)
        if again is None:
            fail("--json round-trip timed out before the second run", seed)
        if again.returncode != 0:
            fail(f"--json round-trip second run exited {again.returncode}", seed)
        try:
            again_value = json.loads(again.stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            fail(f"--json round-trip: {exc}", seed)
        if json_text(again_value) != json_text(value):
            fail("--json round-trip mismatch", seed)
        global json_ok
        json_ok += 1
    if mcp:
        saw_jsonrpc = False
        for line in proc.stdout.splitlines():
            if not line.strip():
                fail("MCP stdout is not JSON-RPC", seed)
            try:
                message = json.loads(line)
            except (UnicodeDecodeError, json.JSONDecodeError):
                fail("MCP stdout is not JSON-RPC", seed)
            if not is_jsonrpc(message):
                fail("MCP stdout line is not a JSON-RPC 2.0 request, result, or error", seed)
            saw_jsonrpc = True
        if saw_jsonrpc:
            global mcp_ok
            mcp_ok += 1
    return proc


def mcp_payload(count: int) -> bytes:
    if rng.random() < 0.15:
        return rng.choice([b"{\n", b"not-json\n", b'{"jsonrpc":\n', b"\x00\n"])
    method = rng.choice(["initialize", "tools/list", "tools/call", "nope", "\u2603", "a" * 32])
    ident: object = count if rng.random() < 0.8 else rng.choice([None, "id-\u2603", "x" * 16])
    choice = rng.random()
    if choice < 0.3:
        params: object = {}
    elif choice < 0.5:
        params = {"path": rng.choice(argv_texts), "text": rng.choice(byte_texts)}
    elif choice < 0.7:
        params = [rng.choice(argv_texts), count]
    else:
        params = rng.choice(argv_texts)
    message: dict[str, object] = {"jsonrpc": "2.0", "id": ident, "method": method, "params": params}
    if rng.random() < 0.1:
        message.pop("jsonrpc")
    payload = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8", "surrogateescape")
    if rng.random() < 0.1:
        payload = payload + b"\x00\n"
    return payload


if not mcp:
    probe_argv = [binary, "--json", *extra]
    probe = invoke(
        probe_argv,
        b"",
        {"argv": probe_argv, "stdin_b64": "", "mcp": False},
        check_json=False,
    )
    if probe is None:
        fail("hang", {"argv": probe_argv, "stdin_b64": "", "mcp": False})
    if probe.returncode == 0:
        json_required = True
        invoke(probe_argv, b"", {"argv": probe_argv, "stdin_b64": "", "mcp": False})
    elif probe.returncode not in (1, 2, 141, -13):
        fail(f"unexpected --json probe exit {probe.returncode}", {"argv": probe_argv, "stdin_b64": "", "mcp": False})

count = 0
while time.monotonic() < deadline and count < 200:
    count += 1
    if mcp:
        payload = mcp_payload(count)
        mcp_argv = [binary, *extra]
        invoke(
            mcp_argv,
            payload,
            {
                "argv": mcp_argv,
                "stdin_b64": base64.b64encode(payload).decode("ascii"),
                "mcp": True,
            },
        )
        continue
    flag = random_flag()
    arg = rng.choice(argv_texts)
    config = out / f"cfg-{count}.txt"
    config.write_bytes(rng.choice(byte_texts).encode("utf-8", "surrogateescape"))
    stdin = rng.choice(byte_texts).encode("utf-8", "surrogateescape")
    if flag == "--config":
        argv = [binary, "--config", str(config), arg, *extra]
    else:
        argv = [binary, flag, arg, str(config), *extra]
    invoke(argv, stdin, {"argv": argv, "stdin_b64": base64.b64encode(stdin).decode("ascii"), "mcp": False})
    if json_required:
        json_argv = [binary, "--json", *extra]
        invoke(json_argv, b"", {"argv": json_argv, "stdin_b64": "", "mcp": False})
if mcp and mcp_ok == 0:
    fail("MCP campaign produced no JSON-RPC stdout", {"argv": [binary, *extra], "stdin_b64": "", "mcp": True})
if json_required and json_ok == 0:
    fail("CLI campaign never completed a --json schema and round-trip check", {"argv": [binary, "--json", *extra], "stdin_b64": "", "mcp": False})
```

```just
# Bounded CLI and MCP fuzz run. Keep out of check and test.
fuzz-cli *args: _wait-cpu
    #!/bin/sh
    set -eu
    if [ "${BUILD_SCRATCH_ROOT+x}" = x ]; then
        test -n "$BUILD_SCRATCH_ROOT" || { echo "BUILD_SCRATCH_ROOT is empty" >&2; exit 1; }
        if [ -z "${FUZZ_IN_SCRATCH:-}" ]; then
            test -x scripts/with-build-scratch || { echo "missing scripts/with-build-scratch" >&2; exit 1; }
            FUZZ_IN_SCRATCH=1
            export FUZZ_IN_SCRATCH
            exec scripts/with-build-scratch sh -c 'exec "$0" "$@"' "$0" "$@"
        fi
    fi
    command -v uv >/dev/null || { echo "install uv" >&2; exit 1; }
    command -v timeout >/dev/null || { echo "install timeout" >&2; exit 1; }
    scratch=${TMPDIR:-/tmp}
    mkdir -p "$scratch/fuzz-artifacts"
    binary=${1:-./build/app}
    if [ "$#" -gt 0 ]; then
        shift
    fi
    harness=${CLI_FUZZ_HARNESS:-tests/fuzz/cli_stdio.py}
    test -f "$harness" || { echo "missing CLI fuzz harness: $harness" >&2; exit 1; }
    schema=${CLI_JSON_SCHEMA:-tests/fuzz/cli_json_schema.json}
    if [ "${CLI_FUZZ_MCP:-}" != 1 ] && { [ -f "$schema" ] || [ "${CLI_FUZZ_JSON:-}" = 1 ]; }; then
        uv run --locked python3 -c 'import jsonschema' >/dev/null 2>&1 || { echo "install jsonschema" >&2; exit 1; }
        test -f "$schema" || { echo "missing --json schema: $schema" >&2; exit 1; }
    fi
    timeout --kill-after=5s 90 uv run --locked python3 "$harness" "$binary" "$scratch/fuzz-artifacts" "$schema" "$@"
```

Copy the harness above to `tests/fuzz/cli_stdio.py`, or set `CLI_FUZZ_HARNESS` to the project's harness. Put the documented `--json` schema at `tests/fuzz/cli_json_schema.json`, or set `CLI_JSON_SCHEMA`. Extra recipe arguments after the binary are appended to every CLI and MCP invocation. The dedicated `--json` check uses `[binary, "--json", *extra]`. A CLI whose `--json` flag must follow a subcommand should put that subcommand in the extra arguments and change that invoke to `[binary, *extra, "--json"]`. Set `CLI_FUZZ_MCP=1` when the binary is an MCP/stdio server. Leave it unset for a CLI-only binary. A missing harness fails the recipe. The harness probes `--json` once. If that run exits 0, the CLI implements `--json`, and a missing schema or `jsonschema` import fails the campaign. If `--json` exits 1 or 2, the campaign skips the `--json` checks. Set `CLI_FUZZ_JSON=1` when the CLI documents `--json` even if the default schema path is absent; that still requires the schema file. The fragment uses `uv run --locked python3`, matching the Hypothesis fragment. A project without uv substitutes its own Python runner in the `jsonschema` probe and both harness invocations together.
