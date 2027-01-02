"""Find test smells in Rust source."""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING

from . import source_text as st

if TYPE_CHECKING:

    from .source_text import AuditConfig

RUST_ATTR_TEST_RE = re.compile(r"^\s*#\[\s*(?:(?:[\w:]+::)?test(?:\([^)]*\))?|rstest(?:\([^)]*\))?|test_case\([^)]*\))\s*\]")
RUST_CFG_TEST_RE = re.compile(r"^\s*#\[\s*cfg\(\s*test\s*\)\s*\]")
RUST_FN_RE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)\b")
RUST_ASSERT_RE = re.compile(r"\b(?:debug_|prop_)?assert(?:_\w+)?!|\b(?:[\w:]+::)?assert_\w+\s*\(|\bpanic!|\.assert\s*\(|\.expect(?:_err)?\s*\(")
RUST_SLEEP_RE = re.compile(r"\b(?:thread::sleep|time::sleep|task::sleep|Timer::after)\s*\(")
RUST_ASSERT_EQ_RE = re.compile(r"\bassert_eq!\(\s*([^,]+?)\s*,\s*([^,)]+?)\s*(?:,|\))")
RUST_ASSERT_CMP_RE = re.compile(r"\bassert!\(\s*([^)=!<>\n]+?)\s*==\s*([^)=!<>\n]+?)\s*\)")
RUST_TAUT_LIT_RE = re.compile(r"\bassert!\(\s*true\s*\)|\bassert!\([^)]*\.len\(\)\s*>=\s*0\s*\)")


def _rust_test_line_ranges(clean_lines: list[str], is_integration: bool) -> list[tuple[int, int]]:
    if is_integration or not clean_lines:
        return [(0, len(clean_lines) - 1)] if clean_lines else []
    ranges: list[tuple[int, int]] = []
    idx = 0
    while idx < len(clean_lines):
        if RUST_CFG_TEST_RE.match(clean_lines[idx]):
            _, end_idx = st.extract_braced_block(clean_lines, idx)
            ranges.append((idx, end_idx))
            idx = end_idx + 1
            continue
        idx += 1
    return ranges or [(0, len(clean_lines) - 1)]


def _fn_attrs(lines: list[str], idx: int) -> tuple[bool, bool]:
    is_test, should_panic, k = False, False, idx - 1
    while k >= 0 and (not lines[k].strip() or lines[k].strip().startswith("#[")):
        is_test |= bool(RUST_ATTR_TEST_RE.match(lines[k]))
        should_panic |= "#[should_panic" in lines[k]
        k -= 1
    return is_test, should_panic


def _rust_assert_re(clean_lines: list[str]) -> re.Pattern[str]:
    bodies: dict[str, str] = {}
    idx = 0
    while idx < len(clean_lines):
        if (m := RUST_FN_RE.match(clean_lines[idx])) and not _fn_attrs(clean_lines, idx)[0]:
            body, idx = st.extract_braced_block(clean_lines, idx)
            if "{" in (joined := "\n".join(body)):
                bodies[m.group(1)] = f"{bodies.get(m.group(1), '')}\n{joined.split('{', 1)[1]}"
        idx += 1
    helpers = {n for n, b in bodies.items() if RUST_ASSERT_RE.search(b)}
    while helpers:
        pat = re.compile(RUST_ASSERT_RE.pattern + r"|\b(?:" + "|".join(re.escape(h) for h in sorted(helpers)) + r")\s*\(")
        if not (added := {n for n, b in bodies.items() if n not in helpers and pat.search(b)}):
            return pat
        helpers.update(added)
    return RUST_ASSERT_RE


def _scan_rust_lines(rel_path: str, clean_lines: list[str], span: tuple[int, int], assert_re: re.Pattern[str], findings: list[st.Finding]) -> int:
    test_count, idx = 0, span[0]
    while idx <= span[1]:
        if (m := RUST_FN_RE.match(clean_lines[idx])) and (attrs := _fn_attrs(clean_lines, idx))[0]:
            test_count += 1
            body, end_idx = st.extract_braced_block(clean_lines, idx)
            if not attrs[1] and not assert_re.search("\n".join(body).split("{", 1)[-1]):
                findings.append(st.Finding(rel_path, idx + 1, "rust", "assertionless-test", f"{m.group(1)} contains no assertion"))
            idx = end_idx + 1
            continue
        idx += 1
    for line_no in range(span[0], span[1] + 1):
        line = clean_lines[line_no]
        if RUST_SLEEP_RE.search(line):
            findings.append(st.Finding(rel_path, line_no + 1, "rust", "sleep-flakiness", "sleep call in test"))
        if RUST_TAUT_LIT_RE.search(line):
            findings.append(st.Finding(rel_path, line_no + 1, "rust", "tautological-assertion", "constant tautological assert!"))
        findings.extend(st.self_eq_findings(rel_path, line_no + 1, "rust", line, (RUST_ASSERT_EQ_RE, RUST_ASSERT_CMP_RE)))
    return test_count


def audit_rust(rel_path: str, text: str, config: AuditConfig) -> list[st.Finding]:
    findings: list[st.Finding] = []
    clean_lines = st.strip_c_comments(text)
    assert_re, ranges = _rust_assert_re(clean_lines), _rust_test_line_ranges(clean_lines, "tests" in Path(rel_path).parts)
    measured_lines = sum(end - start + 1 for start, end in ranges)
    test_count = sum(_scan_rust_lines(rel_path, clean_lines, span, assert_re, findings) for span in ranges)
    if measured_lines > config.max_lines or test_count > config.max_tests:
        findings.append(st.Finding(rel_path, ranges[0][0] + 1 if ranges else 1, "rust", "monolithic-file", f"{measured_lines} test lines, {test_count} tests (limits: {config.max_lines} lines, {config.max_tests} tests)"))
    return findings
