"""Find test smells in Rust source."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

from .source_text import (
    Finding,
    extract_braced_block,
    self_eq_findings,
    strip_c_comments,
)

if TYPE_CHECKING:

    from .source_text import AuditConfig

RUST_ATTR_TEST_RE = re.compile(r"^\s*#\[\s*(?:(?:[\w:]+::)?test(?:\([^)]*\))?|rstest(?:\([^)]*\))?|test_case\([^)]*\))\s*\]")
RUST_CFG_TEST_RE = re.compile(r"^\s*#\[\s*cfg\(\s*test\s*\)\s*\]")
RUST_FN_RE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)\b")
RUST_ASSERT_RE = re.compile(r"\b(?:debug_|prop_)?assert(?:_eq|_ne|_matches|_that)?!|\binsta::assert_\w+!|\bpanic!|\.assert\s*\(|\.expect_err\s*\(")
RUST_SLEEP_RE = re.compile(r"\b(?:thread::sleep|time::sleep|task::sleep|Timer::after)\s*\(")
RUST_ASSERT_EQ_RE = re.compile(r"\bassert_eq!\(\s*([^,]+?)\s*,\s*([^,)]+?)\s*(?:,|\))")
RUST_ASSERT_CMP_RE = re.compile(r"\bassert!\(\s*([^)=!<>\n]+?)\s*==\s*([^)=!<>\n]+?)\s*\)")
RUST_TAUT_LIT_RE = re.compile(r"\bassert!\(\s*true\s*\)|\bassert!\([^)]*\.len\(\)\s*>=\s*0\s*\)")


def _rust_test_line_ranges(clean_lines: list[str], is_integration: bool) -> list[tuple[int, int]]:
    if is_integration:
        return [(0, len(clean_lines) - 1)] if clean_lines else []
    ranges: list[tuple[int, int]] = []
    idx = 0
    while idx < len(clean_lines):
        if RUST_CFG_TEST_RE.match(clean_lines[idx]):
            _, end_idx = extract_braced_block(clean_lines, idx)
            ranges.append((idx, end_idx))
            idx = end_idx + 1
            continue
        idx += 1
    return ranges or ([(0, len(clean_lines) - 1)] if clean_lines else [])


def _check_rust_fn(rel_path: str, clean_lines: list[str], idx: int, should_panic: bool, findings: list[Finding]) -> int | None:
    fn_match = RUST_FN_RE.match(clean_lines[idx])
    if not fn_match:
        return None
    body, end_idx = extract_braced_block(clean_lines, idx)
    if not should_panic and not RUST_ASSERT_RE.search("\n".join(body)):
        findings.append(Finding(rel_path, idx + 1, "rust", "assertionless-test", f"{fn_match.group(1)} contains no assertion"))
    return end_idx


def _scan_rust_tests(rel_path: str, clean_lines: list[str], start: int, end: int, findings: list[Finding]) -> int:
    test_count, pending_test, should_panic, idx = 0, False, False, start
    while idx <= end:
        line = clean_lines[idx]
        if RUST_ATTR_TEST_RE.match(line):
            pending_test = True
        elif "#[should_panic" in line:
            should_panic = True
        elif pending_test:
            end_idx = _check_rust_fn(rel_path, clean_lines, idx, should_panic, findings)
            if end_idx is not None:
                test_count += 1
                pending_test, should_panic, idx = False, False, end_idx + 1
                continue
            if line.strip() and not line.strip().startswith("#["):
                pending_test, should_panic = False, False
        idx += 1
    return test_count


def _scan_rust_lines(rel_path: str, clean_lines: list[str], start: int, end: int, findings: list[Finding]) -> int:
    test_count = _scan_rust_tests(rel_path, clean_lines, start, end, findings)
    for line_no in range(start, end + 1):
        line = clean_lines[line_no]
        if RUST_SLEEP_RE.search(line):
            findings.append(Finding(rel_path, line_no + 1, "rust", "sleep-flakiness", "sleep call in test"))
        if RUST_TAUT_LIT_RE.search(line):
            findings.append(Finding(rel_path, line_no + 1, "rust", "tautological-assertion", "constant tautological assert!"))
        findings.extend(self_eq_findings(rel_path, line_no + 1, "rust", line, (RUST_ASSERT_EQ_RE, RUST_ASSERT_CMP_RE)))
    return test_count


def audit_rust(rel_path: str, text: str, config: AuditConfig) -> list[Finding]:
    findings: list[Finding] = []
    clean_lines = strip_c_comments(text)
    ranges = _rust_test_line_ranges(clean_lines, "tests" in Path(rel_path).parts)
    measured_lines = sum(end - start + 1 for start, end in ranges)
    test_count = sum(_scan_rust_lines(rel_path, clean_lines, start, end, findings) for start, end in ranges)
    if measured_lines > config.max_lines or test_count > config.max_tests:
        findings.append(Finding(rel_path, ranges[0][0] + 1 if ranges else 1, "rust", "monolithic-file", f"{measured_lines} test lines, {test_count} tests (limits: {config.max_lines} lines, {config.max_tests} tests)"))
    return findings
