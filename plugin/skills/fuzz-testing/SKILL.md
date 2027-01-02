---
name: fuzz-testing
description: Use when adding or running bounded fuzz testing, wiring a just fuzz recipe, replaying minimized crash seeds in just test, or fuzzing a parser/CLI/MCP server (cargo-fuzz, Bolero, FuzzTest, Schemathesis, Hypothesis, fast-check). Not for UI interaction fuzzing (use property-ui-testing) or ordinary unit tests.
---

# Fuzz testing

Fuzzing feeds generated inputs to parsers, decoders, CLIs, MCP servers, and other untrusted-input boundaries. Stop at the first crash, hang, or failed assertion. Keep every fuzz run bounded. Commit each minimized crash seed and replay those seeds in the normal test recipe.

Load `setup-strict-checks` first for the shared justfile conventions. Recipe fragments live in [references/recipes.md](references/recipes.md).

## When to fuzz

Use this skill when the code accepts bytes, text, flags, or structured values from outside the process. Typical targets are parsers, decoders, protocol frames, archive readers, CLI argument parsers, MCP/stdio servers, HTTP APIs, and `unsafe` or FFI boundaries.

- Prefer coverage-guided fuzzing for byte-oriented parsers and decoders.
- Prefer property or structured fuzzing when the input is a typed value, such as a JSON object or a Rust struct.
- Prefer black-box binary fuzzing when the project ships a compiled program and cannot instrument it.
- Keep mutation testing separate. Mutation testing checks whether existing tests catch code changes. Fuzzing searches for inputs that break the code.

## Tools by language

Use this stack. Pin versions through the project's lockfile or `mise.toml`.

| Language or surface | Primary tool | Use it for |
| --- | --- | --- |
| Rust | `cargo-fuzz` (libFuzzer) | Parsers, decoders, and `unsafe` boundaries |
| Rust | `proptest` | Structured property and fuzz inputs |
| Rust | Bolero (MIT) | One harness for unit tests, property tests, libFuzzer, AFL, Honggfuzz, and Kani |
| C / C++ | libFuzzer with ASan and UBSan, via a CMake preset | Parsers, decoders, and native boundaries |
| C / C++ | Google FuzzTest (Apache-2.0) | Typed domains beside GoogleTest, run in FuzzTest fuzzing mode or with libFuzzer or Centipede |
| Go | `go test -fuzz` | Native coverage-guided fuzzing. Failing inputs are written under `testdata/fuzz/<FuzzName>/`. |
| Python | Hypothesis | Property and fuzz testing. Add it as a test-only dependency. Hypothesis is MPL-2.0. |
| TypeScript / JavaScript | `fast-check` (MIT) | Structured fuzzing and property testing |
| TypeScript / JavaScript | `jazzer.js` | Opt-in, pinned coverage-guided parser fuzzing only |
| Compiled binaries | AFL++ or Radamsa | Black-box fuzzing when the binary is the only available target |
| OpenAPI, GraphQL, or gRPC APIs | Schemathesis (MIT) | Schema-driven and stateful API fuzzing. JSON Schema describes the payloads inside those documents. |
| CLI and MCP/stdio servers | The language fuzzer plus a process harness | Flags, args, stdin, exit codes, JSON, and JSON-RPC stdout |

Atheris 3.1.0 is documented for CPython 3.11 through 3.14, not 3.15. The 3.1.0 wheels published on PyPI are CPython 3.12, 3.13, and 3.14. Do not make Atheris the default Python fuzzer.

Upstream open-source maintenance of `jazzer.js` stopped at 4.0.0. If a project opts in, pin that version and keep `fast-check` as the primary JavaScript fuzzer.

Hypothesis stays a test-only MPL-2.0 dependency. Keep that license notice with the project's third-party notices.

## Unified fuzz and property frameworks

Prefer a unified harness when the same property should run as a unit test, a property test, and a coverage-guided fuzz target.

- **Rust Bolero** (MIT) runs one `bolero::check!` harness as a unit or property test, then under libFuzzer, AFL, Honggfuzz, or Kani. Keep `cargo-fuzz` when the project already has libFuzzer targets and does not need the extra engines.
- **C++ Google FuzzTest** (Apache-2.0) writes typed domains beside GoogleTest with `FUZZ_TEST`. Build with `-DFUZZTEST_FUZZING_MODE=on` and run `--fuzz_for`. Compatibility mode can use libFuzzer or Centipede. Keep the existing libFuzzer CMake preset when the project already fuzzes a C ABI and has no typed domains.
- **Go** uses native `go test -fuzz`. A failing input is minimized and written to `testdata/fuzz/<FuzzName>/`. Ordinary `go test` then replays that seed. Cap the campaign with `-fuzztime`.
- **Black-box binaries** use AFL++ or Radamsa when the project cannot instrument the target. AFL++ as a combined `afl-fuzz` program is AGPL-3.0-or-later. Radamsa is MIT and mutates sample files without needing the input format. AFL++ finds crashes. Radamsa applies the CLI exit-code invariants below. Run the CLI/MCP process harness on the same binary when the campaign must also check `--json` and JSON-RPC stdout.
- **Schemathesis** (MIT) fuzzes OpenAPI, GraphQL, and gRPC APIs. JSON Schema describes request and response payloads inside those documents. A standalone JSON Schema file is not a Schemathesis location. Use its stateful phase so later calls reuse IDs from earlier responses.

Keep `proptest` for Rust projects that already depend on it and do not need Bolero's extra engines. Keep Hypothesis and `fast-check` as the Python and JavaScript property engines.

## CLI and MCP/stdio fuzzing

Fuzz a CLI or MCP server as a process, not only as a library function. Bound every child with a timeout so a hang fails the run.

Leave `CLI_FUZZ_MCP` unset for a CLI. Generate arbitrary flags, arguments, UTF-8, NUL bytes, paths, config files, and stdin. When the CLI implements `--json`, check `--json` schema and round-trip on successful `--json` runs. A CLI that does not implement `--json` skips that check.

Set `CLI_FUZZ_MCP=1` for an MCP/stdio server. Send only newline-delimited JSON-RPC on stdin. Mutate methods, ids, params, UTF-8, NUL bytes, and malformed JSON-RPC lines. Do not generate random CLI flags, and do not check `--json`. Fail on any stdout line that is not JSON-RPC.

Hold these invariants on every generated invocation:

- A successful command exits 0. An expected usage or input error exits 1 or 2. Exit 139 is a crash and always fails the run.
- A closed pipe may exit 141 from SIGPIPE. Treat 141 as a clean SIGPIPE result, not as a crash. Any other signal death fails the run.
- On a CLI that implements `--json`, `--json` output matches the documented schema. A second identical `--json` run must decode to the same JSON value, including types. `true` and `1` are different values. A CLI that rejects `--json` as an unknown flag skips this check.
- On an MCP/stdio server, stdout is only newline-delimited JSON-RPC. Logs stay on stderr. A stray log line on stdout fails the run.
- The process finishes before the timeout. A hang fails the run.

Put the process harness in the `just fuzz` campaign. Replay each minimized failing argv, stdin, or JSON-RPC seed from `just test`.

## The `just fuzz` recipe

Expose one public recipe named `fuzz`. Keep it out of `just check` and `just test`. Fuzzing is slower and less deterministic than the fast gate.

- Make `fuzz` depend on `_wait-cpu`.
- Route corpora, crash artifacts, and sanitizer output to the project's scratch directory. When `BUILD_SCRATCH_ROOT` is set, re-execute through the build-scratch wrapper so `TMPDIR` is the private run directory. An empty `BUILD_SCRATCH_ROOT` fails the recipe. When scratch is unset, use the recipe's scratch or temp directory. Do not write the live corpus into the source tree.
- Enforce a time cap, an iteration cap, or both. A recipe with no cap is incomplete.
- Fail with an install message when the required fuzzer is missing. Do not skip the recipe.
- Pass a target or binary name through the recipe arguments when the project has more than one fuzz entry point.

Default local caps: libFuzzer recipes use 60 seconds, a 5-second per-input timeout, or 100000 iterations. Bolero uses `--time 60s` and `--timeout 5s`. FuzzTest uses `--fuzz_for=60s` and `--time_limit_per_input=5s`. AFL++ uses `-V 60` and `-t 5000`, then fails if a crash or hang file is present. Start each AFL++ campaign from a fresh output directory. Hypothesis uses `max_examples` (200 in the fragment). `fast-check` uses `numRuns` (1000 in the fragment). Go uses `-run='^$'`, `-fuzztime=60s`, `-fuzzminimizetime=10s`, and `-timeout=3m`. `-run='^$'` skips ordinary tests so they do not consume the package timeout before fuzzing. During `-fuzz`, a hung target already fails after 1 second. Ordinary `go test` replay uses the package timeout, which defaults to 10 minutes. Do not set that suite timeout to a few seconds. Replay committed fuzz seeds with `-run` matching the fuzz target and a short `-timeout`, such as `-timeout=10s`, so a hang seed fails quickly without starving ordinary tests. Wrap the Hypothesis and `fast-check` campaigns in `timeout --kill-after=5s 60`. Wrap the Schemathesis campaign in `timeout --kill-after=5s 90`. Wrap the CLI and MCP campaigns in `timeout --kill-after=5s 90` so runner startup, the 50-second harness deadline, and a 5-second child still finish inside the wrapper. `--kill-after` sends SIGKILL if the child ignores SIGTERM. A missing `timeout` fails those recipes. Raise a cap only for a scheduled or overnight run, and keep that longer recipe out of `check` and `test`. When raising a Go cap, keep `-run='^$'` and set `-timeout` above `-fuzztime` plus `-fuzzminimizetime`.

Keep campaign tests out of the normal test recipe. Put replay tests in a path `just test` already collects.

See [the recipe fragments](references/recipes.md) for language-specific bodies.

## Replay minimized crash seeds in `just test`

Every crash the fuzzer finds becomes a deterministic regression.

1. Minimize the crashing input with the tool's minimizer, or by shrinking until a smaller input still fails.
2. Commit the minimized seed. Use `fuzz/crashes/<target>/` unless the tool owns a seed path. Go writes failing inputs to `testdata/fuzz/<FuzzName>/`; commit those files. Do not commit the live corpus.
3. Add a test that loads every committed seed and feeds it to the same entry point the fuzzer used.
4. Make the normal `just test` recipe run that replay under a per-input timeout. The replay must be deterministic and must not start a new fuzz campaign. A hang seed fails the replay instead of stalling `just test`.
5. After a fix, keep the seed. The replay then proves the crash stays gone.

A fuzz run that finds a crash is unfinished until the minimized seed is committed and `just test` fails on that seed before the fix, then passes after it.

## Verify the fuzz recipe

1. Run `just fuzz` on a clean tree and confirm it stops at the configured cap.
2. Confirm corpora and artifacts landed in scratch, not in the source tree.
3. Confirm `just check` and `just test` do not invoke the fuzzer.
4. Replay the committed crash seeds through `just test` and confirm they run. Replay one hang seed and confirm `just test` fails quickly instead of stalling.
5. Make the recipe's missing-tool probe fail and confirm `just fuzz` exits with the install message. For libFuzzer recipes those probes are `cmake`, `clang`, and `clang++`. For cargo-fuzz they are `cargo-fuzz` and a nightly Rust toolchain. For Bolero they are `cargo-bolero` and a nightly Rust toolchain. For FuzzTest it is `cmake`, `clang`, and `clang++`. For Hypothesis they are `uv`, the import, and `timeout`. For `fast-check` they are the installed package file and `timeout`. For Go it is `go` on `PATH`. For AFL++ it is `afl-fuzz`. For Radamsa they are `radamsa` and `timeout`. For Schemathesis they are `uv`, the import on the project's Python runner, and `timeout`. For a CLI harness run with `CLI_FUZZ_MCP` unset, those probes are `uv` and `timeout`. When the schema file exists or `CLI_FUZZ_JSON=1`, those probes also include `jsonschema` on the project's Python runner. For an MCP harness run with `CLI_FUZZ_MCP=1`, those probes are `uv` and `timeout`.
6. For a CLI target, leave `CLI_FUZZ_MCP` unset. Feed one generated hang and confirm the timeout fails the recipe. Feed one crash that exits 139 and confirm the recipe fails. If the CLI implements `--json`, feed one `--json` run that exits 0 with a schema failure, and one `--json` run that exits 0 with a different decoded value on the second identical invocation, and confirm each of those fails the recipe. If the CLI does not implement `--json`, confirm the campaign still checks exit codes and timeouts and does not fail only because `--json` is absent. For an MCP target, set `CLI_FUZZ_MCP=1`. Feed one hang, one crash that exits 139, and one log line on stdout, and confirm each of those fails the recipe.
