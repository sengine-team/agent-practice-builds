"""Read proof blocks and feature IDs from feature docs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

SHELL_LANGS = frozenset({"sh", "bash", "shell"})
AUTO_TAGS = frozenset({"verify", "proof"})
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
