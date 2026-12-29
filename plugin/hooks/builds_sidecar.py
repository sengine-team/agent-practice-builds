"""Unified cross-suite sidecar resolution for Agent Practice Builds."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from .sidecar.errors import SidecarError
from .sidecar.resolve import resolve_sidecar

if TYPE_CHECKING:
    from collections.abc import Sequence


def ensure_within_roots(path: Path, roots: Sequence[Path], label: str = "path") -> Path:
    """Ensure path resolves inside one of the allowed roots without escaping via symlinks or '..'."""
    resolved = path.resolve()
    resolved_roots = [root.resolve() for root in roots]
    if any(resolved == root or root in resolved.parents for root in resolved_roots):
        return resolved
    raise SidecarError(f"{label} escapes allowed roots: {path}")


def resolve_verify_roots(repo_root_arg: str, sidecar_arg: Path | None) -> tuple[Path, Path, Path | None]:
    """Return (app_root, features_root, sidecar_root) for verify_features.py."""
    base = Path(repo_root_arg).resolve()
    ctx = resolve_sidecar(base, sidecar_arg)
    if ctx is None:
        return base, base, None
    return ctx.app_root, ctx.sidecar_root, ctx.sidecar_root


def resolve_drift_roots(repo: Path, sidecar_arg: Path | None) -> tuple[Path, Path]:
    """Return (app_root, sidecar_or_repo_root) for feature_drift.py."""
    ctx = resolve_sidecar(repo, sidecar_arg)
    if ctx is None:
        return repo, repo
    return ctx.app_root, ctx.sidecar_root


def resolve_audit_targets(raw_paths: Sequence[str], sidecar_arg: Path | None, cwd: Path) -> tuple[list[str], Path]:
    """Return (target_paths, display_root) for audit_tests.py with sidecar containment."""
    ctx = resolve_sidecar(cwd, sidecar_arg)
    if ctx is None:
        return list(raw_paths), cwd
    allowed = (ctx.sidecar_root, ctx.app_root)
    if raw_paths:
        resolved_targets: list[str] = []
        for raw in raw_paths:
            candidate = Path(raw)
            if not candidate.is_absolute():
                candidate = next(
                    (base / raw for base in (cwd, ctx.app_root, ctx.sidecar_root) if (base / raw).exists()),
                    cwd / raw,
                )
            resolved_targets.append(str(ensure_within_roots(candidate, allowed, "audit path")))
        return resolved_targets, ctx.app_root
    targets: list[str] = []
    if ctx.test_paths:
        for rel in ctx.test_paths:
            cand = Path(rel)
            if not cand.is_absolute():
                cand = ctx.app_root / cand
            targets.append(str(ensure_within_roots(cand, allowed, "sidecar test_paths entry")))
        targets.append(str(ctx.sidecar_root))
    else:
        targets.extend([str(ctx.app_root), str(ctx.sidecar_root)])
    return targets, ctx.app_root
