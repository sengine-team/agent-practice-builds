#!/usr/bin/env python3
"""Reclaim stale scratch and temp directories from optional host.toml settings."""

from __future__ import annotations

import sys

if __package__:
    from .practice_builds.scratch_cleanup.cli import HELP, Report, emit, parse_args
    from .practice_builds.scratch_cleanup.config import config_file, load_settings
    from .practice_builds.scratch_cleanup.owner import clean_owner
    from .practice_builds.scratch_cleanup.policy import CleanError
    from .practice_builds.scratch_cleanup.procfs import process_paths_in_use
    from .practice_builds.scratch_cleanup.sweep import (
        clean_disk,
        clean_fast,
        validate_root,
    )
else:
    from practice_builds.scratch_cleanup.cli import HELP, Report, emit, parse_args
    from practice_builds.scratch_cleanup.config import config_file, load_settings
    from practice_builds.scratch_cleanup.owner import clean_owner
    from practice_builds.scratch_cleanup.policy import CleanError
    from practice_builds.scratch_cleanup.procfs import process_paths_in_use
    from practice_builds.scratch_cleanup.sweep import (
        clean_disk,
        clean_fast,
        validate_root,
    )


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.help:
        print(HELP, end="")
        return 0
    try:
        settings = load_settings(config_file(args.config))
        validate_root(settings.fast_tmp.path, disk=False)
        validate_root(settings.disk_scratch.path, disk=True)
        owner: str | None = args.owner
        if owner is not None:
            report = Report(dry_run=not args.apply)
            clean_owner(settings, owner, report)
        else:
            report = Report(dry_run=not args.apply)
            report.in_use = process_paths_in_use(unreadable=report.unreadable_processes)
            clean_fast(settings.fast_tmp, report, tuple(args.allow))
            clean_disk(settings.disk_scratch, report)
    except (CleanError, OSError) as exc:
        print(f"clean-scratch: {exc}", file=sys.stderr)
        return 1
    emit(report, args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
