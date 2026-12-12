---
name: fuzz-testing
description: Use when adding or running bounded fuzz testing, wiring a just fuzz recipe, replaying minimized crash seeds in just test, or choosing cargo-fuzz, proptest, libFuzzer, Hypothesis, fast-check, or jazzer.js.
---

# Fuzz testing

Fuzzing feeds generated inputs to parsers, decoders, and other untrusted-input boundaries until a crash, hang, or failed assertion appears. Keep every fuzz run bounded. Commit each minimized crash seed and replay those seeds in the normal test recipe.

Load `setup-strict-checks` first for the shared justfile conventions. Recipe fragments live in [references/recipes.md](references/recipes.md).

## 1. When to fuzz

Use this skill when the code accepts bytes, text, or structured values from outside the process: parsers, decoders, protocol frames, archive readers, and `unsafe` or FFI boundaries.

- Prefer coverage-guided fuzzing for byte-oriented parsers and decoders.
- Prefer property or structured fuzzing when the input is a typed value, such as a JSON object or a Rust struct.
- Keep mutation testing separate. Mutation testing checks whether existing tests catch code changes. Fuzzing searches for inputs that break the code.

## 2. Tools by language

Use this stack. Pin versions through the project's lockfile or `mise.toml`.

| Language | Primary tool | Use it for |
| --- | --- | --- |
| Rust | `cargo-fuzz` (libFuzzer) | Parsers, decoders, and `unsafe` boundaries |
| Rust | `proptest` | Structured property and fuzz inputs |
| C / C++ | libFuzzer with ASan and UBSan, via a CMake preset | Parsers, decoders, and native boundaries |
| Python | Hypothesis | Property and fuzz testing. Add it as a test-only dependency. Hypothesis is MPL-2.0. |
| TypeScript / JavaScript | `fast-check` (MIT) | Structured fuzzing and property testing |
| TypeScript / JavaScript | `jazzer.js` | Opt-in, pinned coverage-guided parser fuzzing only |

Atheris 3.1.0 is documented for CPython 3.11 through 3.14, not 3.15. The 3.1.0 wheels published on PyPI are CPython 3.12, 3.13, and 3.14. Do not make Atheris the default Python fuzzer.

Upstream open-source maintenance of `jazzer.js` stopped at 4.0.0. If a project opts in, pin that version and keep `fast-check` as the primary JavaScript fuzzer.

## 3. The `just fuzz` recipe

Expose one public recipe named `fuzz`. Keep it out of `just check` and `just test`. Fuzzing is slower and less deterministic than the fast gate.

- Make `fuzz` depend on `_wait-cpu`.
- Route corpora, crash artifacts, and sanitizer output to the project's scratch directory. Use `BUILD_SCRATCH_ROOT` when that setting exists. Otherwise use the recipe's scratch or temp directory. Do not write the live corpus into the source tree.
- Enforce a time cap, an iteration cap, or both. A recipe with no cap is incomplete.
- Fail with an install message when the required fuzzer is missing. Do not skip the recipe.
- Pass a target or binary name through the recipe arguments when the project has more than one fuzz entry point.

Default local caps: libFuzzer recipes use 60 seconds or 100000 iterations. Hypothesis uses `max_examples` (200 in the fragment). `fast-check` uses `numRuns` (1000 in the fragment). When `timeout` is on `PATH`, wrap the Hypothesis and `fast-check` campaigns in `timeout 60`. Raise a cap only for a scheduled or overnight run, and keep that longer recipe out of `check` and `test`.

Keep campaign tests out of the normal test recipe. Put replay tests in a path `just test` already collects.

See [the recipe fragments](references/recipes.md) for language-specific bodies.

## 4. Replay minimized crash seeds in `just test`

Every crash the fuzzer finds becomes a deterministic regression.

1. Minimize the crashing input with the tool's minimizer, or by shrinking until a smaller input still fails.
2. Commit the minimized seed under `fuzz/crashes/<target>/`. Do not commit the live corpus.
3. Add a test that loads every committed seed and feeds it to the same entry point the fuzzer used.
4. Make the normal `just test` recipe run that replay. The replay must be deterministic and must not start a new fuzz campaign.
5. After a fix, keep the seed. The replay then proves the crash stays gone.

A fuzz run that finds a crash is unfinished until the minimized seed is committed and `just test` fails on that seed before the fix, then passes after it.

## 5. Verify the fuzz recipe

1. Run `just fuzz` on a clean tree and confirm it stops at the configured cap.
2. Confirm corpora and artifacts landed in scratch, not in the source tree.
3. Confirm `just check` and `just test` do not invoke the fuzzer.
4. Replay the committed crash seeds through `just test` and confirm they run.
5. Make the recipe's missing-tool probe fail and confirm `just fuzz` exits with the install message. For libFuzzer recipes that probe is the binary on `PATH`. For Hypothesis it is the import. For `fast-check` it is the installed package file.
