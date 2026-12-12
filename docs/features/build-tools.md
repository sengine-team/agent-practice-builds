---
kind: feature
status: active
last_verified: 2026-12-11
actors: [human, llm]
surfaces: [cli]
---

# Install the plugin and manage build scratch space

## Agent Index

- **Kind:** feature
- **Status:** active
- **Read when:** Installing a host plugin, setting up local build storage, or running deterministic feature proofs and static test audits.

## Sub-features

- `feat.host-install` (`human` / `cli`) Stage one tree with `./install.sh` and register it with the selected hosts. `auto` uses every CLI on PATH, `all` requires four, and `none` stages only.
- `feat.scratch-run` (`llm` / `cli`) Give a command a private temporary directory.
- `feat.scratch-clean` (`human` / `cli`) Reclaim completed project runs.
- `feat.worktree-settings` (`human` / `cli`) Copy scratch settings into new Git worktrees.
- `feat.cpu-wait` (`llm` / `cli`) Wait for CPU capacity before running a command.
- `feat.verify-features` (`human` / `cli`) Run deterministic fenced shell proof blocks from `docs/features/*.md` in isolated scratch directories while separating manual/judgment checks.
- `feat.test-audit` (`llm` / `cli`) Scan Python, Bash, TypeScript/JavaScript, and Rust test files statically for monolithic files, assertionless tests, sleep flakiness, and tautological assertions.

## How to get to it

Run the commands from this checkout (`just verify-features`, `just test-audit`, or the scripts under `scripts/`). The [manual](../manual.md) covers scratch configuration.
The [installation guide](../install.md) covers host prerequisites and registration.

## Driving it

- Run `./install.sh --dry-run` from this checkout. With a supported CLI on PATH, it prints the plan for every detected host and writes nothing. With none on PATH, it exits 1. `./install.sh --host none` stages one version and calls no host CLI. `./install.sh --host all` exits 1 before writing when any of the four CLIs is missing. A usage error exits 2.
- Run `just install --host codex`, substituting `claude`, `grok` or `agy` for another host. Start a fresh session and look for the plugin's skills.

```sh manual feat.host-install requires live host CLI registration outside scratch
just install --host codex
```

- With `flock` on Linux or macOS, set `BUILD_SCRATCH_ROOT` to an existing writable scratch directory. Run `scripts/with-build-scratch printenv TMPDIR` to see the private run directory, then reclaim idle runs with `scripts/clean-build-scratch agent-practice-builds`. macOS also needs `python3` and GNU `rm`.

```sh verify feat.scratch-run feat.scratch-clean
mkdir "$SCRATCH_DIR/root"
export BUILD_SCRATCH_ROOT="$SCRATCH_DIR/root"
run_dir=$("$REPO_ROOT/scripts/with-build-scratch" printenv TMPDIR)
test -d "$run_dir"
"$REPO_ROOT/scripts/clean-build-scratch" agent-practice-builds
test ! -e "$run_dir"
```

- In the main worktree of a disposable clone, create an ignored `.env.just`, run `just install-worktree-hook`, and add a linked worktree to verify `.env.just` is copied automatically.

```sh verify feat.worktree-settings
git init -q "$SCRATCH_DIR/repo"
cd "$SCRATCH_DIR/repo"
git config user.email "test@example.com"
git config user.name "Test"
printf '.env.just\n' > .gitignore
mkdir scripts
cp "$REPO_ROOT/scripts/copy-build-scratch-env" scripts/copy-build-scratch-env
chmod +x scripts/copy-build-scratch-env
git add .gitignore scripts/copy-build-scratch-env
git commit -q -m "seed"
printf 'BUILD_SCRATCH_ROOT=%s\n' "$SCRATCH_DIR" > .env.just
cmd='m=$(git worktree list --porcelain | sed -n "1s/^worktree //p"); f="$m/scripts/copy-build-scratch-env"; test ! -f "$f" || sh "$f"'
git config --local hook.build-scratch-env.command "$cmd"
git config --local --replace-all hook.build-scratch-env.event post-checkout
git worktree add -q --detach "$SCRATCH_DIR/linked" HEAD
cmp .env.just "$SCRATCH_DIR/linked/.env.just"
```

- Run `scripts/wait-for-cpu` against controlled `/proc/stat` samples or `--window 1 -- true` on Linux.

```sh verify feat.cpu-wait
printf 'cpu  100 0 0 100 0 0 0 0\n' > "$SCRATCH_DIR/stat"
cat > "$SCRATCH_DIR/sleep" <<'EOF'
#!/bin/sh
printf 'cpu  110 0 0 190 0 0 0 0\n' > "$WAIT_FOR_CPU_PROC_STAT"
EOF
chmod +x "$SCRATCH_DIR/sleep"
WAIT_FOR_CPU_PROC_STAT="$SCRATCH_DIR/stat" WAIT_FOR_CPU_SLEEP_CMD="$SCRATCH_DIR/sleep" \
    "$REPO_ROOT/scripts/wait-for-cpu" --window 1 -- true
```

- Run `scripts/verify_features.py --list --strict-coverage` to confirm every declared sub-feature has either an automated proof or an explicit manual/judgment entry, and run `scripts/audit_tests.py` against a clean test directory.

```sh verify feat.verify-features feat.test-audit
python3 -B "$REPO_ROOT/scripts/verify_features.py" --repo-root "$REPO_ROOT" --list --strict-coverage --json > "$EVIDENCE_DIR/features.json"
python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); assert d["summary"]["errors"] == 0 and d["summary"]["uncovered"] == 0' "$EVIDENCE_DIR/features.json"
python3 -B "$REPO_ROOT/scripts/audit_tests.py" --json "$REPO_ROOT/tests" > "$EVIDENCE_DIR/audit.json"
python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); assert d["summary"]["total"] == 0 and d["files_scanned"] >= 1' "$EVIDENCE_DIR/audit.json"
```

## Gotchas

Without a configured scratch root the wrapper runs the command with its existing environment.
The CPU gate proceeds after its wait limit unless you pass `--fail-on-timeout`.
The installer tests use substitutes for all four host CLIs in disposable homes. They exercise installation, updates from a changed checkout and uninstallation.
