---
name: strict-rust-checks
description: Use when configuring or auditing Clippy pedantic lints, rustfmt, rustdoc warnings, Cargo.toml lint tables, rust-toolchain.toml, or cargo-deny in a Rust crate or workspace. Not for day-to-day Rust edits or fixing clippy errors under an existing gate (use writing-rust).
---

# Set up strict Rust checks

Put the lint policy in `Cargo.toml`, pin the toolchain, and run rustfmt, Clippy, rustdoc and tests as check-only recipes.

## Tools and versions

Pin the toolchain in `rust-toolchain.toml` so every contributor and CI run the same rustfmt and Clippy:

```toml
[toolchain]
channel = "1.91.0"  # the stable release the project has tested
components = ["clippy", "rustfmt"]
```

Set the minimum supported Rust version in `Cargo.toml` with `rust-version` (for example `rust-version = "1.85"`). Cargo refuses to build on an older compiler. The examples here assume edition 2024, which needs Rust 1.85 or later. `#[expect]` needs Rust 1.81 or later.

`cargo-deny` and `cargo-machete` are optional extra binaries. Install them with `cargo install --locked` or the project's tool manager, such as `mise`.

## Configuration

### Lint tables in `Cargo.toml`

For a workspace, declare the policy once in the root `Cargo.toml`:

```toml
[workspace.lints.rust]
unsafe_code = "deny"

[workspace.lints.clippy]
pedantic = { level = "warn", priority = -1 }
# reason: fires on nearly every small, side-effect-free function
must_use_candidate = "allow"
# reason: every unsafe block needs a `// SAFETY:` comment
undocumented_unsafe_blocks = "deny"
```

Each member crate inherits it:

```toml
[lints]
workspace = true
```

For a single crate, put the same keys under `[lints.rust]` and `[lints.clippy]` in its `Cargo.toml`. Cargo accepts hyphens or underscores in lint names. Use underscores, as Cargo's documentation does, and use one style throughout.

The lint recipe passes `-D warnings`, so every `warn` level above fails the gate.

### Crates that need `unsafe`

Do not lower `unsafe_code` to `"warn"` for an FFI crate. With `-D warnings` that still fails. Keep `unsafe_code = "deny"` and allow it only on the module that does FFI:

```rust
#[allow(unsafe_code, reason = "FFI bindings to libfoo")]
mod ffi;
```

Inside that module, use `#![expect(unsafe_code, reason = "...")]` instead if you want the build to fail once the module no longer needs `unsafe`. Keep `undocumented_unsafe_blocks = "deny"` so each block still needs a `// SAFETY:` comment.

For a crate with no `unsafe` at all, add `#![forbid(unsafe_code)]` to `lib.rs` or `main.rs`. Unlike `deny`, no inner `allow` can override it.

### `clippy.toml`

By default Clippy holds back suggestions that would change a library's public API, such as renaming a public item or changing a public signature. Opt in to those suggestions only for a binary, or a library whose API may still change:

```toml
# Let Clippy suggest changes that break the public API.
avoid-breaking-exported-api = false
```

Leave this out for a published library with a stable API.

### `rustfmt.toml`

Add `rustfmt.toml` only if the project pins formatting settings. Otherwise rustfmt uses the edition from `Cargo.toml`.

## Existing repositories

- Measure first: run `cargo fmt --all -- --check` and `cargo clippy --workspace --all-targets --locked -- -D warnings` before changing code.
- Fix real Clippy findings rather than adding a crate-wide `#![allow(...)]`. Where one pedantic lint truly does not fit an item, use `#[expect(clippy::<lint>, reason = "...")]`. The build then fails once the suppression is no longer needed.
- In a large workspace, add `[lints] workspace = true` to one crate at a time as each is cleaned up.

## justfile recipes

These are fragments to merge into the existing justfile. Keep any recipe names the project already uses, such as `clippy` or `fmt-check`. The `-rs` suffix keeps them apart from other languages. A Rust-only repository may compose them into bare `lint`, `format-check` and `test`. The `setup-strict-checks` skill shows how to compose them into `check` and `ci`, and owns the justfile settings. Recipe bodies run under `sh -eu -c`, so write POSIX sh.

```just
setup-rs:
    cargo fetch --locked

format-check-rs:
    cargo fmt --all -- --check

format-rs:
    cargo fmt --all

lint-rs:
    cargo clippy --workspace --all-targets --locked -- -D warnings

doc-check-rs:
    RUSTDOCFLAGS="-D warnings" cargo doc --workspace --no-deps --locked

test-rs *args:
    cargo test --workspace --locked "$@"

# Optional. Keep out of check: it needs the network and an advisory database.
audit-rs:
    cargo deny check
    cargo machete

# Optional. Diff-scoped mutation testing by default; pass --full for all targets (keep out of check; see mutation-testing).
mutate-rs *args:
    #!/bin/sh
    set -eu
    command -v cargo-mutants >/dev/null || { echo "install cargo-mutants" >&2; exit 1; }
    if [ "${1-}" = "--full" ]; then
        shift
        exec cargo mutants "$@"
    fi
    if [ "$#" -gt 0 ]; then
        exec cargo mutants "$@"
    fi
    base=$(git symbolic-ref -q refs/remotes/origin/HEAD 2>/dev/null || printf '%s' 'origin/master')
    merge_base=$(git merge-base "$base" HEAD)
    diff_file=$(mktemp)
    trap 'rm -f "$diff_file"' EXIT
    git diff "$merge_base" > "$diff_file"
    if [ ! -s "$diff_file" ]; then
        echo "no diff against $base; pass --full to run a full scan"
        exit 0
    fi
    cargo mutants --in-diff "$diff_file"
```

Notes on these recipes:

- `--workspace` covers every member crate. Without it, Cargo checks only the crate in the current directory, or the default members of a virtual workspace. It also works in a single-crate repository. To check one crate, use `-p <name>`.
- `doc-check-rs` fails on broken intra-doc links and other rustdoc warnings. Add it to the gate.
- `cargo test` runs doctests. `cargo nextest run` does not. If the project uses nextest, keep it and add `cargo test --doc --workspace --locked` to the test recipe.
- `audit-rs` checks advisories, licences and duplicate crates (`cargo deny`, configured by `deny.toml` from `cargo deny init`) and unused dependencies (`cargo machete`). Run it on a schedule or by hand, not in `check`.
- `format-rs` writes files. Never put it in `check` or `ci`.

Cargo writes build output to `target/`, which grows large. If the project routes heavy builds through a build-scratch wrapper, run these recipes through it, as [the main skill](../agent-practice-builds/SKILL.md) describes. Keep the project's existing `build` and `install` recipes; [the Rust recipe example](../agent-practice-builds/references/recipes.md#rust-with-cargo) shows them.

## Verify the gate fails

1. Run the composed gate from a fresh shell and confirm it exits 0.
2. Add a disposable `unsafe { }` block without a `// SAFETY:` comment, a misformatted line, and a broken doc link such as ``/// See [`Missing`].``. Confirm `lint-rs`, `format-check-rs` and `doc-check-rs` each fail, and so does the gate.
3. Revert the edits and confirm the gate exits 0 again.
