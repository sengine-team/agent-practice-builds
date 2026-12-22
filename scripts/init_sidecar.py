#!/usr/bin/env python3
"""Initialize a sidecar build directory for an unowned upstream repository."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

POINTER_REL = Path("info") / "agent-practice-sidecar"
SIDECAR_TOML = "sidecar.toml"
SAFE_PROJECT_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class SidecarInitError(Exception):
    """Raised when sidecar initialization preconditions fail."""

WITH_BUILD_SCRATCH_TEMPLATE = """#!/bin/sh
# Hold the run directory lock while the command and its children use TMPDIR.
set -eu

if [ "${{BUILD_SCRATCH_ROOT+x}}" != x ]; then
\texec "$@"
fi
if [ -z "$BUILD_SCRATCH_ROOT" ]; then
\tprintf '%s\\n' 'build scratch: BUILD_SCRATCH_ROOT is not an accessible directory: <empty>' >&2
\texit 1
fi

case $BUILD_SCRATCH_ROOT in
/* | ./* | ../*) scratch_root_input=$BUILD_SCRATCH_ROOT ;;
*) scratch_root_input=./$BUILD_SCRATCH_ROOT ;;
esac
if scratch_root=$(
\tCDPATH=''
\texport CDPATH
\tcd "$scratch_root_input" 2>/dev/null && pwd -P
); then
\t:
else
\tprintf 'build scratch: BUILD_SCRATCH_ROOT is not an accessible directory: %s\\n' "$BUILD_SCRATCH_ROOT" >&2
\texit 1
fi
if /usr/bin/env flock --version >/dev/null 2>&1; then
\t:
else
\tprintf 'build scratch: flock is required when BUILD_SCRATCH_ROOT is set\\n' >&2
\texit 1
fi
project={project}
if run_dir=$(mktemp -d "$scratch_root/$project.XXXXXXXX"); then
\t:
else
\tprintf 'build scratch: cannot create a private run directory under %s\\n' "$scratch_root" >&2
\texit 1
fi

export TMPDIR="$run_dir"
# shellcheck disable=SC2016
exec /usr/bin/env flock --exclusive "$run_dir" sh -ec '
\tproject=$1
\tshift
\tprintf "%s\\n" "$project" > "$TMPDIR/.build-scratch-project"
\towner=
\tif [ -n "${{AGENT_OPS_DISPATCH_ID-}}" ]; then owner=dispatch:$AGENT_OPS_DISPATCH_ID
\telif [ -n "${{HERDR_PANE_ID-}}" ]; then owner=pane:$HERDR_PANE_ID
\telif [ -n "${{CLAUDE_SESSION_ID-}}" ]; then owner=session:$CLAUDE_SESSION_ID
\tfi
\tif [ -n "$owner" ]; then
\t\towner_id=${{owner#*:}}
\t\tcase $owner_id in
\t\t*[!A-Za-z0-9._:-]*) owner_ok=no ;;
\t\t*) if [ "${{#owner_id}}" -le 128 ]; then owner_ok=yes; else owner_ok=no; fi ;;
\t\tesac
\t\tif [ "$owner_ok" = yes ]; then
\t\t\tprintf "%s\\n" "$owner" > "$TMPDIR/.build-scratch-owner"
\t\telse
\t\t\tprintf "build scratch: not recording invalid owner id\\n" >&2
\t\tfi
\tfi
\texec "$@"
' sh "$project" "$@"
"""

CLEAN_BUILD_SCRATCH_SCRIPT = """#!/bin/sh
# Reclaim this project's marked runs without waiting on active builds.
set -eu

if [ "$#" -ne 1 ] || [ -z "$1" ]; then
\tprintf '%s\\n' 'usage: clean-build-scratch PROJECT_PREFIX' >&2
\texit 2
fi
prefix=$1
case $prefix in
*/*)
\tprintf '%s\\n' 'build scratch: project name must be a single path component' >&2
\texit 2
\t;;
esac
if [ "${BUILD_SCRATCH_ROOT+x}" != x ]; then
\texit 0
fi
if [ -z "$BUILD_SCRATCH_ROOT" ]; then
\tprintf '%s\\n' 'build scratch: BUILD_SCRATCH_ROOT is not an accessible directory: <empty>' >&2
\texit 1
fi
case $BUILD_SCRATCH_ROOT in
/* | ./* | ../*) root_input=$BUILD_SCRATCH_ROOT ;;
*) root_input=./$BUILD_SCRATCH_ROOT ;;
esac
if root=$(
\tCDPATH=''
\texport CDPATH
\tcd "$root_input" 2>/dev/null && pwd -P
); then
\t:
else
\tprintf 'build scratch: BUILD_SCRATCH_ROOT is not an accessible directory: %s\\n' "$BUILD_SCRATCH_ROOT" >&2
\texit 1
fi

same_open_file() {
\topen_fd=$1
\topen_path=$2
\tif /usr/bin/env test "/dev/fd/$open_fd" -ef "$open_path"; then
\t\treturn 0
\tfi
\tcommand -v python3 >/dev/null 2>&1 || return 1
\tpython3 -c 'import os, sys
fd, path = int(sys.argv[1]), sys.argv[2]
try:
    opened, named = os.fstat(fd), os.stat(path)
except OSError:
    raise SystemExit(1)
raise SystemExit(0 if (opened.st_dev, opened.st_ino) == (named.st_dev, named.st_ino) else 1)' "$open_fd" "$open_path" || return $?
}

cleanup_locked_run() {
\tcleanup_started=true
\tlocked_run=$1
\tlocked_marker=$2
\tif /usr/bin/env flock --exclusive --nonblock --conflict-exit-code 75 9; then
\t\tif [ ! -L "$locked_run" ] && /usr/bin/env test -O "$locked_run" &&
\t\t\tsame_open_file 9 "$locked_run" &&
\t\t\t[ ! -L "$locked_marker" ] && [ -f "$locked_marker" ]; then
\t\t\tif printf '%s\\n' "$prefix" | cmp -s - "$locked_marker"; then
\t\t\t\t:
\t\t\telse
\t\t\t\tstatus=$?
\t\t\t\t[ "$status" -eq 1 ] && return 0
\t\t\t\tprintf 'build scratch: cannot compare marker: %s\\n' "$locked_marker" >&2
\t\t\t\treturn "$status"
\t\t\tfi
\t\t\t/usr/bin/env rm -rf --one-file-system -- "$locked_run" || return "$?"
\t\tfi
\telse
\t\tstatus=$?
\t\t[ "$status" -eq 75 ] || return "$status"
\tfi
}

for run in "$root"/"$prefix".*; do
\tmarker="$run/.build-scratch-project"
\t[ ! -L "$run" ] && [ -d "$run" ] && /usr/bin/env test -O "$run" &&
\t\t[ ! -L "$marker" ] && [ -f "$marker" ] || continue
\tcleanup_started=false
\t# shellcheck disable=SC2094
\tif cleanup_locked_run "$run" "$marker" 9<"$run"; then
\t\t:
\telse
\t\tstatus=$?
\t\tif [ "$cleanup_started" = false ]; then
\t\t\t[ ! -e "$run" ] && continue
\t\t\tprintf 'build scratch: cannot open %s\\n' "$run" >&2
\t\t\texit 1
\t\tfi
\t\texit "$status"
\tfi
done
"""


@dataclass(frozen=True, slots=True)
class InitResult:
    """Summary of an initialized sidecar build directory."""

    upstream_repo: Path
    sidecar_dir: Path
    git_common_dir: Path
    pointer_file: Path
    sidecar_toml: Path
    justfile: Path
    project: str
    test_cmd: str
    files_created: tuple[str, ...]


def _toml_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f'"{escaped}"'


def _just_quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _sanitize_project(raw: str | None, sidecar_dir: Path) -> str:
    if raw is not None:
        if not raw or "/" in raw or "\\" in raw or not SAFE_PROJECT_RE.match(raw):
            raise SidecarInitError(f"invalid --project-name (use letters, digits, '.', '_' or '-'): {raw!r}")
        return raw
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", sidecar_dir.name).strip("-.")
    return cleaned or "sidecar-build"


def _git_common_dir_via_git(upstream: Path) -> Path:
    try:
        proc = subprocess.run(
            ["git", "-C", str(upstream), "rev-parse", "--git-common-dir"],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError as exc:
        raise SidecarInitError(f"git is required to resolve --git-common-dir: {exc}") from exc
    if proc.returncode != 0 or not proc.stdout.strip():
        raise SidecarInitError(f"APP_ROOT is not a git repository: {upstream}")
    raw = Path(proc.stdout.strip())
    return (raw if raw.is_absolute() else upstream / raw).resolve()


def _check_clean_upstream(upstream: Path) -> None:
    proc = subprocess.run(
        ["git", "-C", str(upstream), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise SidecarInitError(f"git status failed for APP_ROOT: {upstream}")
    if proc.stdout.strip():
        raise SidecarInitError(f"upstream repository is dirty: {upstream}")


def _detect_test_cmd(upstream: Path) -> tuple[str, bool]:
    if (upstream / "pyproject.toml").is_file() or (upstream / "pytest.ini").is_file():
        return "python3 -m pytest", True
    if (upstream / "Cargo.toml").is_file():
        return "cargo test", False
    if (upstream / "package.json").is_file():
        return "npm test", False
    if (upstream / "go.mod").is_file():
        return "go test ./...", False
    tests_dir = upstream / "tests"
    if tests_dir.is_dir() and any(tests_dir.glob("test_*.py")):
        return "python3 -B -m unittest discover -s tests", False
    return 'test -d "$APP_ROOT"', False


def _escape_just_single_sh(command: str) -> str:
    return command.replace("'", "'\\''").replace("{{", '{{"{{"}}')


def _render_justfile(upstream: Path, project: str, test_cmd: str, pytest_marker: bool) -> str:
    marker_line = "# agent-practice-builds: pytest\n" if pytest_marker else ""
    is_pytest = "pytest" in test_cmd
    pytest_env = '        export PYTEST_ADDOPTS="${PYTEST_ADDOPTS:+${PYTEST_ADDOPTS} }-o cache_dir=${TMPDIR:-/tmp}/pytest-cache"\n' if is_pytest else ""
    safe_cmd = _escape_just_single_sh(test_cmd)
    exec_body = f'{safe_cmd} "$@"' if test_cmd != 'test -d "$APP_ROOT"' else safe_cmd
    return (
        "# Sidecar build interface generated by init-sidecar. Run just ci for the full gate.\n"
        'set shell := ["sh", "-eu", "-c"]\n'
        'set dotenv-filename := ".env.just"\n'
        "set positional-arguments\n\n"
        f'APP_ROOT := env("APP_ROOT", {_just_quote(str(upstream))})\n'
        f"PROJECT := {_just_quote(project)}\n\n"
        "# List available sidecar recipes.\n"
        "default:\n"
        "    @just --list --unsorted\n\n"
        "# Wait for spare CPU before test, check, and ci. No-op if wait-for-cpu is missing.\n"
        "_wait-cpu:\n"
        "    @if command -v wait-for-cpu >/dev/null 2>&1; then wait-for-cpu; fi\n\n"
        "# Fail with a named error when APP_ROOT is unset or not a directory.\n"
        "_check-app-root:\n"
        '    @test -n "{{APP_ROOT}}" || { echo "missing APP_ROOT" >&2; exit 1; }\n'
        '    @test -d "{{APP_ROOT}}" || { echo "APP_ROOT is not a directory: {{APP_ROOT}}" >&2; exit 1; }\n\n'
        f"{marker_line}"
        '[doc("Run upstream tests against APP_ROOT inside isolated scratch space.")]\n'
        "test *args: _wait-cpu _check-app-root\n"
        "    #!/bin/sh\n"
        "    set -eu\n"
        '    export APP_ROOT="{{APP_ROOT}}"\n'
        "    export PYTHONDONTWRITEBYTECODE=1\n"
        '    exec "{{justfile_directory()}}/scripts/with-build-scratch" sh -eu -c \'\n'
        "        root=$1\n"
        "        shift\n"
        f"{pytest_env}"
        '        cd "$root"\n'
        f"        {exec_body}\n"
        '    \' sh "$APP_ROOT" "$@"\n\n'
        "# Run isolated work budgets kept in the sidecar, outside the upstream tree.\n"
        "test-perf: _check-app-root\n"
        '    @set -- perf/test_*.py; test -f "$1" || { echo "missing perf/test_*.py" >&2; exit 1; }\n'
        '    APP_ROOT="{{APP_ROOT}}" scripts/with-build-scratch python3 -B -m unittest discover -s perf -p "test_*.py"\n\n'
        "# Run sidecar verification checks against APP_ROOT.\n"
        "check: _wait-cpu _check-app-root test\n"
        '    @if [ -d perf ]; then just test-perf; fi\n\n'
        "# Full sidecar gate.\n"
        "ci: _wait-cpu check\n\n"
        "# Reclaim completed sidecar scratch runs.\n"
        "clean:\n"
        '    @"{{justfile_directory()}}/scripts/clean-build-scratch" "{{PROJECT}}"\n'
    )


def _render_features_readme(project: str) -> str:
    return (
        "---\n"
        "kind: process\n"
        "status: active\n"
        "---\n\n"
        f"# {project} sidecar features\n\n"
        "Describe public behavior of the upstream app in `docs/features/*.md` and run `verify_features.py` from this sidecar.\n"
    )


def _render_verify_skill(project: str) -> str:
    return (
        "---\n"
        "name: verify-app\n"
        f"description: Use when verifying {project} through its sidecar build recipes without modifying the upstream checkout.\n"
        "---\n\n"
        f"# Verify {project} (sidecar)\n\n"
        "Run `just ci` from this sidecar directory and confirm `git -C \"$APP_ROOT\" status --porcelain` stays empty.\n"
    )


def _validate_paths(upstream_arg: Path, sidecar_arg: Path, require_clean: bool, force: bool) -> tuple[Path, Path, Path]:
    if not str(upstream_arg).strip():
        raise SidecarInitError("missing APP_ROOT")
    upstream_exp = upstream_arg.expanduser()
    if not upstream_exp.exists():
        raise SidecarInitError(f"missing APP_ROOT: {upstream_arg}")
    if not upstream_exp.is_dir():
        raise SidecarInitError(f"APP_ROOT is not a directory: {upstream_arg}")
    upstream = upstream_exp.resolve()
    common_dir = _git_common_dir_via_git(upstream)
    sidecar = sidecar_arg.expanduser().resolve()
    if sidecar.exists() and not sidecar.is_dir():
        raise SidecarInitError(f"sidecar_dir is not a directory: {sidecar_arg}")
    if sidecar == upstream or upstream in sidecar.parents:
        raise SidecarInitError(f"sidecar_dir must be outside APP_ROOT: {sidecar_arg}")
    if sidecar in upstream.parents:
        raise SidecarInitError(f"sidecar_dir must not enclose APP_ROOT: {sidecar_arg}")
    if require_clean:
        _check_clean_upstream(upstream)
    if not force:
        for existing in (sidecar / SIDECAR_TOML, sidecar / "justfile"):
            if existing.exists():
                raise SidecarInitError(f"sidecar already initialized (pass --force to overwrite): {existing}")
    return upstream, sidecar, common_dir


def init_sidecar(
    upstream_arg: Path,
    sidecar_arg: Path,
    *,
    test_cmd: str | None = None,
    project_name: str | None = None,
    require_clean: bool = False,
    pytest_marker: bool = False,
    force: bool = False,
) -> InitResult:
    """Create sidecar.toml, sidecar justfile, scratch helpers, docs stubs, and Git pointer."""
    upstream, sidecar, common_dir = _validate_paths(upstream_arg, sidecar_arg, require_clean, force)
    project = _sanitize_project(project_name, sidecar)
    if test_cmd is not None:
        resolved_cmd = test_cmd.strip()
        if not resolved_cmd:
            raise SidecarInitError("--test-cmd must not be empty")
        use_marker = pytest_marker or ("pytest" in resolved_cmd)
    else:
        resolved_cmd, auto_marker = _detect_test_cmd(upstream)
        use_marker = pytest_marker or auto_marker

    created: list[str] = []
    sidecar.mkdir(parents=True, exist_ok=True)
    scripts_dir = sidecar / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)

    toml_path = sidecar / SIDECAR_TOML
    toml_path.write_text(f"app_root = {_toml_quote(str(upstream))}\nproject = {_toml_quote(project)}\n", encoding="utf-8")
    created.append(str(toml_path))

    wrapper_path = scripts_dir / "with-build-scratch"
    wrapper_path.write_text(WITH_BUILD_SCRATCH_TEMPLATE.format(project=project), encoding="utf-8")
    wrapper_path.chmod(0o755)
    created.append(str(wrapper_path))

    cleaner_path = scripts_dir / "clean-build-scratch"
    cleaner_path.write_text(CLEAN_BUILD_SCRATCH_SCRIPT, encoding="utf-8")
    cleaner_path.chmod(0o755)
    created.append(str(cleaner_path))

    justfile_path = sidecar / "justfile"
    justfile_path.write_text(_render_justfile(upstream, project, resolved_cmd, use_marker), encoding="utf-8")
    created.append(str(justfile_path))

    features_readme = sidecar / "docs" / "features" / "README.md"
    if not features_readme.exists():
        features_readme.parent.mkdir(parents=True, exist_ok=True)
        features_readme.write_text(_render_features_readme(project), encoding="utf-8")
        created.append(str(features_readme))

    verify_skill = sidecar / ".agents" / "skills" / "verify-app" / "SKILL.md"
    if not verify_skill.exists():
        verify_skill.parent.mkdir(parents=True, exist_ok=True)
        verify_skill.write_text(_render_verify_skill(project), encoding="utf-8")
        created.append(str(verify_skill))

    pointer_file = common_dir / POINTER_REL
    pointer_file.parent.mkdir(parents=True, exist_ok=True)
    pointer_file.write_text(f"{sidecar}\n", encoding="utf-8")

    return InitResult(upstream, sidecar, common_dir, pointer_file, toml_path, justfile_path, project, resolved_cmd, tuple(created))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="init-sidecar",
        description="Initialize a sidecar build directory for an unowned upstream repository.",
    )
    parser.add_argument("upstream_repo", type=Path, help="Path to the upstream repository (APP_ROOT)")
    parser.add_argument("sidecar_dir", type=Path, help="Path to the companion sidecar directory")
    parser.add_argument("--test-cmd", default=None, help="Upstream test command invoked by the sidecar test recipe")
    parser.add_argument("--project-name", default=None, help="Scratch prefix name for BUILD_SCRATCH_ROOT runs")
    parser.add_argument("--require-clean", action="store_true", help="Fail if the upstream repository has uncommitted changes")
    parser.add_argument("--pytest-marker", action="store_true", help="Annotate the sidecar test recipe for pytest hook reminders")
    parser.add_argument("--force", action="store_true", help="Overwrite existing sidecar.toml and justfile")
    parser.add_argument("--json", action="store_true", help="Emit JSON summary")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = init_sidecar(
            args.upstream_repo,
            args.sidecar_dir,
            test_cmd=args.test_cmd,
            project_name=args.project_name,
            require_clean=args.require_clean,
            pytest_marker=args.pytest_marker,
            force=args.force,
        )
    except SidecarInitError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1 if "dirty" in str(exc) or "already initialized" in str(exc) else 2
    if args.json:
        payload = {
            "upstream_repo": str(result.upstream_repo),
            "sidecar_dir": str(result.sidecar_dir),
            "git_common_dir": str(result.git_common_dir),
            "pointer_file": str(result.pointer_file),
            "sidecar_toml": str(result.sidecar_toml),
            "justfile": str(result.justfile),
            "project": result.project,
            "test_cmd": result.test_cmd,
            "files_created": list(result.files_created),
        }
        print(json.dumps(payload, indent=2))
    else:
        print(f"Initialized sidecar build at {result.sidecar_dir}")
        print(f"APP_ROOT: {result.upstream_repo}")
        print(f"Pointer: {result.pointer_file}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
