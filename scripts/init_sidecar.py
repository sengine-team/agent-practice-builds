#!/usr/bin/env python3
"""Initialize a sidecar build directory for an unowned upstream repository."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

if __package__:
    from .practice_builds.sidecar_init.checks import (
        SIDECAR_TOML,
        SidecarInitError,
        detect_test_cmd,
        sanitize_project,
        validate_paths,
    )
    from .practice_builds.sidecar_init.documents import (
        render_features_readme,
        render_justfile,
        render_verify_skill,
        toml_quote,
    )
    from .practice_builds.sidecar_init.scratch_scripts import (
        CLEAN_BUILD_SCRATCH_SCRIPT,
        WITH_BUILD_SCRATCH_TEMPLATE,
    )
else:
    from practice_builds.sidecar_init.checks import (
        SIDECAR_TOML,
        SidecarInitError,
        detect_test_cmd,
        sanitize_project,
        validate_paths,
    )
    from practice_builds.sidecar_init.documents import (
        render_features_readme,
        render_justfile,
        render_verify_skill,
        toml_quote,
    )
    from practice_builds.sidecar_init.scratch_scripts import (
        CLEAN_BUILD_SCRATCH_SCRIPT,
        WITH_BUILD_SCRATCH_TEMPLATE,
    )

POINTER_REL = Path("info") / "agent-practice-sidecar"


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


@dataclass(frozen=True, slots=True)
class InitOptions:
    """Choices for a new sidecar; the test command and project name are worked out when unset."""

    test_cmd: str | None = None
    project_name: str | None = None
    require_clean: bool = False
    pytest_marker: bool = False
    force: bool = False


def choose_test_cmd(options: InitOptions, upstream: Path) -> tuple[str, bool]:
    """Return the test command, and whether the recipe gets the pytest marker."""
    if options.test_cmd is None:
        command, marked = detect_test_cmd(upstream)
    else:
        command = options.test_cmd.strip()
        if not command:
            raise SidecarInitError("--test-cmd must not be empty")
        marked = "pytest" in command
    return command, options.pytest_marker or marked


def write_executable(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)


def write_missing(documents: dict[Path, str]) -> list[Path]:
    """Write each document that does not exist yet and return the ones written."""
    missing = [path for path in documents if not path.exists()]
    for path in missing:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(documents[path], encoding="utf-8")
    return missing


def init_sidecar(upstream_arg: Path, sidecar_arg: Path, options: InitOptions) -> InitResult:
    """Create sidecar.toml, sidecar justfile, scratch helpers, docs stubs, and Git pointer."""
    upstream, sidecar, common_dir = validate_paths(upstream_arg, sidecar_arg, options.require_clean, options.force)
    project = sanitize_project(options.project_name, sidecar)
    test_cmd, use_marker = choose_test_cmd(options, upstream)

    scripts_dir = sidecar / "scripts"
    scripts_dir.mkdir(parents=True, exist_ok=True)
    toml_path = sidecar / SIDECAR_TOML
    toml_path.write_text(f"app_root = {toml_quote(str(upstream))}\nproject = {toml_quote(project)}\n", encoding="utf-8")
    wrapper_path, cleaner_path = scripts_dir / "with-build-scratch", scripts_dir / "clean-build-scratch"
    write_executable(wrapper_path, WITH_BUILD_SCRATCH_TEMPLATE.format(project=project))
    write_executable(cleaner_path, CLEAN_BUILD_SCRATCH_SCRIPT)
    justfile_path = sidecar / "justfile"
    justfile_path.write_text(render_justfile(upstream, project, test_cmd, use_marker), encoding="utf-8")
    documents = write_missing({
        sidecar / "docs" / "features" / "README.md": render_features_readme(project),
        sidecar / ".agents" / "skills" / "verify-app" / "SKILL.md": render_verify_skill(project),
    })

    pointer_file = common_dir / POINTER_REL
    pointer_file.parent.mkdir(parents=True, exist_ok=True)
    pointer_file.write_text(f"{sidecar}\n", encoding="utf-8")

    created = tuple(str(path) for path in (toml_path, wrapper_path, cleaner_path, justfile_path, *documents))
    return InitResult(upstream, sidecar, common_dir, pointer_file, toml_path, justfile_path, project, test_cmd, created)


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
        options = InitOptions(args.test_cmd, args.project_name, args.require_clean, args.pytest_marker, args.force)
        result = init_sidecar(args.upstream_repo, args.sidecar_dir, options)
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
