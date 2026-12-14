#!/usr/bin/env python3
"""Write verification-receipt/v1 receipts and decide whether a change has the receipts it needs."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

SCHEMA = "verification-receipt/v1"
PRODUCER = "verification-receipt 1"
STAGES = ("sandbox-install", "live-install", "live-capture")
KINDS = ("omarchy-plugin", "systemd-user", "host-config", "cli")
GUI_KINDS = ("omarchy-plugin", "host-config")
BUILTIN_GLOBS = ("systemd/user/*.service", "systemd/user/*.timer", "install.sh")
SHOT_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
SYSTEMD_RUN = ["systemd-run", "--machine=tester@.host", "--user", "--pipe", "--wait", "--"]
REQUIRED_STEPS = {
    "omarchy-plugin": ("install", "link-check", "launch", "validate"),
    "systemd-user": ("install", "link-check", "unit-start"),
    "host-config": ("install", "link-check"),
    "cli": ("install", "link-check", "smoke"),
}

Receipt = dict[str, Any]


class UsageError(Exception):
    pass


def git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=False)
    if check and proc.returncode != 0:
        raise UsageError(f"git {' '.join(args)}: {proc.stderr.strip()}")
    return proc


def repo_name(repo: Path) -> str:
    common = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    return Path(common).parent.name


def store_root() -> Path:
    state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(state) / "agent-practice" / "receipts"


def now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def glob_regex(pattern: str) -> re.Pattern[str]:
    out = ""
    for part in re.split(r"(\*\*/?|\*|\?)", pattern):
        out += {"**/": "(?:.*/)?", "**": ".*", "*": "[^/]*", "?": "[^/]"}.get(part, re.escape(part))
    return re.compile(out + r"\Z")


def matches(path: str, globs: list[str]) -> bool:
    return any(glob_regex(g).match(path) for g in globs)


def head_state(repo: Path) -> tuple[str, bool]:
    sha = git(repo, "rev-parse", "HEAD").stdout.strip()
    return sha, not git(repo, "status", "--porcelain").stdout.strip()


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
        receipt: Receipt = json.loads(path.read_text())
        if receipt.get("schema") != SCHEMA or receipt.get("repo") != repo_name(repo) or receipt.get("sha") != sha:
            raise UsageError(f"{path} is not a {SCHEMA} receipt for {repo_name(repo)} at {sha}")
    else:
        for name in ("stage", "surface", "install_kind"):
            if not getattr(args, name):
                raise UsageError(f"record needs --{name.replace('_', '-')} unless --append is given")
        if bool(args.runtime_source) != bool(args.runtime_copy):
            raise UsageError("--runtime-source and --runtime-copy go together")
        if (args.install_kind == "omarchy-plugin") != bool(args.runtime_source):
            raise UsageError("--runtime-source is required for omarchy-plugin and only for it")
        path = store_root() / repo_name(repo) / sha / f"{args.stage}--{args.surface}.json"
        shutil.rmtree(path.parent / path.stem, ignore_errors=True)
        path.unlink(missing_ok=True)
        receipt = {"schema": SCHEMA, "repo": repo_name(repo), "sha": sha, "tree_clean": True, "stage": args.stage,
                   "surface": args.surface, "install_kind": args.install_kind}
        if args.runtime_source:
            receipt["runtime_source"] = runtime_source(args.runtime_source, args.runtime_copy)
        receipt.update(commands=[], artifacts=[], created=now(), producer=PRODUCER)
    receipt_dir = path.parent / path.stem
    status = run_step(args, receipt, receipt_dir, top)
    if head_state(repo) != (sha, True):
        print("verification-receipt: HEAD moved or the tree changed during the command; receipt not written", file=sys.stderr)
        return status or 1
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(receipt, indent=2) + "\n")
    tmp.replace(path)
    print(f"verification-receipt: wrote {path}", file=sys.stderr)
    return status


def parse_frontmatter(text: str) -> dict[str, str | list[str]]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    data: dict[str, str | list[str]] = {}
    key = ""
    for line in lines[1:]:
        if line.strip() == "---":
            break
        item, current = re.match(r"\s+-\s+(.*)", line), data.get(key)
        if item and isinstance(current, list):
            current.append(item.group(1).strip().strip("'\""))
            continue
        pair = re.match(r"([A-Za-z_][\w-]*):\s*(.*)", line)
        if not pair:
            continue
        key, value = pair.group(1), pair.group(2).strip()
        if value.startswith("[") and value.endswith("]"):
            data[key] = [v.strip().strip("'\"") for v in value[1:-1].split(",") if v.strip()]
        else:
            data[key] = value.strip("'\"") if value else []
    return data


def tracked(repo: Path, sha: str) -> list[str]:
    return git(repo, "ls-tree", "-r", "-z", "--name-only", sha).stdout.split("\0")[:-1]


def builtin_globs(files: list[str]) -> list[str]:
    return [*BUILTIN_GLOBS, *(["plugin/**"] if "plugin/manifest.json" in files else [])]


def feature_surfaces(repo: Path, sha: str, files: list[str]) -> dict[str, tuple[str, list[str]]]:
    found: dict[str, tuple[str, list[str]]] = {}
    for name in files:
        if re.fullmatch(r"docs/features/[^/]+\.md", name):
            meta = parse_frontmatter(git(repo, "show", f"{sha}:{name}").stdout)
            kind, globs = meta.get("install_kind"), meta.get("source_paths")
            if isinstance(kind, str) and kind and isinstance(globs, list) and globs:
                found[Path(name).stem] = (kind, globs)
    return found


def split_wrapper(argv: list[str]) -> tuple[str | None, str | None, list[str]]:
    if argv[:2] == ["gui-sandbox", "env-home"] and len(argv) > 4 and argv[4] == "--":
        return "env-home", argv[3], argv[5:]
    if argv[:2] == ["gui-sandbox", "launch"] and len(argv) > 5 and argv[3] == "--home" and argv[5] == "--":
        return "launch", argv[4], argv[6:]
    if argv[:2] == ["gui-sandbox", "exec"] and len(argv) > 3 and argv[3] == "--":
        return "exec", None, argv[4:]
    if argv[: len(SYSTEMD_RUN)] == SYSTEMD_RUN:
        return "systemd-run", "/home/tester", argv[len(SYSTEMD_RUN) :]
    return None, None, argv


def is_installer(argv: list[str]) -> bool:
    if argv[:1] in (["sh"], ["bash"]):
        argv = argv[1:]
    return argv[:2] == ["just", "install"] or (bool(argv) and Path(argv[0]).name == "install.sh")


Step = tuple[str | None, str | None, list[str]]


def wrapper_problems(receipt: Receipt, kind: str) -> tuple[list[str], dict[str, list[Step]]]:
    problems: list[str] = []
    steps: dict[str, list[Step]] = {}
    for cmd in receipt.get("commands", []):
        step = split_wrapper([str(a) for a in cmd.get("argv", [])])
        steps.setdefault(str(cmd.get("step")), []).append(step)
        if cmd.get("exit") != 0:
            problems.append(f"failed: step {cmd.get('step')} exited {cmd.get('exit')}")
        if (kind in GUI_KINDS) == (step[0] == "systemd-run"):
            where = "uses the container wrapper in a gui-sandbox" if kind in GUI_KINDS else "does not run in the tester container for a"
            problems.append(f"rejected: step {cmd.get('step')} {where} {kind} receipt")
    problems += [f"missing step: {s}" for s in REQUIRED_STEPS[kind] if s not in steps]
    return problems, steps


def install_problems(steps: list[Step], kind: str) -> tuple[list[str], str]:
    problems: list[str] = []
    scratch = "/home/tester"
    for wrapper, wdir, inner in steps:
        if kind in GUI_KINDS and wrapper != "env-home":
            problems.append("rejected: install does not run under gui-sandbox env-home")
        if not is_installer(inner):
            problems.append("rejected: install does not run the repo's installer")
        scratch = wdir or scratch
    return problems, scratch


def link_check_ok(inner: list[str], scratch: str, needs_repo: bool) -> bool:
    tail = inner[3:]
    has_repo = len(tail) == 2 and tail[0] == "--repo"
    return inner[:3] == ["check-live-links", "home", scratch] and (has_repo or not (tail or needs_repo))


def launch_ok(step: Step, scratch: str, copy: object) -> bool:
    wrapper, wdir, inner = step
    launched = inner[inner.index("-p") + 1] if "-p" in inner[:-1] else None
    return wrapper == "launch" and wdir == scratch and bool(inner) and Path(inner[0]).name == "quickshell" and launched == copy


def check_steps(receipt: Receipt, kind: str) -> list[str]:
    problems, steps = wrapper_problems(receipt, kind)
    more, scratch = install_problems(steps.get("install", []), kind)
    problems += more
    plugin = kind == "omarchy-plugin"
    if not all(link_check_ok(inner, scratch, plugin) for _, _, inner in steps.get("link-check", [])):
        problems.append(f"rejected: link-check is not check-live-links home {scratch}" + (" --repo <repo>" if plugin else ""))
    source: dict[str, Any] = receipt.get("runtime_source") or {}
    if plugin and not source.get("copy"):
        problems.append("rejected: runtime_source.copy is missing")
    if not all(launch_ok(step, scratch, source.get("copy")) for step in steps.get("launch", [])):
        problems.append("rejected: launch is not quickshell -p <runtime copy> under gui-sandbox launch --home <scratch>")
    if any(inner[:3] != ["omarchy", "plugin", "validate"] for _, _, inner in steps.get("validate", [])):
        problems.append("rejected: validate does not run omarchy plugin validate")
    return problems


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
