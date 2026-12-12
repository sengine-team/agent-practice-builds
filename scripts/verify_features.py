#!/usr/bin/env python3
"""Parse docs/features/*.md and run deterministic fenced shell proof blocks."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

SHELL_LANGS = frozenset({"sh", "bash", "shell"})
AUTO_TAGS = frozenset({"verify", "proof"})
MANUAL_TAGS = frozenset({"manual", "judgment"})
FEAT_ID_RE = re.compile(r"\bfeat\.[A-Za-z0-9._-]+\b")
FENCE_OPEN_RE = re.compile(r"^([`~]{3,})([^\n]*)$")
COMMENT_DIRECTIVE_RE = re.compile(r"^<!--\s*(verify|proof|manual|judgment)\s*:\s*(.*?)\s*-->$", re.IGNORECASE)
HEADING_H2_RE = re.compile(r"^##\s+(.*?)\s*$")
TAG_RE = re.compile(r"^(verify|proof|manual|judgment)(?:[=\s:]+(.*))?$", re.IGNORECASE)


@dataclass(frozen=True)
class ProofBlock:
    path: str
    line: int
    mode: str
    lang: str
    feature_ids: tuple[str, ...]
    body: str
    reason: str


@dataclass(frozen=True)
class FeatureDoc:
    path: str
    declared_ids: tuple[str, ...]
    blocks: tuple[ProofBlock, ...]
    errors: tuple[str, ...]


@dataclass(frozen=True)
class BlockResult:
    block: ProofBlock
    status: str
    returncode: int | None
    duration_s: float
    stdout: str
    stderr: str
    scratch_dir: str | None


@dataclass(frozen=True)
class RunReport:
    repo_root: Path
    auto_results: tuple[BlockResult, ...]
    manual_blocks: tuple[ProofBlock, ...]
    uncovered: tuple[tuple[str, str], ...]
    errors: tuple[str, ...]
    statuses: dict[str, str]


@dataclass(frozen=True)
class PendingTag:
    line: int
    mode: str
    feature_ids: tuple[str, ...]
    reason: str


def parse_frontmatter_kind(text: str) -> str | None:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        key, sep, value = line.partition(":")
        if sep and key.strip() == "kind":
            return value.strip().strip("\"'")
    return None


def extract_subfeature_ids(lines: list[str]) -> tuple[str, ...]:
    in_section = False
    found: list[str] = []
    seen: set[str] = set()
    for line in lines:
        match = HEADING_H2_RE.match(line)
        if match:
            in_section = match.group(1).strip().lower() == "sub-features"
            continue
        if in_section:
            for feat_id in FEAT_ID_RE.findall(line):
                if feat_id not in seen:
                    seen.add(feat_id)
                    found.append(feat_id)
    return tuple(found)


def parse_tag_spec(mode_raw: str, remainder: str) -> tuple[str, tuple[str, ...], str]:
    mode = "auto" if mode_raw.lower() in AUTO_TAGS else mode_raw.lower()
    ids = tuple(dict.fromkeys(FEAT_ID_RE.findall(remainder)))
    reason = re.sub(r"^[\s,:;-]+", "", FEAT_ID_RE.sub("", remainder)).strip()
    return mode, ids, reason


def parse_fence_info(info: str) -> tuple[str, str | None, tuple[str, ...], str]:
    parts = info.strip().split(None, 1)
    if len(parts) < 2:
        return (parts[0] if parts else ""), None, (), ""
    tag_match = TAG_RE.match(parts[1].strip())
    if not tag_match:
        return parts[0], None, (), ""
    mode, ids, reason = parse_tag_spec(tag_match.group(1), tag_match.group(2) or "")
    return parts[0], mode, ids, reason


def validate_block(block: ProofBlock, declared: frozenset[str]) -> list[str]:
    errors: list[str] = []
    if block.mode == "auto" and block.lang.lower() not in SHELL_LANGS:
        errors.append(f"{block.path}:{block.line}: automated proof block must use sh or bash, got {block.lang!r}")
    if not block.feature_ids:
        errors.append(f"{block.path}:{block.line}: {block.mode} block is missing a feat.<id> tag")
    if declared:
        errors.extend(
            f"{block.path}:{block.line}: unknown feature id {fid!r} not listed in Sub-features"
            for fid in block.feature_ids
            if fid not in declared
        )
    return errors


def _flush_pending(
    rel_path: str,
    pending: PendingTag | None,
    declared: frozenset[str],
    blocks: list[ProofBlock],
    errors: list[str],
) -> None:
    if pending is None:
        return
    if pending.mode == "auto":
        errors.append(f"{rel_path}:{pending.line}: verify comment must be followed by a fenced shell block")
        return
    block = ProofBlock(rel_path, pending.line, pending.mode, "comment", pending.feature_ids, "", pending.reason)
    errors.extend(validate_block(block, declared))
    blocks.append(block)


def _read_fenced_body(lines: list[str], start_idx: int, fence_str: str) -> tuple[list[str], int]:
    body_lines: list[str] = []
    idx = start_idx + 1
    close_re = re.compile(rf"^{re.escape(fence_str[0])}{{{len(fence_str)},}}\s*$")
    while idx < len(lines) and not close_re.match(lines[idx]):
        body_lines.append(lines[idx])
        idx += 1
    return body_lines, idx + 1


def _relative_posix(path: Path, repo_root: Path) -> str:
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def _consume_fence(
    rel_path: str,
    lines: list[str],
    idx: int,
    fence_match: re.Match[str],
    state: tuple[PendingTag | None, frozenset[str], list[ProofBlock], list[str]],
) -> int:
    pending, declared_set, blocks, errors = state
    start_line = idx + 1
    body_lines, next_idx = _read_fenced_body(lines, idx, fence_match.group(1))
    lang, mode, ids, reason = parse_fence_info(fence_match.group(2))
    if mode is None and pending is not None:
        mode, ids, reason = pending.mode, pending.feature_ids, pending.reason
    else:
        _flush_pending(rel_path, pending, declared_set, blocks, errors)
    if mode is not None:
        effective_reason = reason or (body_lines[0].strip() if mode != "auto" and body_lines else "")
        block = ProofBlock(rel_path, start_line, mode, lang, ids, "\n".join(body_lines), effective_reason)
        errors.extend(validate_block(block, declared_set))
        blocks.append(block)
    return next_idx


def parse_feature_doc(path: Path, repo_root: Path) -> FeatureDoc:
    lines = path.read_text(encoding="utf-8").splitlines()
    rel_path = _relative_posix(path, repo_root)
    declared_ids = extract_subfeature_ids(lines)
    declared_set = frozenset(declared_ids)
    blocks: list[ProofBlock] = []
    errors: list[str] = []
    pending: PendingTag | None = None
    idx = 0
    while idx < len(lines):
        fence_match = FENCE_OPEN_RE.match(lines[idx])
        if fence_match:
            idx = _consume_fence(rel_path, lines, idx, fence_match, (pending, declared_set, blocks, errors))
            pending = None
            continue
        comment_match = COMMENT_DIRECTIVE_RE.match(lines[idx].strip())
        if comment_match:
            _flush_pending(rel_path, pending, declared_set, blocks, errors)
            mode, ids, reason = parse_tag_spec(comment_match.group(1), comment_match.group(2))
            pending = PendingTag(idx + 1, mode, ids, reason)
        elif lines[idx].strip():
            _flush_pending(rel_path, pending, declared_set, blocks, errors)
            pending = None
        idx += 1
    _flush_pending(rel_path, pending, declared_set, blocks, errors)
    return FeatureDoc(rel_path, declared_ids, tuple(blocks), tuple(errors))


def _feature_files_in_dir(directory: Path) -> list[Path]:
    return [
        child
        for child in sorted(directory.rglob("*.md"))
        if parse_frontmatter_kind(child.read_text(encoding="utf-8")) == "feature"
    ]


def _load_sidecar_verify(repo_root_arg: str, sidecar_arg: Path | None) -> tuple[Path, Path, Path | None]:
    hooks_dir = str(Path(__file__).resolve().parents[1] / "plugin" / "hooks")
    if hooks_dir not in sys.path:
        sys.path.insert(0, hooks_dir)
    from builds_sidecar import resolve_verify_roots

    return resolve_verify_roots(repo_root_arg, sidecar_arg)


def _check_sidecar_path(candidate: Path, allowed: tuple[Path, Path]) -> Path:
    hooks_dir = str(Path(__file__).resolve().parents[1] / "plugin" / "hooks")
    if hooks_dir not in sys.path:
        sys.path.insert(0, hooks_dir)
    from builds_sidecar import ensure_within_roots

    return ensure_within_roots(candidate, allowed, "feature path")


def discover_feature_files(targets: list[str], repo_root: Path, features_dir: str, allowed_roots: tuple[Path, Path] | None = None) -> list[Path]:
    if not targets:
        base = (repo_root / features_dir).resolve()
        if allowed_roots is not None:
            _check_sidecar_path(base, allowed_roots)
        files = _feature_files_in_dir(base) if base.is_dir() else []
        return [_check_sidecar_path(item, allowed_roots) for item in files] if allowed_roots is not None else files
    found: list[Path] = []
    for raw in targets:
        candidate = Path(raw) if Path(raw).is_absolute() else (repo_root / raw).resolve()
        if allowed_roots is not None:
            _check_sidecar_path(candidate, allowed_roots)
        if candidate.is_dir():
            files = _feature_files_in_dir(candidate)
            found.extend(_check_sidecar_path(item, allowed_roots) for item in files) if allowed_roots is not None else found.extend(files)
        elif candidate.is_file():
            found.append(candidate)
        else:
            raise FileNotFoundError(f"path not found: {raw}")
    return found


def resolve_scratch_base(scratch_root: Path | None) -> Path | None:
    if scratch_root is not None:
        scratch_root.mkdir(parents=True, exist_ok=True)
        return scratch_root
    env_root = os.environ.get("BUILD_SCRATCH_ROOT")
    return Path(env_root) if env_root and Path(env_root).is_dir() else None


def _decode_stream(data: bytes | str | None) -> str:
    return data.decode("utf-8", errors="replace") if isinstance(data, bytes) else data or ""


def _physical(path: Path) -> str:
    return subprocess.run(["sh", "-c", 'CDPATH=; cd -- "$1" && pwd -P', "sh", str(path)], capture_output=True, text=True, check=True).stdout.strip()


def execute_proof_block(block: ProofBlock, repo_root: Path, timeout: float, scratch_base: Path | None, keep_scratch: bool, sidecar_root: Path | None = None) -> BlockResult:
    scratch = Path(tempfile.mkdtemp(prefix="verify-feature-", dir=scratch_base))
    started, kept = time.monotonic(), str(scratch) if keep_scratch else None
    try:
        tmp_dir, evidence_dir = scratch / "tmp", scratch / "evidence"
        tmp_dir.mkdir()
        evidence_dir.mkdir()
        script_path = scratch / ".proof.sh"
        script_path.write_text(block.body.removesuffix("\n") + "\n", encoding="utf-8", newline="\n")
        # Windows searches System32 (WSL) before PATH when given a bare bash name.
        cmd = [shutil.which("bash") or "bash", "-euo", "pipefail", str(script_path)] if block.lang.lower() == "bash" else ["sh", "-eu", str(script_path)]
        phys_repo = _physical(repo_root)
        env = os.environ | {"REPO_ROOT": phys_repo, "SCRATCH_DIR": _physical(scratch), "EVIDENCE_DIR": _physical(evidence_dir), "TMPDIR": _physical(tmp_dir), "FEATURE_FILE": block.path, "FEATURE_IDS": ",".join(block.feature_ids)}
        if sidecar_root is not None:
            env |= {"APP_ROOT": phys_repo, "SIDECAR_ROOT": _physical(sidecar_root)}
        try:
            proc = subprocess.run(cmd, cwd=scratch, env=env, capture_output=True, text=True, timeout=timeout)
            return BlockResult(block, "pass" if proc.returncode == 0 else "fail", proc.returncode, time.monotonic() - started, proc.stdout, proc.stderr, kept)
        except subprocess.TimeoutExpired as exc:
            return BlockResult(block, "fail", 124, time.monotonic() - started, _decode_stream(exc.stdout), f"timed out after {timeout}s\n{_decode_stream(exc.stderr)}".strip(), kept)
    finally:
        if not keep_scratch:
            shutil.rmtree(scratch, ignore_errors=True)


def _record_auto_statuses(statuses: dict[str, str], auto_results: list[BlockResult], selected: set[str] | None) -> None:
    for res in auto_results:
        for fid in res.block.feature_ids:
            if not selected or fid in selected:
                prev = statuses.get(fid)
                statuses[fid] = "fail" if (res.status == "fail" or prev == "fail") else res.status


def _record_manual_statuses(statuses: dict[str, str], manual_blocks: list[ProofBlock], selected: set[str] | None) -> None:
    for block in manual_blocks:
        for fid in block.feature_ids:
            if not selected or fid in selected:
                statuses.setdefault(fid, block.mode)


def aggregate_feature_statuses(
    docs: list[FeatureDoc],
    auto_results: list[BlockResult],
    manual_blocks: list[ProofBlock],
    selected: set[str] | None,
) -> tuple[dict[str, str], list[tuple[str, str]]]:
    statuses: dict[str, str] = {}
    _record_auto_statuses(statuses, auto_results, selected)
    _record_manual_statuses(statuses, manual_blocks, selected)
    uncovered: list[tuple[str, str]] = []
    for doc in docs:
        for fid in doc.declared_ids:
            if (not selected or fid in selected) and fid not in statuses:
                statuses[fid] = "uncovered"
                uncovered.append((fid, doc.path))
    return statuses, uncovered


def _count_statuses(statuses: dict[str, str]) -> dict[str, int]:
    return {k: sum(1 for v in statuses.values() if v == k) for k in ("pass", "fail", "listed", "manual", "judgment", "uncovered")}


def build_json_report(report: RunReport) -> dict[str, object]:
    counts = _count_statuses(report.statuses)
    return {
        "repo_root": str(report.repo_root),
        "features": report.statuses,
        "automated": [{"path": r.block.path, "line": r.block.line, "lang": r.block.lang, "feature_ids": list(r.block.feature_ids), "status": r.status, "returncode": r.returncode, "duration_s": round(r.duration_s, 3), "stdout": r.stdout, "stderr": r.stderr, "scratch_dir": r.scratch_dir} for r in report.auto_results],
        "manual_judgment": [{"path": b.path, "line": b.line, "mode": b.mode, "feature_ids": list(b.feature_ids), "reason": b.reason} for b in report.manual_blocks],
        "uncovered": [{"feature_id": fid, "path": p} for fid, p in report.uncovered],
        "errors": list(report.errors),
        "summary": {"passed": counts["pass"], "failed": counts["fail"], "listed": counts["listed"], "manual_judgment": counts["manual"] + counts["judgment"], "uncovered": len(report.uncovered), "errors": len(report.errors)},
    }


def _format_auto_lines(auto_results: tuple[BlockResult, ...]) -> list[str]:
    if not auto_results:
        return ["Automated feature proofs: none"]
    lines = ["Automated feature proofs:"]
    for res in auto_results:
        ids = ", ".join(res.block.feature_ids)
        timing = f" ({res.duration_s:.2f}s)" if res.status in {"pass", "fail"} else ""
        lines.append(f"  [{res.status.upper()}] {ids}  ({res.block.path}:{res.block.line}){timing}")
        if res.status == "fail":
            detail = (res.stderr or res.stdout).strip().splitlines()[:8]
            lines.extend(f"      {entry}" for entry in detail)
    return lines


def format_text_report(report: RunReport) -> str:
    out = _format_auto_lines(report.auto_results)
    if report.manual_blocks:
        out.append("Manual / judgment (not executed):")
        out.extend(
            f"  [{b.mode.upper()}] {', '.join(b.feature_ids)}  ({b.path}:{b.line})" + (f" -- {b.reason}" if b.reason else "")
            for b in report.manual_blocks
        )
    if report.uncovered:
        out.append("Uncovered sub-features:")
        out.extend(f"  [UNCOVERED] {fid}  ({path})" for fid, path in report.uncovered)
    if report.errors:
        out.append("Parse errors:")
        out.extend(f"  [ERROR] {err}" for err in report.errors)
    counts = _count_statuses(report.statuses)
    manual_total = counts["manual"] + counts["judgment"]
    out.append(
        f"Summary: {counts['pass']} passed, {counts['fail']} failed, {counts['listed']} listed, "
        f"{manual_total} manual/judgment, {counts['uncovered']} uncovered, {len(report.errors)} errors"
    )
    return "\n".join(out)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run deterministic fenced shell proof blocks from docs/features/*.md.")
    parser.add_argument("paths", nargs="*", help="Feature markdown files or directories (default: docs/features)")
    parser.add_argument("--repo-root", default=".", help="Repository root exported as REPO_ROOT (default: .)")
    parser.add_argument("--sidecar", type=Path, default=None, help="Sidecar build directory")
    parser.add_argument("--features-dir", default="docs/features", help="Default features directory relative to repo root")
    parser.add_argument("--feature", action="append", default=[], help="Filter to specific feat.<id> (repeatable)")
    parser.add_argument("--list", action="store_true", help="List automated and manual/judgment blocks without executing")
    parser.add_argument("--json", action="store_true", help="Emit structured JSON output")
    parser.add_argument("--timeout", type=float, default=60.0, help="Per-block timeout in seconds (default: 60)")
    parser.add_argument("--scratch-root", type=Path, default=None, help="Base directory for isolated scratch dirs")
    parser.add_argument("--keep-scratch", action="store_true", help="Preserve isolated scratch dirs after execution")
    parser.add_argument("--strict-coverage", action="store_true", help="Exit 1 if any declared feat.<id> is uncovered")
    return parser


def _select_blocks(docs: list[FeatureDoc], selected: set[str] | None) -> tuple[list[ProofBlock], list[ProofBlock]]:
    auto: list[ProofBlock] = []
    manual: list[ProofBlock] = []
    for doc in docs:
        for block in doc.blocks:
            if selected and not selected.intersection(block.feature_ids):
                continue
            (auto if block.mode == "auto" else manual).append(block)
    return auto, manual


def _validate_selected(docs: list[FeatureDoc], selected: set[str] | None) -> str | None:
    if not selected:
        return None
    known = {fid for d in docs for fid in d.declared_ids} | {fid for d in docs for b in d.blocks for fid in b.feature_ids}
    missing = sorted(selected - known)
    return ", ".join(missing) if missing else None


def _run_or_list(auto_blocks: list[ProofBlock], args: argparse.Namespace, repo_root: Path, sidecar_root: Path | None = None) -> list[BlockResult]:
    if args.list:
        return [BlockResult(b, "listed", None, 0.0, "", "", None) for b in auto_blocks]
    scratch_base = resolve_scratch_base(args.scratch_root)
    return [execute_proof_block(b, repo_root, args.timeout, scratch_base, args.keep_scratch, sidecar_root) for b in auto_blocks]


def _discover_with_sidecar(args: argparse.Namespace) -> tuple[Path, Path, Path | None, list[Path]]:
    repo_root, features_root, sidecar_root = _load_sidecar_verify(args.repo_root, args.sidecar)
    allowed = (sidecar_root, repo_root) if sidecar_root is not None else None
    files = discover_feature_files(args.paths, features_root, args.features_dir, allowed)
    return repo_root, features_root, sidecar_root, files


def _is_expected_cli_error(exc: Exception) -> bool:
    return isinstance(exc, FileNotFoundError) or type(exc).__name__ == "SidecarError"


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        repo_root, features_root, sidecar_root, files = _discover_with_sidecar(args)
    except Exception as exc:
        if _is_expected_cli_error(exc):
            print(f"error: {exc}", file=sys.stderr)
            return 2
        raise
    docs = [parse_feature_doc(path, features_root) for path in files]
    selected = set(args.feature) if args.feature else None
    if missing := _validate_selected(docs, selected):
        print(f"error: unknown --feature id(s): {missing}", file=sys.stderr)
        return 2
    auto_blocks, manual_blocks = _select_blocks(docs, selected)
    auto_results = _run_or_list(auto_blocks, args, repo_root, sidecar_root)
    statuses, uncovered = aggregate_feature_statuses(docs, auto_results, manual_blocks, selected)
    errors = tuple(err for doc in docs for err in doc.errors)
    report = RunReport(repo_root, tuple(auto_results), tuple(manual_blocks), tuple(uncovered), errors, statuses)
    print(json.dumps(build_json_report(report), indent=2) if args.json else format_text_report(report))
    return 1 if errors or any(r.status == "fail" for r in auto_results) or (args.strict_coverage and uncovered) else 0


if __name__ == "__main__":
    raise SystemExit(main())
