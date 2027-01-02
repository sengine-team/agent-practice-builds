# Run just to list the recipes. Run just ci for the full gate.
set shell := ["sh", "-eu", "-c"]
set dotenv-filename := ".env.just"
set positional-arguments

# List available recipes.
default:
    @just --list --unsorted

# Wait for spare CPU before test, typecheck, check, and ci. No-op if wait-for-cpu is missing.
_wait-cpu:
    @if command -v wait-for-cpu >/dev/null 2>&1; then wait-for-cpu; fi

# Install this plugin for the selected hosts.
install *args:
    @./install.sh "$@"

# Exercise the plugin hook with each host's event format. Pass unittest names to select tests.
test *args: _wait-cpu
    #!/bin/sh
    set -eu
    if [ "$#" -gt 0 ]; then
        exec scripts/with-build-scratch python3 -B -m unittest "$@"
    fi
    exec scripts/with-build-scratch python3 -B -c '
    import concurrent.futures, inspect, os, re, subprocess, sys, time, unittest
    from pathlib import Path

    t0 = time.monotonic()
    root = Path.cwd().resolve()
    files: set[str] = set()
    def walk(node: unittest.TestSuite | unittest.TestCase) -> None:
        if isinstance(node, unittest.TestSuite):
            for child in node:
                walk(child)
            return
        cls = node.__class__
        if cls.__module__ == "unittest.loader":
            raise SystemExit(subprocess.run([sys.executable, "-B", "-m", "unittest", "discover", "-s", "tests"], check=False).returncode or 1)
        files.add(Path(inspect.getfile(cls)).resolve().relative_to(root).as_posix())
    walk(unittest.TestLoader().discover("tests"))
    ordered = sorted(files, key=lambda f: (-Path(f).stat().st_size, f))
    jobs = max(1, min(int(os.environ.get("TEST_JOBS") or 6), os.cpu_count() or 1, len(ordered)))

    def run_one(path: str) -> tuple[str, int, str, str]:
        proc = subprocess.run([sys.executable, "-B", "-m", "unittest", path], capture_output=True, text=True, check=False)
        return path, proc.returncode, proc.stdout, proc.stderr

    ran, skipped, failed = 0, 0, []
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        for path, rc, out, err in pool.map(run_one, ordered):
            m = re.search(r"Ran (\d+) tests? in ", err)
            s = re.search(r"skipped=(\d+)", err)
            if m:
                ran += int(m.group(1))
            if s:
                skipped += int(s.group(1))
            if rc != 0 or not m:
                failed.append((path, rc, out, err))
    if failed:
        for path, rc, out, err in failed:
            print(f"=== FAILED {path} (exit {rc}) ===", file=sys.stderr)
            if out:
                print(out, file=sys.stderr, end="")
            if err:
                print(err, file=sys.stderr, end="")
        raise SystemExit(1)
    dt = time.monotonic() - t0
    skip_note = f" (skipped={skipped})" if skipped else ""
    print(f"Ran {ran} tests across {len(ordered)} files in {dt:.3f}s (jobs={jobs})\n\nOK{skip_note}")
    '

# Run selected unittest files. Use the complete suite for uncertain selections.
test-changed base="origin/master":
    #!/usr/bin/env bash
    set -euo pipefail
    full() {
        echo "test-changed: full suite ($1)" >&2
        exec just test
    }
    revision=$(git rev-parse --verify --end-of-options "$1^{commit}") || full base
    untracked=$(git ls-files --others --exclude-standard) || full inventory
    [[ -z "$untracked" ]] || full untracked
    git diff --quiet "$revision" -- justfile agent-practice-sprawl.toml ':(glob)**/pyproject.toml' ':(glob)**/uv.lock' ':(glob)**/conftest.py' || full configuration
    report=$(agent-practice-sprawl test-select --base "$revision" --format json) || full selector
    selection=$(jq -ers '
        select(length == 1) | .[0] |
        select(.mode == "selected" and (.tests | type == "array" and length > 0)) |
        select(all(.tests[]; type == "string" and test("^tests/([a-z0-9_]+/)?test_[a-zA-Z0-9_]+[.]py\\z"))) |
        .tests | unique[]' <<<"$report") || full selection
    mapfile -t files <<<"$selection"
    for file in "${files[@]}"; do
        [[ -f "$file" && ! -L "$file" ]] || full missing
        git ls-files --error-unmatch -- "$file" >/dev/null || full inventory
    done
    exec just test "${files[@]}"

# Full unittest discovery already includes these deterministic work budgets.
test-perf:
    scripts/with-build-scratch python3 -B -m unittest tests.perf.test_perf_support tests.perf.test_perf_collector tests.perf.test_perf_live_links

# Check POSIX shell formatting and static diagnostics.
lint:
    shfmt -d scripts/build-codegraph tests/codegraph-smoke
    shellcheck scripts/build-codegraph tests/codegraph-smoke
    shfmt -ln posix -d install.sh scripts/audit-tests scripts/test-roi scripts/review-harness scripts/audit-comments scripts/verify-features scripts/feature-drift scripts/clean-build-scratch scripts/clean-scratch scripts/copy-build-scratch-env scripts/init-sidecar scripts/with-build-scratch scripts/wait-for-cpu scripts/build-queue scripts/check-live-links scripts/verification-receipt scripts/install-helper-package
    shellcheck -s sh install.sh scripts/audit-tests scripts/test-roi scripts/review-harness scripts/audit-comments scripts/verify-features scripts/feature-drift scripts/clean-build-scratch scripts/clean-scratch scripts/copy-build-scratch-env scripts/init-sidecar scripts/with-build-scratch scripts/wait-for-cpu scripts/build-queue scripts/check-live-links scripts/verification-receipt scripts/install-helper-package

# Install the locked Python lint and type tools into .venv.
setup-py:
    uv sync --locked

# Lint the hook, scripts and tests with Ruff.
lint-py:
    uv run --locked ruff check --no-fix plugin scripts tests

# Typecheck the hook and tests with basedpyright in strict mode.
typecheck-py: _wait-cpu
    uv run --locked basedpyright

# Check justfile and TOML formatting.
format-check-config: format-check-just-config format-check-toml-config

# Lint Markdown, TOML and YAML.
lint-config: lint-md-config lint-toml-config lint-yaml-config

format-check-just-config:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*justfile' '*Justfile' '*.just')
    [ "$#" -gt 0 ] || { echo "no justfiles; skipping"; exit 0; }
    for f in "$@"; do just --unstable --fmt --check --justfile "$f"; done

format-check-toml-config:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.toml')
    [ "$#" -gt 0 ] || { echo "no TOML files; skipping"; exit 0; }
    command -v taplo >/dev/null || { echo "install taplo" >&2; exit 1; }
    taplo fmt --check "$@"

lint-toml-config:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.toml')
    [ "$#" -gt 0 ] || { echo "no TOML files; skipping"; exit 0; }
    command -v taplo >/dev/null || { echo "install taplo" >&2; exit 1; }
    taplo lint "$@"

lint-md-config:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.md')
    [ "$#" -gt 0 ] || { echo "no Markdown files; skipping"; exit 0; }
    command -v markdownlint-cli2 >/dev/null || { echo "install markdownlint-cli2" >&2; exit 1; }
    markdownlint-cli2 "$@"

lint-yaml-config:
    #!/bin/sh
    set -euf
    IFS='
    '
    set -- $(git -c core.quotepath=off ls-files -- '*.yml' '*.yaml')
    [ "$#" -gt 0 ] || { echo "no YAML files; skipping"; exit 0; }
    command -v yamllint >/dev/null || { echo "install yamllint" >&2; exit 1; }
    yamllint --strict -d relaxed "$@"

# Mutation testing on changed Python modules by default; pass --full for all targets (keep out of check).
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
    targets=$(git diff --name-only --diff-filter=ACMR "$merge_base" -- 'plugin/*.py' 'plugin/**/*.py' | sed 's|\.py$||; s|/|.|g; s|$|.*|' || true)
    if [ -z "$targets" ]; then
        echo "no changed Python source files against $base; pass --full to run a full scan"
        exit 0
    fi
    exec uv run --locked mutmut run $targets

# Run deterministic fenced shell proof blocks from docs/features/*.md in isolated scratch directories.
verify-features *args:
    #!/bin/sh
    set -eu
    if [ "$#" -eq 0 ]; then set -- --strict-coverage; fi
    exec scripts/with-build-scratch python3 -B scripts/verify_features.py "$@"

# Scan test files statically for monolithic files, assertionless tests, sleep flakiness and tautologies.
test-audit *args:
    #!/bin/sh
    set -eu
    if [ "$#" -eq 0 ]; then set -- tests; fi
    exec python3 -B scripts/audit_tests.py "$@"

# Check indexed documentation.
docs:
    agent-practice-docs check --strict

# Compare the current code against the Agent Practice Sprawl baseline.
sprawl *args:
    @agent-practice-sprawl check --no-update "$@"

# Check [[perf]] budgets against .agent-practice-sprawl/baseline.json. Keep wall budgets out of ci.
sprawl-perf *args:
    @agent-practice-sprawl perf --no-update "$@"

# Run read-only Sprawl audit against per-language base standards and integration-point complexity.
sprawl-audit *args:
    @agent-practice-sprawl audit "$@"

# Run the shell, Python and config checks, tests, feature proofs, test audit and both repository checks.
check: _wait-cpu format-check-config lint lint-py lint-config typecheck-py test verify-features test-audit docs sprawl

# Full local and CI gate.
ci: _wait-cpu check
    @just sprawl-perf --name audit-tests-work

# Preview (--check) or upgrade locked Python dependencies (keep out of check; see upgrade-deps).
upgrade-deps-py *args:
    #!/bin/sh
    set -eu
    command -v uv >/dev/null || { echo "install uv" >&2; exit 1; }
    if [ "${1-}" = "--check" ]; then
        exec uv tree --outdated
    fi
    if [ -n "$(git status --porcelain -- pyproject.toml uv.lock)" ]; then
        echo "commit or stash pyproject.toml/uv.lock changes before upgrading" >&2
        exit 1
    fi
    uv lock --upgrade "$@"
    uv sync --locked

# Preview (--check) or upgrade tools pinned in mise.toml (keep out of check; see upgrade-deps).
upgrade-deps-tools *args:
    #!/bin/sh
    set -eu
    command -v mise >/dev/null || { echo "install mise" >&2; exit 1; }
    if [ "${1-}" = "--check" ]; then
        exec mise outdated --bump
    fi
    if [ -n "$(git status --porcelain -- mise.toml)" ]; then
        echo "commit or stash mise.toml changes before upgrading" >&2
        exit 1
    fi
    mise upgrade --bump "$@"

# Preview (--check) or upgrade locked dependencies and pinned tools (keep out of check).
upgrade-deps *args:
    just upgrade-deps-py "$@"
    just upgrade-deps-tools "$@"

# Report CLI flags, subcommands and just recipes that docs/features do not match.
feature-drift *args:
    @python3 -B scripts/feature_drift.py "$@"

# Reclaim completed test runs on the configured scratch disk.
clean:
    @scripts/clean-build-scratch agent-practice-builds

# Copy .env.just into each new git worktree of this checkout (idempotent).
install-worktree-hook:
    #!/bin/sh
    set -eu
    cmd='m=$(git worktree list --porcelain | sed -n "1s/^worktree //p"); f="$m/scripts/copy-build-scratch-env"; test ! -f "$f" || sh "$f"'
    git config --local hook.build-scratch-env.command "$cmd"
    git config --local --replace-all hook.build-scratch-env.event post-checkout

# Install build, scratch and verification helpers to ~/.local/bin.
install-cpu-gate:
    install -d "$HOME/.local/bin"
    sh scripts/install-helper-package "$HOME/.local/bin"
    install -m 0755 scripts/build_queue.py "$HOME/.local/bin/build_queue.py"
    install -m 0755 scripts/wait-for-cpu "$HOME/.local/bin/wait-for-cpu"
    install -m 0755 scripts/build-queue "$HOME/.local/bin/build-queue"
    for helper in build-codegraph clean-scratch clean_scratch.py; do target="$HOME/.local/bin/$helper"; if [ -L "$target" ]; then rm -f "$target"; fi; if [ -e "$target" ] && [ ! -f "$target" ]; then exit 1; fi; install -m 0755 "scripts/$helper" "$target"; if [ ! -f "$target" ] || [ -L "$target" ]; then exit 1; fi; done
    install -m 0755 scripts/init-sidecar "$HOME/.local/bin/init-sidecar"
    install -m 0755 scripts/init_sidecar.py "$HOME/.local/bin/init_sidecar.py"
    for helper in audit-tests audit_tests.py test-roi test_roi.py review-harness review_harness.py audit-comments audit_comments.py verify-features verify_features.py feature-drift feature_drift.py feature_drift_parse.py verification-receipt verification_receipt.py check-live-links check_live_links.py; do if [ -L "$HOME/.local/bin/$helper" ]; then rm -f "$HOME/.local/bin/$helper"; fi; done
    install -m 0755 scripts/audit-tests scripts/audit_tests.py scripts/test-roi scripts/test_roi.py scripts/review-harness scripts/review_harness.py scripts/audit-comments scripts/audit_comments.py scripts/verify-features scripts/verify_features.py scripts/feature-drift scripts/feature_drift.py scripts/feature_drift_parse.py scripts/verification-receipt scripts/verification_receipt.py scripts/check-live-links scripts/check_live_links.py "$HOME/.local/bin/"
    sh scripts/install-helper-package --remove-dropped "$HOME/.local/bin"
