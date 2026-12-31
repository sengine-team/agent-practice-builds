---
kind: feature
status: active
last_verified: 2026-12-13
actors: [human, llm]
surfaces: [cli]
source_paths:
  - install.sh
  - scripts/with-build-scratch
  - scripts/clean-*
  - scripts/clean_scratch.py
  - scripts/install-helper-package
  - scripts/dropped-helpers.sha256
  - scripts/practice_builds/host.py
  - scripts/practice_builds/queue_core/**
  - scripts/practice_builds/scratch_cleanup/**
  - scripts/copy-build-scratch-env
  - scripts/wait-for-cpu
  - scripts/build-queue
  - scripts/build_queue.py
  - scripts/verify_features.py
  - scripts/feature_proofs/**
  - scripts/audit_tests.py
  - scripts/smell_audit/**
  - scripts/test_roi.py
  - scripts/test_roi/**
  - justfile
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
- `feat.cpu-wait` (`llm` / `cli`) Wait for a slot in the host-wide build queue before running a heavy command, and show who holds and who waits with `build-queue status`.
- `feat.clean-scratch` (`human` / `cli`) Reclaim stale temp and scratch directories from optional `host.toml` settings.
- `feat.verify-features` (`human` / `cli`) Run deterministic fenced shell proof blocks from `docs/features/*.md` in isolated scratch directories while separating manual/judgment checks.
- `feat.test-audit` (`llm` / `cli`) Scan Python, Bash, TypeScript/JavaScript, and Rust test files statically (`--profile gate|audit`, `--metrics`, `--include-helpers`) and build Test ROI timing/probe/triage reports via `scripts/test_roi.py`.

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

- Run `scripts/clean-scratch` to preview stale temp and scratch cleanup. The command reads optional `${XDG_CONFIG_HOME:-$HOME/.config}/agent-practice/host.toml`. `[fast_tmp]` may set `path`, `byte_watermark_pct` and `inode_watermark_pct` eviction limits (unset means no pressure eviction; `warn_bytes_pct` and `warn_inodes_pct` are spill warnings and are ignored), `max_age_hours` (default 24), and `skip`, `descend` and `allow` name lists. For ordinary `[fast_tmp]` roots, `agent-ops` is skipped, and `pytest-of-*`, `aoci` and `apd-ci` are shared roots whose children age separately. `[disk_scratch]` may set `path`, `max_age_days` (default 14) and `max_size_gb`. A configured `path` must already be a directory. Missing paths fall back to `TMPDIR` and `BUILD_SCRATCH_ROOT` when those variables name directories. Eligible children include files and directories. The default is `--dry-run`. Pass `--apply` to delete, `--json` for a machine report of reclaimed bytes and inodes, `--config` to name another host file, and repeatable `--allow PATTERN` to restrict `fast_tmp` cleanup to matching child names. Age uses the newest `mtime` and `ctime` in the tree. Cleanup skips a directory whose lock PID is still alive, whose flock is busy, that still has a live Unix socket, that is referenced by a live user process (cwd, open fd, mapped file, `TMPDIR` or `argv`), or that crosses a device or mount boundary, and it removes leftover lock or socket files whose owner process is gone. If a watermark or size limit is still exceeded after age cleanup, it removes the oldest remaining eligible children until usage is back under the limit, never evicting a child that changed within the last hour. A lock, PID or socket directly in a root protects only itself. `--owner KIND:ID` limits a run to build runs whose `.build-scratch-owner` marker equals the argument, at any age. `with-build-scratch` writes that marker under the run lock as `dispatch:`, `pane:` or `session:` plus the ID from `AGENT_OPS_DISPATCH_ID`, `HERDR_PANE_ID` or `CLAUDE_SESSION_ID`, first set wins. Owner cleanup ignores unmarked runs and still skips a run whose flock is busy, that has a live PID file or socket, that crosses a mount boundary, or that a user process uses as cwd, open file, mapped file, `TMPDIR` or `argv`. A malformed owner exits 2.

  `clean-scratch` never deletes in `/tmp`. As the fast temp root, `/tmp` is reported as `protected-temp-root` and skipped whole, with exit 0, whatever the allow-list says. With `--owner`, each entry in `/tmp` is reported and skipped instead. The cleaner refuses any other root inside `/tmp`, and `/tmp` as the disk root. Generic and owner cleanup skip paths that are inside `/tmp` or contain it. These rules also apply when `/tmp`, or a folder in its filesystem, is bind-mounted under another path. On Linux the cleaner compares device, inode and mount-table position, and refuses a path it cannot identify. Elsewhere it compares device and inode, which does not detect a separate mount of a folder inside `/tmp`. A different filesystem mounted inside `/tmp` is recognised only by its path there. An overlay mount whose upper folder is inside `/tmp` is not recognised, so do not use one as a scratch root. [The manual](../manual.md#why-clean-scratch-leaves-tmp-alone) gives the reason.

```sh verify feat.clean-scratch
mkdir "$SCRATCH_DIR/fast" "$SCRATCH_DIR/disk" "$SCRATCH_DIR/fast/stale"
printf 'old\n' > "$SCRATCH_DIR/fast/stale/data"
cat > "$SCRATCH_DIR/host.toml" <<EOF
[fast_tmp]
path = "$SCRATCH_DIR/fast"
max_age_hours = 0
[disk_scratch]
path = "$SCRATCH_DIR/disk"
max_age_days = 0
EOF
python3 -B "$REPO_ROOT/scripts/clean_scratch.py" --config "$SCRATCH_DIR/host.toml" --json > "$EVIDENCE_DIR/clean.json"
python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["dry_run"] is True and d["reclaimed_bytes"] >= 0' "$EVIDENCE_DIR/clean.json"
test -d "$SCRATCH_DIR/fast/stale"
python3 -B "$REPO_ROOT/scripts/clean_scratch.py" --config "$SCRATCH_DIR/host.toml" --apply --json > "$EVIDENCE_DIR/clean-apply.json"
test ! -e "$SCRATCH_DIR/fast/stale"
```

- On Linux, run `scripts/wait-for-cpu -- COMMAND` with `BUILD_QUEUE_STATE_DIR` pointing at a scratch folder. COMMAND runs in a queue slot, and `build-queue status --json` run inside it shows that slot as held. A nested `wait-for-cpu` inside the slot returns at once. While another process holds the only slot, a call with `--max-wait 0 --fail-on-timeout` exits 124 without running its command.

```sh verify feat.cpu-wait
# The queue reads /proc, so it runs unqueued elsewhere; this proof applies to Linux only.
[ "$(uname -s)" = Linux ] || exit 0
export BUILD_QUEUE_STATE_DIR="$SCRATCH_DIR/queue" BUILD_QUEUE_CONFIG="$SCRATCH_DIR/host.toml" BUILD_QUEUE_POLL=0.05
export PATH="$REPO_ROOT/scripts:$PATH"
printf '[build_queue]\nslots = 1\n' > "$BUILD_QUEUE_CONFIG"
wait-for-cpu -- sh -c 'wait-for-cpu --max-wait 0 --fail-on-timeout -- build-queue status --json' > "$EVIDENCE_DIR/held.json"
python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); assert len(d["held"]) == 1 and d["held"][0]["mode"] == "anchored"' "$EVIDENCE_DIR/held.json"
wait-for-cpu -- sh -c 'while [ ! -e "$1" ]; do sleep 0.05; done' _ "$SCRATCH_DIR/release" &
holder=$!
until build-queue status | grep -q '1 of 1 slots held'; do sleep 0.05; done
status=0
wait-for-cpu --max-wait 0 --fail-on-timeout -- touch "$SCRATCH_DIR/ran" || status=$?
touch "$SCRATCH_DIR/release"
wait "$holder"
test "$status" -eq 124
test ! -e "$SCRATCH_DIR/ran"
```

- Run `scripts/verify_features.py --list --strict-coverage` to confirm every declared sub-feature has either an automated proof or an explicit manual/judgment entry, and run `scripts/audit_tests.py` against a clean test directory.

```sh verify feat.verify-features feat.test-audit
python3 -B "$REPO_ROOT/scripts/verify_features.py" --repo-root "$REPO_ROOT" --list --strict-coverage --json > "$EVIDENCE_DIR/features.json"
python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); assert d["summary"]["errors"] == 0 and d["summary"]["uncovered"] == 0' "$EVIDENCE_DIR/features.json"
python3 -B "$REPO_ROOT/scripts/audit_tests.py" --json "$REPO_ROOT/tests" > "$EVIDENCE_DIR/audit.json"
python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); assert d["summary"]["total"] == 0 and d["files_scanned"] >= 1' "$EVIDENCE_DIR/audit.json"
python3 -B "$REPO_ROOT/scripts/audit_tests.py" --profile audit --metrics --exit-zero --json "$REPO_ROOT/tests/test_skills.py" > "$EVIDENCE_DIR/audit-metrics.json"
python3 -B "$REPO_ROOT/scripts/test_roi.py" report --audit "$EVIDENCE_DIR/audit-metrics.json" --json > "$EVIDENCE_DIR/roi.json"
python3 -c 'import json, sys; d = json.load(open(sys.argv[1])); assert d["schema"] == "test-roi-report/v1" and d["vital_signs"]["files_evaluated"] == 1' "$EVIDENCE_DIR/roi.json"
```

## Gotchas

Without a configured scratch root the wrapper runs the command with its existing environment.
The CPU gate proceeds after its wait limit unless you pass `--fail-on-timeout`.
`clean-scratch` writes nothing unless `--apply` is set. A missing `host.toml` is valid: the command then uses `TMPDIR` and `BUILD_SCRATCH_ROOT` when those variables name directories.
The installer tests use substitutes for all four host CLIs in disposable homes. They exercise installation, updates from a changed checkout and uninstallation.
