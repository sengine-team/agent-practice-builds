"""Combine block results into feature statuses, and print them as text or JSON."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

    from .execution import BlockResult
    from .parsing import FeatureDoc, ProofBlock


@dataclass(frozen=True)
class RunReport:
    repo_root: Path
    auto_results: tuple[BlockResult, ...]
    manual_blocks: tuple[ProofBlock, ...]
    uncovered: tuple[tuple[str, str], ...]
    errors: tuple[str, ...]
    statuses: dict[str, str]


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
