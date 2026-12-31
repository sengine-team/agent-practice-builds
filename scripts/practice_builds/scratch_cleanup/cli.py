"""Argument parsing and reporting for clean-scratch."""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Mapping

OWNER_RE = re.compile(r"(?:dispatch|pane|session):[A-Za-z0-9._:-]{1,128}")


@dataclass(slots=True)
class Report:
    dry_run: bool
    in_use: set[Path] = field(default_factory=set)
    reclaimed_bytes: int = 0
    reclaimed_inodes: int = 0
    removed: list[str] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    unreadable_processes: list[str] = field(default_factory=list)
    scan_roots: tuple[Path, ...] = ()
    procfs_scanned: bool = False


HELP = """Usage: clean-scratch [OPTIONS]

Reclaim stale scratch and temp directories. Default is --dry-run.

Options:
  --dry-run         report reclaimable paths without deleting
  --apply           delete eligible stale paths
  --json            write a JSON report to stdout
  --config PATH     host.toml path; default is XDG agent-practice/host.toml
  --allow PATTERN   only reclaim matching child names under fast_tmp (repeatable)
  --owner KIND:ID   only this owner's marked build runs, at any age
  -h, --help        show this help text and exit

/tmp itself is reported and skipped whole; with --owner, each entry in it is
reported and skipped instead. Roots inside /tmp are refused, and
no option makes this command delete there.
"""


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="clean-scratch",
        description="Reclaim stale scratch and temp directories. Default is --dry-run.",
        add_help=False,
    )
    parser.add_argument("-h", "--help", action="store_true")
    parser.add_argument("--dry-run", action="store_true", help="report reclaimable paths without deleting")
    parser.add_argument("--apply", action="store_true", help="delete eligible stale paths")
    parser.add_argument("--json", action="store_true", help="write a JSON report to stdout")
    parser.add_argument("--config", type=Path, help="host.toml path; default is XDG agent-practice/host.toml")
    parser.add_argument("--allow", action="append", default=[], help="only reclaim matching child names under fast_tmp")
    parser.add_argument("--owner", help="only this owner's marked build runs, at any age")
    args = parser.parse_args(argv)
    if args.dry_run and args.apply:
        parser.error("use either --dry-run or --apply")
    owner: str | None = args.owner
    if owner is not None and OWNER_RE.fullmatch(owner) is None:
        parser.error("--owner must be dispatch:, pane: or session: plus [A-Za-z0-9._:-]{1,128}")
    return args


def emit(report: Report, as_json: bool) -> None:
    if as_json:
        payload: Mapping[str, object] = {
            "dry_run": report.dry_run,
            "reclaimed_bytes": report.reclaimed_bytes,
            "reclaimed_inodes": report.reclaimed_inodes,
            "removed": report.removed,
            "skipped": report.skipped,
            "unreadable_processes": report.unreadable_processes,
        }
        print(json.dumps(payload, indent=2))
        return
    prefix = "dry-run: would reclaim" if report.dry_run else "reclaimed"
    print(f"{prefix} {report.reclaimed_bytes} bytes and {report.reclaimed_inodes} inodes")
    for item in report.skipped:
        print(f"skipped {item['path']}: {item['reason']}")
    if report.unreadable_processes:
        pids = " ".join(report.unreadable_processes)
        print(f"note: ignored unreadable fds, maps or environ of same-user processes: {pids}")
