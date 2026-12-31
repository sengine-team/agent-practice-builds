"""Pareto probe selection and 2x2 Q1-Q4 Test ROI triage report generation."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from .model import percentile

if TYPE_CHECKING:
    from collections.abc import Mapping

LOW_SIGNAL_KINDS = frozenset({"assertionless-test", "tautological-assertion", "weak-assertion-only", "mock-only-assertion", "over-mocked", "happy-path-only"})
SPEED_HAZARD_KINDS = frozenset({"sleep-flakiness", "subprocess-spam", "git-init-spam", "fixture-scope-waste", "parallel-blocker"})
QUADRANT_HANDOFF = {
    "Q4": "test-cleanup (delete/rewrite slow low-signal tests first)",
    "Q2": "perf-analysis / perf-hillclimb in agent-practice-perf (optimize slow or flaky tests)",
    "Q3": "mutation-testing / design-test-boundaries (strengthen fast low-signal tests)",
    "Unmeasured": "test_roi timing (measure wall time; fix flagged smells before marking Q1)",
    "Q1": "Keep (fast and useful)",
}


def _norm(path: str) -> str:
    return path.replace("\\", "/").lstrip("./")


def _index_timing(timing: Mapping[str, object] | None) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    if timing is None:
        return out
    by_file = timing.get("by_file")
    if isinstance(by_file, list):
        for item in cast("list[object]", by_file):
            if isinstance(item, dict):
                row = cast("Mapping[str, object]", item)
                key = _norm(str(row.get("file", "")))
                if key:
                    out[key] = {
                        "total_s": float(cast("float | int", row.get("total_s", 0.0))),
                        "test_count": float(cast("float | int", row.get("test_count", 0))),
                        "max_s": float(cast("float | int", row.get("max_s", 0.0))),
                    }
    return out


def _index_audit(audit: Mapping[str, object] | None) -> tuple[dict[str, list[str]], dict[str, Mapping[str, object]]]:
    findings_by_file: dict[str, list[str]] = {}
    metrics_by_file: dict[str, Mapping[str, object]] = {}
    if audit is None:
        return findings_by_file, metrics_by_file
    raw_findings = audit.get("findings")
    if isinstance(raw_findings, list):
        for item in cast("list[object]", raw_findings):
            if isinstance(item, dict):
                row = cast("Mapping[str, object]", item)
                key = _norm(str(row.get("path", "")))
                if key:
                    findings_by_file.setdefault(key, []).append(str(row.get("kind", "")))
    metrics = audit.get("metrics")
    if isinstance(metrics, dict):
        files = cast("Mapping[str, object]", metrics).get("files")
        if isinstance(files, list):
            for item in cast("list[object]", files):
                if isinstance(item, dict):
                    row = cast("Mapping[str, object]", item)
                    key = _norm(str(row.get("path", "")))
                    if key:
                        metrics_by_file[key] = row
    return findings_by_file, metrics_by_file


def _index_mutation(mutation: Mapping[str, object] | None) -> dict[str, float]:
    rates: dict[str, float] = {}
    if mutation is None:
        return rates
    files = mutation.get("files")
    if isinstance(files, dict):
        for raw_key, val in cast("Mapping[str, object]", files).items():
            if isinstance(val, dict):
                row = cast("Mapping[str, object]", val)
                if "kill_rate" in row:
                    rates[_norm(raw_key)] = float(cast("float | int", row["kill_rate"]))
                else:
                    killed = float(cast("float | int", row.get("killed", 0)))
                    total = float(cast("float | int", row.get("total", killed + float(cast("float | int", row.get("survived", 0))))))
                    if total > 0:
                        rates[_norm(raw_key)] = killed / total
    return rates


def select_probe(timing: Mapping[str, object] | None, audit: Mapping[str, object] | None, *, top_slow: int = 5, top_smelly: int = 5, budget: int = 8) -> dict[str, object]:
    timing_idx = _index_timing(timing)
    findings_idx, metrics_idx = _index_audit(audit)
    slow_ranked = sorted(timing_idx, key=lambda f: (-timing_idx[f]["total_s"], f))[:top_slow]
    smelly_ranked = sorted(findings_idx, key=lambda f: (-len(findings_idx[f]), f))[:top_smelly]
    reasons: dict[str, list[str]] = {}
    ordered: list[str] = []
    for path in slow_ranked:
        reasons.setdefault(path, []).append("top-slow")
        if path not in ordered:
            ordered.append(path)
    for path in smelly_ranked:
        reasons.setdefault(path, []).append("top-smelly")
        if path not in ordered:
            ordered.append(path)
    selected = ordered[:budget]
    targets = [{"file": p, "reasons": reasons[p], "total_s": round(timing_idx[p]["total_s"], 4) if p in timing_idx else None, "smell_count": len(findings_idx.get(p, [])), "test_count": int(timing_idx.get(p, {}).get("test_count") or cast("int", metrics_idx.get(p, {}).get("test_count", 0)))} for p in selected]
    return {"schema": "test-roi-probe/v1", "budget": budget, "selected_count": len(targets), "targets": targets}


def _classify_quadrant(wall_s: float | None, slow_cut: float, smells: list[str], kill_rate: float | None, min_kill_rate: float) -> tuple[str, str]:
    low_signal = (kill_rate is not None and kill_rate < min_kill_rate) or any(s in LOW_SIGNAL_KINDS for s in smells)
    has_speed_hazard = any(s in SPEED_HAZARD_KINDS for s in smells)
    if wall_s is None:
        return ("Unmeasured", "Smelly") if (low_signal or has_speed_hazard or smells) else ("Unmeasured", "Needs timing")
    is_slow = wall_s >= slow_cut and wall_s > 0.0
    if is_slow and low_signal:
        return "Q4", "Slow & Low-Signal"
    if is_slow:
        return "Q2", "Slow & Useful"
    if low_signal:
        return "Q3", "Fast & Low-Signal"
    if has_speed_hazard:
        return "Q2", "Flakiness/Speed Hazard"
    return "Q1", "Fast & Useful"


def build_roi_report(
    audit: Mapping[str, object] | None,
    timing: Mapping[str, object] | None,
    mutation: Mapping[str, object] | None,
    *,
    slow_threshold_s: float = 1.0,
    min_kill_rate: float = 0.60,
) -> dict[str, object]:
    timing_idx = _index_timing(timing)
    findings_idx, metrics_idx = _index_audit(audit)
    mut_idx = _index_mutation(mutation)
    all_files = sorted(set(timing_idx) | set(findings_idx) | set(metrics_idx) | set(mut_idx))
    durations = [timing_idx[f]["total_s"] for f in all_files if f in timing_idx]
    total_s = sum(durations)
    top_20_n = max(1, len(durations) // 5) if durations else 0
    pareto_share = round(sum(sorted(durations, reverse=True)[:top_20_n]) / total_s * 100.0, 1) if total_s > 0 else 0.0
    rows: list[dict[str, object]] = []
    counts = {"Q4": 0, "Q2": 0, "Q3": 0, "Unmeasured": 0, "Q1": 0}
    for path in all_files:
        wall_s = round(timing_idx[path]["total_s"], 4) if path in timing_idx else None
        smells = findings_idx.get(path, [])
        kill_rate = mut_idx.get(path)
        quad, label = _classify_quadrant(wall_s, slow_threshold_s, smells, kill_rate, min_kill_rate)
        counts[quad] += 1
        rows.append({"file": path, "quadrant": quad, "label": label, "wall_s": wall_s, "total_s": wall_s, "smells": len(smells), "smell_kinds": sorted(set(smells)), "kill_rate": round(kill_rate, 3) if kill_rate is not None else None, "handoff": QUADRANT_HANDOFF[quad]})
    order = {"Q4": 0, "Q2": 1, "Q3": 2, "Unmeasured": 3, "Q1": 4}
    rows.sort(key=lambda r: (order[str(r["quadrant"])], -(float(cast("float", r["wall_s"])) if r["wall_s"] is not None else -1.0), -int(cast("int", r["smells"])), str(r["file"])))
    vital_signs = {
        "files_evaluated": len(all_files),
        "timed_files": len(durations),
        "total_duration_s": round(total_s, 3) if durations else None,
        "p50_file_s": round(percentile(durations, 0.50), 3) if durations else None,
        "p95_file_s": round(percentile(durations, 0.95), 3) if durations else None,
        "pareto_top_20pct_time_share_pct": pareto_share if durations else None,
        "total_findings": sum(len(v) for v in findings_idx.values()),
        "mutation_probed_files": len(mut_idx),
        "quadrant_counts": counts,
    }
    return {"schema": "test-roi-report/v1", "vital_signs": vital_signs, "files": rows}


def format_roi_markdown(report: Mapping[str, object]) -> str:
    vs = cast("Mapping[str, object]", report["vital_signs"])
    q = cast("Mapping[str, int]", vs["quadrant_counts"])
    has_timing = bool(vs.get("timed_files"))
    duration_line = f"- Total timed duration: {vs['total_duration_s']}s (p50={vs['p50_file_s']}s, p95={vs['p95_file_s']}s)" if has_timing else "- Total timed duration: unmeasured (no timing data)"
    pareto_line = f"- Pareto concentration: top 20% of files hold {vs['pareto_top_20pct_time_share_pct']}% of runtime" if has_timing else "- Pareto concentration: unmeasured"
    lines = [
        "# Test Audit ROI Report",
        "",
        "## Vital Signs",
        "",
        f"- Files evaluated: {vs['files_evaluated']}",
        duration_line,
        pareto_line,
        f"- Static audit findings: {vs['total_findings']}",
        f"- Mutation-probed files: {vs['mutation_probed_files']}",
        f"- Quadrants: Q4={q['Q4']} (Slow & Low-Signal), Q2={q['Q2']} (Slow / Speed-Hazard), Q3={q['Q3']} (Fast & Low-Signal), Unmeasured={q.get('Unmeasured', 0)}, Q1={q['Q1']} (Fast & Useful)",
        "",
        "## 2x2 ROI Triage Table",
        "",
        "| Quadrant | File | Time (s) | Smells | Kill Rate | Recommended Handoff |",
        "| --- | --- | ---: | ---: | ---: | --- |",
    ]
    for item in cast("list[Mapping[str, object]]", report["files"]):
        wall = item.get("wall_s")
        time_cell = f"{float(cast('float', wall)):.2f}" if wall is not None else "—"
        kr = f"{float(cast('float', item['kill_rate'])) * 100:.0f}%" if item["kill_rate"] is not None else "n/a"
        lines.append(f"| {item['quadrant']} ({item['label']}) | `{item['file']}` | {time_cell} | {item['smells']} | {kr} | {item['handoff']} |")
    return "\n".join(lines)
