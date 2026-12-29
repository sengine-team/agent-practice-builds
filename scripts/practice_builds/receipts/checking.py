"""Check stored receipts and find one that covers a surface."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from .recording import SCHEMA
from .steps import GUI_KINDS, check_steps
from .store import git, repo_name, sha256, store_root

if TYPE_CHECKING:
    from pathlib import Path

    from .store import Receipt


def check_artifacts(receipt: Receipt, receipt_path: Path, kind: str) -> list[str]:
    problems: list[str] = []
    base = (receipt_path.parent / receipt_path.stem).resolve()
    by_path: dict[str, Path] = {}
    for art in receipt.get("artifacts", []):
        path = (base / str(art.get("path"))).resolve()
        by_path[str(art.get("path"))] = path
        if base not in path.parents or not path.is_file():
            problems.append(f"rejected: artifact {art.get('path')} is missing")
        elif path.stat().st_size == 0:
            problems.append(f"rejected: artifact {art.get('path')} is empty")
        elif sha256(path) != art.get("sha256"):
            problems.append(f"rejected: artifact {art.get('path')} does not match its sha256")
    if kind in GUI_KINDS and not any(a.get("kind") == "screenshot" for a in receipt.get("artifacts", [])):
        problems.append("missing: screenshot artifact")
    for cmd in receipt.get("commands", []):
        out = by_path.get(str(cmd.get("stdout")))
        if cmd.get("step") == "unit-start" and not (out and out.is_file() and "Result=success" in out.read_text(errors="replace").split()):
            problems.append("rejected: unit-start lacks a stdout artifact with Result=success")
    return problems


def check_receipt(path: Path, repo: str, sha: str, surface: str, kind: str) -> list[str]:
    try:
        receipt: Receipt = json.loads(path.read_text())
    except (OSError, ValueError) as exc:
        return [f"rejected: {path}: {exc}"]
    if receipt.get("schema") != SCHEMA:
        return [f"rejected: unknown schema {receipt.get('schema')!r}"]
    expected = {"repo": repo, "sha": sha, "tree_clean": True, "stage": "sandbox-install", "surface": surface, "install_kind": kind}
    problems = [f"rejected: {k} is {receipt.get(k)!r}, expected {v!r}" for k, v in expected.items() if receipt.get(k) != v]
    return problems or check_steps(receipt, kind) + check_artifacts(receipt, path, kind)


def find_receipt(repo: Path, sha: str, surface: str, kind: str, surface_globs: list[str]) -> list[str]:
    name, receipt_name = repo_name(repo), f"sandbox-install--{surface}.json"
    store = store_root() / name
    exact_path = store / sha / receipt_name
    exact = check_receipt(exact_path, name, sha, surface, kind) if exact_path.is_file() else None
    if exact == []:
        print(f"ok: {surface} {exact_path}")
        return []
    pathspecs = [f":(glob){g}" for g in surface_globs]
    for cand in sorted(store.glob(f"*/{receipt_name}")):
        old = cand.parent.name
        if old == sha or git(repo, "merge-base", "--is-ancestor", old, sha, check=False).returncode != 0:
            continue
        if git(repo, "diff", "--quiet", old, sha, "--", *pathspecs, check=False).returncode == 0 and not check_receipt(cand, name, old, surface, kind):
            print(f"ok: {surface} {cand} (carried to {sha[:12]})")
            return []
    if exact is None:
        return [f"missing: sandbox-install receipt for {surface} at {sha[:12]}"]
    return [f"{surface}: {p}" for p in exact]
