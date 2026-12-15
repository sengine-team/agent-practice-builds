---
kind: feature
status: draft
last_verified: 2026-12-12
actors: [human, llm]
surfaces: [skill]
source_paths:
  - plugin/skills/strict-*/**
  - plugin/skills/setup-strict-checks/**
---

# Set up strict repository checks

## Agent Index

- **Kind:** feature
- **Status:** draft
- **Read when:** Choosing a skill for this task.

## Sub-features

- `feat.setup-strict-checks` (`llm` / `skill`) Select checks for the repository’s languages and configuration.
- `feat.strict-python-checks` (`llm` / `skill`) Configure Python lint and type checks.
- `feat.strict-typescript-checks` (`llm` / `skill`) Check TypeScript and JavaScript.
- `feat.strict-js-checks` (`llm` / `skill`) Check standalone vanilla JavaScript.
- `feat.strict-html-checks` (`llm` / `skill`) Check HTML5, XHTML5, and EPUB documents.
- `feat.strict-css-checks` (`llm` / `skill`) Check web, EPUB, and print CSS.
- `feat.strict-cpp-checks` (`llm` / `skill`) Check C and C++ with Clang 23.
- `feat.strict-rust-checks` (`llm` / `skill`) Check Rust crates and workspaces.
- `feat.strict-shell-checks` (`llm` / `skill`) Check shell scripts for the correct dialect.
- `feat.strict-qml-checks` (`llm` / `skill`) Check Qt 6 QML imports and types.
- `feat.strict-lua-checks` (`llm` / `skill`) Check standalone or embedded Lua.
- `feat.strict-config-checks` (`llm` / `skill`) Check repository configuration files.
- `feat.custom-lint-replay` (`llm` / `skill`) Prove a custom lint fails closed before a language skill adopts it.

## How to get to it

Ask the installed agent to use `setup-strict-checks` from the target checkout. Name a language skill directly when only that toolchain needs work.

## Driving it

- `setup-strict-checks` — Give the agent a mixed-language project. Expect shared recipes to call the language-specific checks, and expect `_wait-cpu` on `test`, `typecheck`, `check`, and `ci`.
- `strict-python-checks` — Provide a uv project. Expect Ruff and strict basedpyright checks.
- `strict-typescript-checks` — Provide a TypeScript package. Expect recipes for ESLint and the TypeScript compiler.
- `strict-js-checks` — Provide standalone `.js` files and an HTML page with an inline script. Expect oxlint, `node --check`, and `tsc --checkJs`.
- `strict-html-checks` — Provide a web-app HTML5 page or a Standard Ebooks XHTML chapter. Expect the matching validator profile: html-validate for HTML5, xmllint and `epub:type` for EPUB.
- `strict-css-checks` — Provide web-app CSS or a Standard Ebooks stylesheet. Expect Stylelint 18 with low-specificity web rules, or an EPUB profile that keeps those caps off contextual selectors.
- `strict-cpp-checks` — Provide a C++ file that returns a dangling view. Expect Clang 23 lifetime warnings as errors.
- `strict-rust-checks` — Provide a Cargo workspace. Expect formatting and Clippy recipes.
- `strict-shell-checks` — Provide a POSIX script. Expect shfmt and ShellCheck to use POSIX settings.
- `strict-qml-checks` — Provide a QML module. Expect qmllint to use its import paths.
- `strict-lua-checks` — Name the Lua host. Expect lint settings to account for globals that host provides.
- `strict-config-checks` — Provide Markdown and TOML files. Expect recipes for markdownlint-cli2 and taplo.
- `custom-lint-replay` — From this checkout, run `just test discover -s tests -p test_custom_lint_replay.py`. The deny case fails with the rule id. The repaired case and the allow cases pass. A missing rule, an ignore, or a bad config fails closed and stays unpromoted.

```sh verify feat.custom-lint-replay
python3 -B -m unittest discover -s "$REPO_ROOT/tests" -p test_custom_lint_replay.py
```

<!-- judgment: feat.setup-strict-checks feat.strict-python-checks feat.strict-typescript-checks feat.strict-js-checks feat.strict-html-checks feat.strict-css-checks feat.strict-cpp-checks feat.strict-rust-checks feat.strict-shell-checks feat.strict-qml-checks feat.strict-lua-checks feat.strict-config-checks - interactive LLM skill prompts require a live host session -->

## Gotchas

Each language uses suffixed recipe names. The setup skill owns the shared justfile settings and composes the full gate.

Package checks cover skill names and descriptions. They do not prove a custom lint rule. The fixture rule still misses dynamic imports. Its ledger keeps `promoted` false even when the replay suite passes. Individual host sessions are Unrun (no host session exercised for each prompt).
