#!/usr/bin/env python3
"""Parse docs/features/*.md and run deterministic fenced shell proof blocks."""

from __future__ import annotations

import argparse
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

if __package__:
    from .feature_proofs.discovery import discover_feature_files, load_sidecar_verify
    from .feature_proofs.execution import (
        BlockResult,
        ProofSettings,
        execute_proof_block,
        resolve_scratch_base,
    )
    from .feature_proofs.parsing import parse_feature_doc
    from .feature_proofs.reporting import (
        RunReport,
        aggregate_feature_statuses,
        build_json_report,
        format_text_report,
    )
else:
    from feature_proofs.discovery import discover_feature_files, load_sidecar_verify
    from feature_proofs.execution import (
        BlockResult,
        ProofSettings,
        execute_proof_block,
        resolve_scratch_base,
    )
    from feature_proofs.parsing import parse_feature_doc
    from feature_proofs.reporting import (
        RunReport,
        aggregate_feature_statuses,
        build_json_report,
        format_text_report,
    )

if TYPE_CHECKING:

    from .feature_proofs.parsing import FeatureDoc, ProofBlock

MANUAL_TAGS = frozenset({"manual", "judgment"})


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
    settings = ProofSettings(repo_root, args.timeout, resolve_scratch_base(args.scratch_root), args.keep_scratch, sidecar_root)
    if len(auto_blocks) <= 1:
        return [execute_proof_block(b, settings) for b in auto_blocks]
    workers = min(len(auto_blocks), os.cpu_count() or 1, 6)

    def _run_block(block: ProofBlock) -> BlockResult:
        return execute_proof_block(block, settings)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(_run_block, auto_blocks))


def _discover_with_sidecar(args: argparse.Namespace) -> tuple[Path, Path, Path | None, list[Path]]:
    repo_root, features_root, sidecar_root = load_sidecar_verify(args.repo_root, args.sidecar)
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
