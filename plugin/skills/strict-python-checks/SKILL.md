---
name: strict-python-checks
description: Use when configuring or auditing Ruff lint/format, basedpyright strict typechecking, pytest, deptry, or vulture checks and justfile recipes for Python in a uv project. Not for day-to-day Python edits or fixing findings under an existing gate (use writing-python).
---

# Strict Python checks

Configure Ruff and basedpyright to the house strict baseline. Load `setup-strict-checks` first for the shared justfile conventions.

## Tools and versions

Add the tools as development dependencies and commit `uv.lock`. The lockfile is the pin, so do not write version floors such as `ruff>=0.9` by hand.

```sh
uv add --dev ruff basedpyright pytest
```

If the project keeps lint tools in a separate dependency group, add them there with `uv add --group <name>` and keep its layout.

## Configuration

Add these tables to `pyproject.toml`. Set `target-version` to match `requires-python`, for example `"py312"`.

```toml
[tool.ruff]
target-version = "py312"

[tool.ruff.lint]
select = [
    "E", "W", "F", "I", "B", "UP", "SIM", "C4", "PERF", "RET", "PT", "RUF",
    "FA", "PTH", "TC", "PIE", "PLE",
]
ignore = [
    "E501",    # line length off (house convention)
]

[tool.ruff.lint.per-file-ignores]
"tests/**/*.py" = ["PT011"]   # raises-without-match is fine in tests
"**/__init__.py" = ["F401"]   # re-exports

[tool.basedpyright]
typeCheckingMode = "strict"
reportUnannotatedClassAttribute = true
reportUnnecessaryTypeIgnoreComment = true
reportImplicitOverride = true
failOnWarnings = true
include = ["src", "tests"]
```

The selected families are almost always right. Other families fire on legitimate code and would force `# noqa` comments, so they are opt-in.

### Project-specific adjustments

- **Package layout:** set `include` to the real Python directories, such as `["src", "tests"]` or `["scripts"]`. Add `extraPaths = ["scripts/lib"]` when flat scripts import sibling helpers.
- **Excludes:** a custom basedpyright `exclude` replaces the defaults (`**/node_modules`, `**/__pycache__`, `**/.*`). Repeat the defaults when you set it, for example `exclude = ["**/node_modules", "**/__pycache__", "**/.*", "tests/fixtures"]`.
- **Generated or fixture trees:** add them to `[tool.ruff] extend-exclude` and to basedpyright `exclude`.
- **First-party imports:** add `[tool.ruff.lint.isort] known-first-party = ["<package>"]` when Ruff cannot infer the package.
- **`unittest` tests:** add `"PT009"` and `"PT027"` to the tests entry in `per-file-ignores`.
- **DI frameworks** such as FastAPI `Depends()` or Click: add `[tool.ruff.lint.flake8-bugbear] extend-immutable-calls = [...]` rather than disabling `B008`.
- **Opt-in families:** add `T20`, `TRY`, `ERA`, `ISC`, `PLR`, or `PLW` only when the project wants them. For example, add `T20` only if the code has no intentional `print()` output.
- **Security rules (`S`, bandit):** ask the owner before adding `S`. If the project already selects `"ALL"`, `S` is already on; keep it and fix its findings.
- **Trial before default:** do not add `ASYNC` or `S113` to `select` until both have been tried on two or three repositories. `ASYNC` flags a blocking call inside an async function. `S113` flags an HTTP call with no timeout. A noisy trial stays opt-in.

## Existing repositories

1. Count current findings with `uv run --locked ruff check --no-fix --statistics .` and `uv run --locked basedpyright`.
2. Keep `typeCheckingMode = "strict"` and `failOnWarnings = true`.
3. For heavy untyped debt, run `uv run --locked basedpyright --writebaseline` and commit `.basedpyright/baseline.json`. Or narrow `include` to clean packages and widen it as modules are fixed. Follow the router's baseline and ratchet section.
4. Avoid `Any` casts and blanket `# type: ignore`. `reportUnnecessaryTypeIgnoreComment = true` fails the build on stale ignores.

## justfile recipes

```just
setup-py:
    uv sync --locked

lint-py:
    uv run --locked ruff check --no-fix .

lint-fix-py:
    uv run --locked ruff check --fix .

format-check-py:
    uv run --locked ruff format --check .

format-py:
    uv run --locked ruff format .

typecheck-py:
    uv run --locked basedpyright
```

Pass explicit paths such as `src tests` instead of `.` when the project checks only some directories. `--no-fix` keeps `ruff check` from applying fixes set in config.

For the test recipe, use the uv example in [the recipe examples](../agent-practice-builds/references/recipes.md). That file also shows the `# agent-practice-builds: pytest` marker. Put the marker directly above a recipe with one variadic parameter, such as `test-py *args:`; a `[doc]` attribute may sit between them. Route pytest through the build-scratch wrapper when the main `agent-practice-builds` skill's scratch guidance applies.

### Optional checks outside `check`

These find real problems but can be noisy. Add them as separate recipes and put them in `ci` only once they pass.

Add the tools first with `uv add --dev deptry vulture`, or `--locked` runs fail.

```just
# Unused, missing, and transitive dependencies.
deps-py:
    uv run --locked deptry .

# Dead code at 80% confidence or higher.
deadcode-py:
    uv run --locked vulture src tests --min-confidence 80

# Diff-scoped mutation testing by default; pass --full for all targets (keep out of check; see mutation-testing).
mutate-py *args:
    #!/bin/sh
    set -eu
    if [ "${1-}" = "--full" ]; then
        shift
        exec uv run --locked mutmut run "$@"
    fi
    if [ "$#" -gt 0 ]; then
        exec uv run --locked mutmut run "$@"
    fi
    base=$(git symbolic-ref -q refs/remotes/origin/HEAD 2>/dev/null || printf '%s' 'origin/master')
    merge_base=$(git merge-base "$base" HEAD)
    targets=$(git diff --name-only --diff-filter=ACMR "$merge_base" -- 'src/*.py' 'src/**/*.py' | sed 's|^src/||; s|\.py$||; s|/|.|g; s|$|.*|' || true)
    if [ -z "$targets" ]; then
        echo "no changed Python source files against $base; pass --full to run a full scan"
        exit 0
    fi
    exec uv run --locked mutmut run $targets
```

Add `mutmut` with `uv add --dev mutmut` before enabling `mutate-py`. In `pyproject.toml`, configure `[tool.mutmut]` (`source_paths`, `pytest_add_cli_args_test_selection`, and `also_copy` if needed) so only source modules are mutated, add `/mutants/` to `.gitignore`, and set `testpaths = ["tests"]` plus `norecursedirs = [".*", "build", "dist", "mutants", "node_modules", "venv"]` under `[tool.pytest.ini_options]` so root `pytest` discovery keeps default exclusions and never collects copied tests from `mutants/`.

For a coverage floor, add `pytest-cov` and run `pytest --cov=<package> --cov-fail-under=<percent>`. Set the floor at today's coverage and raise it over time.

## Verify the gate fails

1. Run the full gate from a fresh shell and confirm it exits 0.
2. Add an unannotated class attribute or an unused `# type: ignore`. Confirm `just typecheck-py` and the full gate fail, then revert.
3. Add an unused import to a module other than `__init__.py`, where `F401` is ignored. Confirm `just lint-py` fails and leaves the file unchanged, then revert.
4. Run the full gate again and confirm it exits 0.
