"""List the children of a scratch root that cleanup may consider."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .mounts import scan
from .policy import CleanError, Layout, matches, shared_root
from .procfs import owned_by_user
from .tmp import overlaps_tmp

if TYPE_CHECKING:
    from pathlib import Path

    from .cli import Report
    from .mounts import Tree


def list_children(root: Path) -> list[Path]:
    try:
        return list(root.iterdir())
    except OSError as exc:
        raise CleanError(f"cannot list {root}: {exc}") from exc


def candidates(
    root: Path,
    layout: Layout,
    report: Report,
    mounts: frozenset[Path],
    recent_after: float,
) -> list[tuple[Path, Tree]]:
    """Scan root's children, oldest first. Children newer than recent_after are dropped, partly read."""
    paths: list[Path] = []
    for child in list_children(root):
        if matches(child.name, layout.skip):
            report.skipped.append({"path": str(child), "reason": "excluded"})
        elif child in mounts:
            report.skipped.append({"path": str(child), "reason": "cross-device"})
        elif shared_root(child, layout, owned_by_user) and not overlaps_tmp(child):
            try:
                paths.extend(child.iterdir())
            except OSError:
                report.skipped.append({"path": str(child), "reason": "unreadable"})
        else:
            paths.append(child)
    found: list[tuple[Path, Tree]] = []
    for path in paths:
        tree = scan_candidate(path, layout, report, mounts, recent_after)
        if tree is not None and tree.newest <= recent_after:
            found.append((path, tree))
    found.sort(key=lambda item: item[1].newest)
    return found


def scan_candidate(
    path: Path,
    layout: Layout,
    report: Report,
    mounts: frozenset[Path],
    recent_after: float,
) -> Tree | None:
    try:
        reason = None
        if layout.allow and not matches(path.name, layout.allow):
            reason = "not-allowed"
        elif not path.is_symlink() and overlaps_tmp(path):
            reason = "protected-temp-root"
        if reason is None:
            if path.is_symlink():
                return None
            return scan(path, mounts, recent_after)
    except (OSError, RuntimeError):
        reason = "unreadable"
    report.skipped.append({"path": str(path), "reason": reason})
    return None
