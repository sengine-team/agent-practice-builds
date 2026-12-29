#!/usr/bin/env python3
"""Write verification-receipt/v1 receipts and decide whether a change has the receipts it needs."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

if __package__:
    from .practice_builds.receipts.checking import find_receipt
    from .practice_builds.receipts.recording import record
    from .practice_builds.receipts.store import UsageError, git
    from .practice_builds.receipts.surfaces import (
        builtin_globs,
        feature_surfaces,
        matches,
        tracked,
    )
else:
    from practice_builds.receipts.checking import find_receipt
    from practice_builds.receipts.recording import record
    from practice_builds.receipts.store import UsageError, git
    from practice_builds.receipts.surfaces import (
        builtin_globs,
        feature_surfaces,
        matches,
        tracked,
    )

STAGES = ("sandbox-install", "live-install", "live-capture")
KINDS = ("omarchy-plugin", "systemd-user", "host-config", "cli")


def verify(args: argparse.Namespace) -> int:
    repo = Path(args.repo)
    sha = git(repo, "rev-parse", "--verify", f"{args.sha}^{{commit}}").stdout.strip()
    base = git(repo, "rev-parse", "--verify", args.base).stdout.strip()
    files = tracked(repo, sha)
    changed = git(repo, "diff", "--name-only", "--no-renames", "-z", base, sha).stdout.split("\0")[:-1]
    surfaces = feature_surfaces(repo, sha, files)
    builtin = builtin_globs(files)
    covered = [g for _, globs in surfaces.values() for g in globs]
    problems = [f"uncovered: {p}" for p in changed if matches(p, builtin) and not matches(p, covered)]
    for surface, (kind, globs) in sorted(surfaces.items()):
        if not any(matches(p, globs) for p in changed):
            continue
        if kind not in KINDS:
            problems.append(f"{surface}: unknown install_kind {kind!r}")
            continue
        problems += find_receipt(repo, sha, surface, kind, [*globs, *builtin])
    for problem in problems:
        print(problem)
    return 1 if problems else 0


def surfaces_cmd(args: argparse.Namespace) -> int:
    repo = Path(args.repo)
    files = tracked(repo, git(repo, "rev-parse", "HEAD").stdout.strip())
    found = [p for p in files if matches(p, builtin_globs(files))]
    for path in found:
        print(path)
    return 1 if found else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="verification-receipt", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    rec = sub.add_parser("record", help="Run a command and record it in a receipt")
    rec.add_argument("--stage", choices=STAGES)
    rec.add_argument("--surface")
    rec.add_argument("--install-kind", choices=KINDS)
    rec.add_argument("--step")
    rec.add_argument("--runtime-source")
    rec.add_argument("--runtime-copy")
    rec.add_argument("--artifact", action="append", default=[])
    rec.add_argument("--capture-stdout", action="store_true")
    rec.add_argument("--append", metavar="RECEIPT")
    ver = sub.add_parser("verify", help="Check that a change has the sandbox-install receipts it needs")
    ver.add_argument("--repo", required=True)
    ver.add_argument("--sha", required=True)
    ver.add_argument("--base", required=True)
    srf = sub.add_parser("surfaces", help="Exit 1 when the repo has a built-in live-surface path")
    srf.add_argument("--repo", required=True)
    return parser


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    cut = argv.index("--") if "--" in argv else len(argv)
    args = build_parser().parse_args(argv[:cut])
    args.command = argv[cut + 1 :]
    try:
        return {"record": record, "verify": verify, "surfaces": surfaces_cmd}[args.cmd](args)
    except (UsageError, OSError, ValueError) as exc:
        print(f"verification-receipt: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
