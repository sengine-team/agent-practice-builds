"""Run a command and write it into a receipt."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from .store import UsageError, git, head_state, now, repo_name, sha256, store_root

if TYPE_CHECKING:
    import argparse
    from typing import Any

    from .store import Receipt

SCHEMA = "verification-receipt/v1"
PRODUCER = "verification-receipt 1"
SHOT_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")


def run_step(args: argparse.Namespace, receipt: Receipt, receipt_dir: Path, top: Path) -> int:
    index = len(receipt["commands"])
    step_dir = f"{index}-{args.step}"
    started = now()
    out_rel: str | None = None
    try:
        if args.capture_stdout:
            out_rel = f"{step_dir}/stdout.txt"
            (receipt_dir / step_dir).mkdir(parents=True, exist_ok=True)
            with (receipt_dir / out_rel).open("wb") as out:
                status = subprocess.run(args.command, stdout=out, check=False).returncode
            sys.stdout.buffer.write((receipt_dir / out_rel).read_bytes())
        else:
            status = subprocess.run(args.command, check=False).returncode
    except OSError as exc:
        print(f"verification-receipt: {exc}", file=sys.stderr)
        status = 127
    cwd = os.path.relpath(Path.cwd().resolve(), top)
    receipt["commands"].append(
        {"step": args.step, "argv": args.command, "cwd": cwd, "exit": status, "stdout": out_rel, "started": started, "ended": now()}
    )
    if out_rel:
        receipt["artifacts"].append({"kind": "stdout", "path": out_rel, "sha256": sha256(receipt_dir / out_rel)})
    for raw in args.artifact:
        src = Path(raw)
        rel = f"{step_dir}/{src.name}"
        kind = "screenshot" if src.suffix.lower() in SHOT_SUFFIXES else "file"
        if not src.is_file():
            print(f"verification-receipt: artifact missing: {raw}", file=sys.stderr)
            receipt["artifacts"].append({"kind": kind, "path": rel, "sha256": None})
            status = status or 1
            continue
        (receipt_dir / step_dir).mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, receipt_dir / rel)
        receipt["artifacts"].append({"kind": kind, "path": rel, "sha256": sha256(receipt_dir / rel)})
    return status


def runtime_source(src: str, copy: str) -> dict[str, Any]:
    path = Path(src).resolve()
    sha, clean = head_state(path)
    return {"path": str(path), "sha": sha, "dirty": not clean, "copy": str(Path(copy).resolve())}


def open_receipt(path: Path, repo: str, sha: str) -> Receipt:
    """Read a receipt that --append adds to; it must be for this repo at this commit."""
    receipt: Receipt = json.loads(path.read_text())
    if receipt.get("schema") != SCHEMA or receipt.get("repo") != repo or receipt.get("sha") != sha:
        raise UsageError(f"{path} is not a {SCHEMA} receipt for {repo} at {sha}")
    return receipt


def check_new_receipt_args(args: argparse.Namespace) -> None:
    for name in ("stage", "surface", "install_kind"):
        if not getattr(args, name):
            raise UsageError(f"record needs --{name.replace('_', '-')} unless --append is given")
    if bool(args.runtime_source) != bool(args.runtime_copy):
        raise UsageError("--runtime-source and --runtime-copy go together")
    if (args.install_kind == "omarchy-plugin") != bool(args.runtime_source):
        raise UsageError("--runtime-source is required for omarchy-plugin and only for it")


def new_receipt(args: argparse.Namespace, repo: str, sha: str) -> tuple[Path, Receipt]:
    """Start a receipt, dropping an earlier one for the same stage and surface."""
    check_new_receipt_args(args)
    path = store_root() / repo / sha / f"{args.stage}--{args.surface}.json"
    shutil.rmtree(path.parent / path.stem, ignore_errors=True)
    path.unlink(missing_ok=True)
    receipt: Receipt = {"schema": SCHEMA, "repo": repo, "sha": sha, "tree_clean": True, "stage": args.stage,
                        "surface": args.surface, "install_kind": args.install_kind}
    if args.runtime_source:
        receipt["runtime_source"] = runtime_source(args.runtime_source, args.runtime_copy)
    receipt.update(commands=[], artifacts=[], created=now(), producer=PRODUCER)
    return path, receipt


def write_receipt(path: Path, receipt: Receipt) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(receipt, indent=2) + "\n")
    tmp.replace(path)


def record(args: argparse.Namespace) -> int:
    if not args.command:
        raise UsageError("record needs a command after --")
    if not args.step:
        raise UsageError("record needs --step")
    repo = Path.cwd()
    top = Path(git(repo, "rev-parse", "--show-toplevel").stdout.strip())
    sha, clean = head_state(repo)
    if not clean:
        raise UsageError("working tree is not clean; commit first")
    if args.append:
        path = Path(args.append)
        receipt = open_receipt(path, repo_name(repo), sha)
    else:
        path, receipt = new_receipt(args, repo_name(repo), sha)
    status = run_step(args, receipt, path.parent / path.stem, top)
    if head_state(repo) != (sha, True):
        print("verification-receipt: HEAD moved or the tree changed during the command; receipt not written", file=sys.stderr)
        return status or 1
    write_receipt(path, receipt)
    print(f"verification-receipt: wrote {path}", file=sys.stderr)
    return status
