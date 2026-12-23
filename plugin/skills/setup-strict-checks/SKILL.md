---
name: setup-strict-checks
description: Use when adding or tightening strict linters, formatters, and typecheckers in a new or existing repository and wiring them into the justfile, just check, and just ci.
---

# Set up strict project checks

Add strict linters, formatters, and typecheckers to the build gate. Contributors, coding agents, and CI then run the same checks through `just`. This skill owns the shared justfile conventions. Each language skill adds its tools on top.

## 1. Survey the repository

1. List every language with maintained source or test files.
2. Read the existing config: `pyproject.toml`, `tsconfig.json`, `jsconfig.json`, `eslint.config.*`, `.oxlintrc.json`, `biome.json`, `stylelint.config.*`, `.htmlvalidate.json`, `sgconfig.yml`, `Cargo.toml`, `.clang-tidy`, `.clang-format`, `.qmllint.ini`, `.luacheckrc`, `.luarc.json`, the `justfile`, CI workflows, and lockfiles.
3. Note the environment wrapper (`uv`, `npm`/`pnpm`/`bun`, `cargo`, `mise`, or system paths). Keep tools the project already enforces, such as Biome.
4. Note the repository layout: when a project has more than one source file, prefer folder-scoped paths (`src/`, `scripts/`, `tests/`) so the repository root stays limited to README, manifests, build tooling, and config.

## 2. Load the matching skills

- Python (Ruff, basedpyright): `strict-python-checks`
- TypeScript, and JavaScript in a TypeScript project (tsc, ESLint): `strict-typescript-checks`
- Standalone vanilla JavaScript (oxlint, `node --check`, `tsc --checkJs`): `strict-js-checks`
- HTML5, XHTML5, and EPUB content documents (`html-validate`, `xmllint`, lychee): `strict-html-checks`. Pick `web-app` or `epub-standard-ebooks` before linting.
- Web, EPUB, and print CSS (Stylelint 18+, Biome): `strict-css-checks`. Pick `web-app` or `epub-standard-ebooks` before linting.
- C and C++ (Clang 23, clang-tidy, clang-format, ctest, sanitizers): `strict-cpp-checks`
- Rust (Clippy, rustfmt): `strict-rust-checks`
- Shell (ShellCheck, shfmt): `strict-shell-checks`
- QML (Qt 6 `qmllint`): `strict-qml-checks`
- Lua (luacheck or selene, StyLua, lua-language-server, `luac`): `strict-lua-checks`
- Justfiles, GitHub Actions, Markdown, YAML, TOML, Dockerfiles: `strict-config-checks`
- Mutation testing (diff-scoped `mutate-*` recipes and the test-authoring mutation loop): `mutation-testing`
- Fuzz testing (bounded `just fuzz` recipes, CLI and MCP/stdio process fuzzing, and crash-seed replay in `just test`): `fuzz-testing`
- Property UI testing (bounded `just test-ui-properties` recipes, TUI PTY runs, and desktop accessibility checks): `property-ui-testing`

Most repositories need `strict-config-checks` as well as their language skills. Keep `mutate-*`, `fuzz`, and `test-ui-properties` recipes outside `check` and `test` so the fast gate stays fast; agents run them when writing or changing tests, when a parser or decoder needs generated inputs, or when a UI needs random invariant checks.

## 3. Justfile conventions

Every language skill follows these rules.

- **Snippets are fragments.** Merge them into the existing justfile. Keep recipe names that contributors or CI already call.
- **This skill owns the boilerplate.** Language skills do not repeat it:

  ```just
  set shell := ["sh", "-eu", "-c"]
  set positional-arguments

  default:
      @just --list --unsorted
  ```

- **Recipe bodies are POSIX sh.** Use a `#!/bin/sh` shebang recipe with `set -eu` when a body needs variables or loops.
- **Names carry a language suffix:** `-py`, `-ts`, `-js`, `-html`, `-css`, `-cpp`, `-rs`, `-sh`, `-qml`, `-lua`, `-config`. For example `lint-py`, `format-check-py`, `typecheck-py`.
- **Check recipes never write files.** `lint-*` reports diagnostics, `format-check-*` reports formatting, and `typecheck-*` runs the typechecker. Mutating helpers such as `lint-fix-py` and `format-py` stay out of `check` and `ci`.
- **File lists come from `git ls-files`** with a pattern, so ignored, generated, and untracked files stay out. A language recipe fails when the list is empty, so a typo cannot pass silently. Config recipes are the exception: no matching files means nothing to check.
- **A missing tool fails** with a clear message, such as `install shfmt`. Never skip a check because its tool is absent.
- **`_wait-cpu` is mandatory** whenever this skill sets up or upgrades a repository. Add the recipe below. Make `test`, `typecheck`, `check`, and `ci` depend on it. A language-suffixed public typecheck recipe, such as `typecheck-py`, depends on it too. When the justfile has `fuzz` or `test-ui-properties`, those recipes depend on `_wait-cpu` as well. If `wait-for-cpu` is absent from `PATH`, the recipe does nothing. That is the only missing-tool exception. `_wait-cpu` writes no files.

  ```just
  _wait-cpu:
      @if command -v wait-for-cpu >/dev/null 2>&1; then wait-for-cpu; fi
  ```

### Compose the gate

Order `check` fast first, so the cheap failures show up early: format, lint, typecheck, test.

```just
_wait-cpu:
    @if command -v wait-for-cpu >/dev/null 2>&1; then wait-for-cpu; fi

setup: setup-py
format-check: format-check-py format-check-sh format-check-config
lint: lint-py lint-sh lint-config
typecheck: _wait-cpu typecheck-py
test: _wait-cpu test-py

check: _wait-cpu format-check lint typecheck test

ci: _wait-cpu check
```

List only the languages the repository has. Every name in a composite must be a recipe the justfile defines, or `just` refuses to run. Language skills also define extra gate recipes, such as `syntax-lua`, `doc-check-rs` and `check-exclusions-config` below. Add each one you adopt to the composite it belongs to, such as `lint` or `check`.

A single-language repository can name its recipes `lint`, `format-check`, and `typecheck` directly. If a typechecker is too slow for `check`, such as a full `tsc -b` on a large monorepo, leave it out of `typecheck` and add it as `ci: _wait-cpu check typecheck-slow`. It still runs in `ci`.

Add `docs` (`agent-practice-docs check --strict`) and `agent-practice-sprawl` (`agent-practice-sprawl check --no-update "$@"`) to `check` only when the repository has adopted them. When adopting Agent Practice Sprawl, also expose `sprawl-audit` (`agent-practice-sprawl audit "$@"`) alongside `agent-practice-sprawl` (kept outside `check`).

For applicable input, scan, streaming, cache and retention paths, follow the deterministic performance testing guidance in `agent-practice-builds`. After a working pilot has been shown, add the language-appropriate `test-perf` to `just ci` and every CI path that invokes tests directly. Keep seeded work-count and memory assertions required; report environment-sensitive daemon and native diagnostics separately unless calibrated as required checks. A missing required tool fails clearly. Document any inapplicable metric and its substitute.

## 4. Tool pinning

Pin exact versions so local runs and CI see the same diagnostics. A floor such as `ruff>=0.9` lets a new release add findings without a commit.

- **Lockfile ecosystems:** the lockfile is the pin. Add tools with `uv add --dev`, `npm install --save-dev --save-exact`, or Cargo, and commit `uv.lock`, `package-lock.json`, or `Cargo.lock`. Run them through `uv run --locked`, `npm ci`, or `cargo --locked`.
- **Standalone binaries:** pin exact versions in `mise.toml` and commit it. This covers shellcheck, shfmt, stylua, luacheck, actionlint, taplo, lychee, and ast-grep.

```toml
[tools]
shellcheck = "0.11.0"
shfmt = "3.14.1"
actionlint = "1.7.12"
taplo = "0.10.0"
```

Replace these with the versions you verified. Run `mise install` in `setup`.

Heavy build and check commands, such as `cargo`, `tsc -b`, and `uv sync`, run through the project's build-scratch wrapper when the `agent-practice-builds` scratch guidance applies.

## 5. New or existing repository

### New project

1. Add the tools with pinned versions.
2. Write the strict config from each language skill.
3. Add `_wait-cpu`, the check recipes, compose `check` and `ci`, and get a green run from a fresh shell.

### Existing repository

Adopt strictness without loosening the rules. Add `_wait-cpu` and the recipe dependencies if they are missing.

1. Never weaken global strictness to make the first run pass. Do not drop `typeCheckingMode = "strict"`, and do not add blanket ignores.
2. Fix the real defects in a cleanup pass when the count is small enough. Prefer fixes to suppressions. An inline suppression names the rule and gives a reason.
3. For large repositories, use the baseline and ratchet below.

### Baseline and ratchet

A baseline records today's debt so the gate passes. A ratchet makes sure that debt only shrinks.

1. Run each checker in check-only mode and record the diagnostic count per tool in the commit message or a tracked note.
2. Use the tool's own baseline where one exists. `basedpyright --writebaseline` writes `.basedpyright/baseline.json`; commit it. Re-run it only after fixes, so the file shrinks.
3. Otherwise scope strict zones by path. Check the clean paths and exclude the legacy ones: basedpyright `include`, ESLint `files` globs, `[lints] workspace = true` per crate, or explicit path lists for Shell, QML, and Lua.
4. Commit the list of excluded paths in one file, such as `strict-exclusions.txt`.
5. Add a check that fails when that list grows. Store the current count in the justfile and add the recipe to `check`:

```just
check-exclusions-config:
    #!/bin/sh
    set -eu
    max=12
    n=$(grep -c . strict-exclusions.txt || true)
    [ "$n" -le "$max" ] || { echo "strict-exclusions.txt grew to $n (max $max)" >&2; exit 1; }
```

Lower `max` each time a zone is cleaned. Over time the exemptions shrink to zero.

### Generated and vendored code

Exclude generated and vendored code by path in each tool's config, such as Ruff `extend-exclude` or ESLint `ignores`. Discover files with `git ls-files`, so build output and untracked files never enter the check. Do not add per-file suppressions to generated code.

## 6. Operating notes

- **Windows:** the justfile targets Unix shells. A Windows host needs `set windows-shell := [...]` and a POSIX shell such as Git Bash.
- **Offline runs:** `uv run --locked --offline`, `npm ci --offline`, and `cargo --offline` use only cached packages. Add a `setup` recipe that fetches tools ahead of time, such as `uv sync --locked`, `npm ci`, `cargo fetch`, or `mise install`.
- **CI:** call `just ci` and nothing else, so local and CI runs match.
- **Pre-push hook:** optionally run `just check` from `.git/hooks/pre-push`.
- **Monorepos:** give each package its own justfile. The root justfile delegates, for example `just --justfile packages/api/justfile check`.

## 7. Replay a custom rule before promoting it

A check that only looks at skill names does not prove a custom lint rule. Copy [fixtures/custom-lint-replay/](fixtures/custom-lint-replay/) to a temp directory and run `npm ci --ignore-scripts` inside the copy before running its `just ci`. From this plugin’s checkout, run `just test discover -s tests -p test_custom_lint_replay.py` to exercise the deny, repair, allow and misconfiguration cases. A green exit is not proof.

The worked rule is `local/no-db-in-controller`. The diagnostic must be this sentence, and the output must contain the rule id: "Do not import a database client from a controller. Move the query into a service module and call that service from the controller." The fixture formatter prints that sentence and the rule id unchanged, because ESLint's default formatter drops the final period. "Restricted import" or "architecture violation" fails the replay.

Fail the proof when `src/controllers/orders.ts` is gitignored, when `eslint --print-config` says that file is ignored, when `eslint.config.*` is missing, or when `local/no-db-in-controller` is not severity `error`. The deny file must fail with the rule id and that sentence. The fixed controller, a service that imports the database client, a controller that uses `import type`, and `src/controllers/orders.test.ts` must pass. Record an allow-case failure in `ledger.json` under `false_positives` and leave `promoted` false. Keep `gaps` as `["dynamic-import"]` until a dynamic `import()` is caught. Do not copy this rule into a language skill while `promoted` is false.

Trial Ruff `ASYNC` and `S113` on two or three repositories before adding them to the `strict-python-checks` default `select`. Trial `@typescript-eslint/no-deprecated` before recommending it for presets that do not already enable it.

## 8. Verify the gate fails

1. Run `just ci` from a fresh shell and confirm it exits 0.
2. Add a disposable lint or type error. Confirm `just ci` exits non-zero with a clear message, then revert it.
3. Remove one check tool from `PATH` and confirm its recipe fails with the install message. Removing `wait-for-cpu` from `PATH` must leave `_wait-cpu` as a no-op.
4. Run `just ci` again and confirm it exits 0.
