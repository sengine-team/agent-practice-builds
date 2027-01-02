# Scratch Cleanup (`clean-scratch`) and Sidecar Builds

## `clean-scratch` configuration and behavior

`clean-scratch` reclaims stale temp and scratch files and directories. It reads optional `${XDG_CONFIG_HOME:-$HOME/.config}/agent-practice/host.toml`:

- `[fast_tmp]`: accepts `path`, `byte_watermark_pct`, and `inode_watermark_pct` eviction limits (unset disables pressure eviction; `warn_bytes_pct` and `warn_inodes_pct` are spill warnings and ignored), `max_age_hours` (default `24`), and `skip` and `descend` name lists. `/tmp` itself is skipped whole. Under `[fast_tmp]`, `agent-ops` is never touched, and `pytest-of-*`, `aoci`, and `apd-ci` are shared roots whose children age separately.
- `[disk_scratch]`: accepts `path`, `max_age_days` (default `14`), and `max_size_gb`. Omitted paths fall back to `TMPDIR` and `BUILD_SCRATCH_ROOT` when those variables name directories. A configured path must already be a directory. Keep machine paths in that local file rather than shared defaults.
- **Flags:** defaults to `--dry-run`; pass `--apply` to delete, `--json` for reclaimed bytes/inodes, and `--owner KIND:ID` to target runs whose `.build-scratch-owner` marker matches at any age (a malformed owner exits 2).
- **Safety guards:** skips directories whose lock PID is alive, whose flock is busy, or that hold a live Unix socket; removes leftover lock or socket files whose owner process is gone. Under watermark/size pressure after age cleanup, evicts the oldest remaining eligible children until usage drops below the limit, never evicting a child modified within the last hour.
- **Owner markers:** `with-build-scratch` writes `.build-scratch-owner` under the run lock as `dispatch:`, `pane:`, or `session:` plus the first set ID among `AGENT_OPS_DISPATCH_ID`, `HERDR_PANE_ID`, and `CLAUDE_SESSION_ID`. Owner cleanup ignores unmarked runs and still skips busy flocks, live PID files/sockets, or paths used by a user process as cwd, open file, mapped file, or `TMPDIR`.

## Sidecar build resolution and layout

Run `init-sidecar <upstream_repo> <sidecar_dir>` to scaffold a sidecar in one step. It creates `sidecar.toml` recording `app_root`, a sidecar `justfile` (`APP_ROOT`, `_wait-cpu`, `BUILD_SCRATCH_ROOT`, `test`, `check`, `ci`, `clean`), executable scratch wrappers under `scripts/`, initial `docs/features/README.md` and `.agents/skills/verify-app/SKILL.md`, and the local-only pointer `<git-common-dir>/info/agent-practice-sidecar` (shared across linked worktrees and invisible to `git status`). Options: `--require-clean`, `--test-cmd`, `--project-name`, `--pytest-marker`, `--force`, `--json`.

All Builds tools and hooks resolve sidecars in this exact 4-tier order:

1. Explicit `--sidecar <dir>` flag or `AGENT_PRACTICE_SIDECAR` environment variable.
2. Local-only pointer `<git-common-dir>/info/agent-practice-sidecar` resolved via `git rev-parse --git-common-dir`.
3. Sidecar-side `sidecar.toml` (with `app_root = "<path>"`) when invoked from inside the sidecar directory.
4. Optional fallback to `[sidecars.*]` in `~/.config/agent-ops/config.toml`.

When an upstream checkout has no local justfile and resolves a sidecar with one, the PreToolUse hook (`plugin/hooks/remind.py`) redirects raw test and build runners to `just --justfile <sidecar>/justfile ...` and suggests annotated pytest recipes with `--justfile`. `verify-features`, `feature-drift`, and `audit-tests` read `docs/features/` and the justfile from the sidecar while exercising the upstream tree through `APP_ROOT`, and fail non-zero naming the path when a configured sidecar is missing or unreadable.

Minimal sidecar `justfile` template:

```just
APP_ROOT := env("APP_ROOT", "../vendor-app")

_wait-cpu:
    @if command -v wait-for-cpu >/dev/null 2>&1; then wait-for-cpu; fi

test *args: _wait-cpu
    #!/bin/sh
    set -eu
    [ -n "${APP_ROOT-}" ] || { echo "missing APP_ROOT" >&2; exit 1; }
    [ -d "$APP_ROOT" ] || { echo "APP_ROOT is not a directory: $APP_ROOT" >&2; exit 1; }
    exec scripts/with-build-scratch sh -c 'cd "$APP_ROOT" && python3 -m pytest "$@"' sh "$@"

check: _wait-cpu test
ci: _wait-cpu check
```

Keep the upstream project's native commands in those recipe bodies. Run `just ci` from the sidecar, or `just --justfile <sidecar>/justfile ci`. A missing sidecar justfile, missing `APP_ROOT`, or non-directory `APP_ROOT` fails with a named error.
