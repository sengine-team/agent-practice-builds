"""Records the review harness stores, and how they are read and written as JSON."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import cast

TIER_RANK: dict[str, int] = {"fast": 1, "standard": 2, "deep": 3, "frontier": 4}
VALID_SEVERITIES = frozenset({"Important", "Nit", "Pre-existing"})
VALID_STATUSES = frozenset({"open", "resolved", "dismissed"})


class HarnessError(Exception):
    """Raised when git metadata, arguments, or state files are invalid."""


@dataclass(frozen=True)
class DiffStats:
    files: tuple[str, ...]
    insertions: int
    deletions: int
    binary_files: int
    commit_count: int
    commits: tuple[str, ...]
    cross_module_count: int
    rules_files_touched: tuple[str, ...]
    security_sensitive_paths: tuple[str, ...]

    @property
    def total_lines(self) -> int:
        return self.insertions + self.deletions


@dataclass(frozen=True)
class PinnedRule:
    path: str
    source_ref: str
    blob_sha: str
    sha256: str
    size_bytes: int
    modified_in_branch: bool
    content: str | None = None


@dataclass(frozen=True)
class FindingRecord:
    id: str
    severity: str
    location: str
    summary: str
    status: str
    reason: str
    found_in_tier: str

    def to_dict(self) -> dict[str, str]:
        return {
            "id": self.id,
            "severity": self.severity,
            "location": self.location,
            "summary": self.summary,
            "status": self.status,
            "reason": self.reason,
            "found_in_tier": self.found_in_tier,
        }


@dataclass(frozen=True)
class ClearedTier:
    tier: str
    model: str
    sha: str

    def to_dict(self) -> dict[str, str]:
        return {"tier": self.tier, "model": self.model, "sha": self.sha}


@dataclass(frozen=True)
class ReviewState:
    base_ref: str
    merge_base: str
    reviewed_sha: str
    tier: str
    model: str
    cleared_tiers: tuple[ClearedTier, ...]
    round: int
    findings: tuple[FindingRecord, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "base_ref": self.base_ref,
            "merge_base": self.merge_base,
            "reviewed_sha": self.reviewed_sha,
            "tier": self.tier,
            "model": self.model,
            "cleared_tiers": [item.to_dict() for item in self.cleared_tiers],
            "round": self.round,
            "findings": [item.to_dict() for item in self.findings],
        }


def _as_dict(raw: object, label: str) -> dict[str, object]:
    if not isinstance(raw, dict):
        raise HarnessError(f"{label} must be a JSON object")
    items = cast("dict[object, object]", raw).items()
    return {str(k): v for k, v in items}


def _as_list(raw: object, label: str) -> list[object]:
    if not isinstance(raw, list):
        raise HarnessError(f"{label} must be a list")
    return list(cast("list[object]", raw))


def _as_str(obj: dict[str, object], key: str, default: str = "") -> str:
    val = obj.get(key, default)
    if not isinstance(val, str):
        raise HarnessError(f"expected string for {key!r}")
    return val


def parse_finding(raw: object, default_tier: str) -> FindingRecord:
    entry = _as_dict(raw, "finding entry")
    fid = _as_str(entry, "id").strip()
    severity = _as_str(entry, "severity").strip()
    location = _as_str(entry, "location").strip()
    summary = _as_str(entry, "summary").strip()
    status = _as_str(entry, "status", "open").strip() or "open"
    reason = _as_str(entry, "reason", "").strip()
    found_in_tier = _as_str(entry, "found_in_tier", default_tier).strip() or default_tier
    if not fid or not location or not summary:
        raise HarnessError("finding requires non-empty id, location, and summary")
    if severity not in VALID_SEVERITIES:
        raise HarnessError(f"invalid severity {severity!r}")
    if status not in VALID_STATUSES:
        raise HarnessError(f"invalid status {status!r}")
    if status == "dismissed" and not reason:
        raise HarnessError(f"dismissed finding {fid!r} requires a non-empty reason")
    return FindingRecord(fid, severity, location, summary, status, reason, found_in_tier)


def load_state(path: Path) -> ReviewState | None:
    if not path.is_file():
        return None
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HarnessError(f"cannot read state file {path}: {exc}") from exc
    data = _as_dict(raw, f"state file {path}")
    tier = _as_str(data, "tier")
    if tier not in TIER_RANK:
        raise HarnessError(f"invalid tier {tier!r} in state file")
    round_val = data.get("round", 1)
    if not isinstance(round_val, int) or isinstance(round_val, bool) or round_val < 1:
        raise HarnessError("invalid round in state file")

    cleared: list[ClearedTier] = []
    for item in _as_list(data.get("cleared_tiers", []), "cleared_tiers"):
        cdict = _as_dict(item, "cleared_tiers entry")
        cleared.append(ClearedTier(_as_str(cdict, "tier"), _as_str(cdict, "model"), _as_str(cdict, "sha")))

    findings = tuple(parse_finding(item, tier) for item in _as_list(data.get("findings", []), "findings"))
    return ReviewState(
        base_ref=_as_str(data, "base_ref"),
        merge_base=_as_str(data, "merge_base"),
        reviewed_sha=_as_str(data, "reviewed_sha"),
        tier=tier,
        model=_as_str(data, "model"),
        cleared_tiers=tuple(cleared),
        round=round_val,
        findings=findings,
    )


def save_state(path: Path, state: ReviewState) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".review-state-", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state.to_dict(), handle, indent=2)
            handle.write("\n")
        tmp_path.replace(path)
    except OSError as exc:
        tmp_path.unlink(missing_ok=True)
        raise HarnessError(f"cannot write state file {path}: {exc}") from exc


def _read_findings(source: str) -> str:
    try:
        return sys.stdin.read() if source == "-" else Path(source).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise HarnessError(f"cannot read findings {source}: {exc}") from exc


def load_findings_arg(source: str | None, tier: str) -> tuple[FindingRecord, ...]:
    if not source:
        return ()
    raw_text = _read_findings(source)
    try:
        parsed: object = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise HarnessError(f"invalid findings JSON: {exc}") from exc
    return tuple(parse_finding(item, tier) for item in _as_list(parsed, "findings JSON"))
