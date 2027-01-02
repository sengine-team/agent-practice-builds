"""Find test smells in Bash and TypeScript or JavaScript source."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from . import source_text as st

if TYPE_CHECKING:

    from .source_text import AuditConfig

BASH_TEST_RE = re.compile(r'^\s*(?:@test\s+["\']([^"\']+)["\']|(?:function\s+)?(test_[A-Za-z0-9_]+)\s*(?:\(\s*\))?)\s*\{')
BASH_ASSERT_RE = re.compile(r"\bassert\w*\b|\[\[?|(?<!\w)test\s+|\bcmp\s+|\bdiff\s+|\bgrep\b[^\n]*-[a-zA-Z]*q|\bfail\b|\|\|\s*(?:exit|return|fail|die)\b")
BASH_SLEEP_RE = re.compile(r"(?:^|[;&|(\s])sleep\s+[0-9.$]")
BASH_CMP_RE = re.compile(r"(?:\[\[?|test)\s+([^\s\]\[]+?)\s+(?:==|=|-eq)\s+([^\s\]\[]+?)(?:\s+\]\]?|\s*$)")
BASH_ASSERT_EQ_RE = re.compile(r"\bassert_equal\s+([^\s]+)\s+([^\s]+)")
BASH_TEST_TRUE_RE = re.compile(r"(?:\[\s*true\s*\]|\btest\s+true\b|\bassert\w*\b[^\n]*\|\|\s*true\b)")
TS_TEST_RE = re.compile(r"(?:(?<![\w.$])(?:it|test)|\bDeno\.test)(?:\.(?:only|skip|concurrent|fail|serial))?(?:\.(each))?\s*\(\s*(?:(['\"`])(.*?)\2)?")
TS_ASSERT_RE = re.compile(r"\b(?:expect|assert)(?:\s*[.(]|[A-Z_]\w*\s*\()|\.should\b|\.toThrow\b|\.rejects\b|\.resolves\b")
TS_SLEEP_RE = re.compile(r"(?:(?<![\w.$])|\b(?:window|globalThis|global|timers)\.)setTimeout\s*\(|\b(?:Atomics\.wait|waitForTimeout|sleep|delay)\s*\(")
TS_EXPECT_EQ_RE = re.compile(r"\bexpect\(\s*([^)]+?)\s*\)\.(?:toBe|toEqual|toStrictEqual)\(\s*([^)]+?)\s*\)")
TS_ASSERT_EQ_RE = re.compile(r"\bassert(?:Equals|StrictEquals|\.strictEqual|\.deepStrictEqual|\.equal)\(\s*([^,]+?)\s*,\s*([^,)]+?)\s*(?:,|\))")
TS_TAUT_LIT_RE = re.compile(r"\bexpect\(\s*true\s*\)\.toBeTruthy\(\s*\)|\bexpect\(\s*false\s*\)\.toBeFalsy\(\s*\)|\bassert(?:\.ok)?\(\s*true\s*\)")


def _audit_bash_line(rel_path: str, line_no: int, line: str) -> list[st.Finding]:
    found: list[st.Finding] = []
    if BASH_SLEEP_RE.search(line):
        found.append(st.Finding(rel_path, line_no, "bash", "sleep-flakiness", "sleep invocation in test"))
    if BASH_TEST_TRUE_RE.search(line):
        found.append(st.Finding(rel_path, line_no, "bash", "tautological-assertion", "always-true or || true neutralized check"))
        return found
    for regex in (BASH_CMP_RE, BASH_ASSERT_EQ_RE):
        cmp_match = regex.search(line)
        if cmp_match and st.normalize_expr(cmp_match.group(1)) == st.normalize_expr(cmp_match.group(2)):
            found.append(st.Finding(rel_path, line_no, "bash", "tautological-assertion", f"identical operands ({cmp_match.group(1)} == {cmp_match.group(2)})"))
    return found


def audit_bash(rel_path: str, text: str, config: AuditConfig) -> list[st.Finding]:
    raw_lines = text.splitlines()
    clean_lines = [st.strip_bash_comment(line) for line in raw_lines]
    findings: list[st.Finding] = []
    test_count, idx = 0, 0
    while idx < len(clean_lines):
        match = BASH_TEST_RE.match(clean_lines[idx])
        if match:
            test_count += 1
            name = match.group(1) or match.group(2) or f"line_{idx + 1}"
            body, end_idx = st.extract_braced_block(clean_lines, idx)
            inner = "\n".join(body[1:]) if len(body) > 1 else body[0]
            if not BASH_ASSERT_RE.search(inner):
                findings.append(st.Finding(rel_path, idx + 1, "bash", "assertionless-test", f"{name} contains no assertion"))
            idx = end_idx + 1
            continue
        idx += 1
    if len(raw_lines) > config.max_lines or test_count > config.max_tests:
        findings.append(st.Finding(rel_path, 1, "bash", "monolithic-file", f"{len(raw_lines)} lines, {test_count} tests (limits: {config.max_lines} lines, {config.max_tests} tests)"))
    for line_no, line in enumerate(clean_lines, start=1):
        findings.extend(_audit_bash_line(rel_path, line_no, line))
    return findings


def _ts_test_body(clean_lines: list[str], idx: int, match: re.Match[str]) -> tuple[str, int]:
    open_col = clean_lines[idx].find("(", match.start())
    body, end_idx, end_col = st.extract_delim_block(clean_lines, idx, "()", open_col)
    if match.group(1):
        body, end_idx, _ = st.extract_delim_block(clean_lines, end_idx, "()", end_col)
    return "\n".join(body), end_idx


def audit_ts(rel_path: str, text: str, config: AuditConfig) -> list[st.Finding]:
    clean_lines = st.strip_c_comments(text)
    findings: list[st.Finding] = []
    test_count, idx = 0, 0
    while idx < len(clean_lines):
        match = TS_TEST_RE.search(clean_lines[idx])
        if match and ".todo(" not in clean_lines[idx] and not clean_lines[idx][:match.start()].rstrip().endswith("function"):
            test_count += 1
            body_text, end_idx = _ts_test_body(clean_lines, idx, match)
            if not TS_ASSERT_RE.search(body_text):
                findings.append(st.Finding(rel_path, idx + 1, "ts", "assertionless-test", f"{match.group(3) or f'test@{idx + 1}'} contains no assertion"))
            idx = end_idx + 1
            continue
        idx += 1
    if len(clean_lines) > config.max_lines or test_count > config.max_tests:
        findings.append(st.Finding(rel_path, 1, "ts", "monolithic-file", f"{len(clean_lines)} lines, {test_count} tests (limits: {config.max_lines} lines, {config.max_tests} tests)"))
    for line_no, line in enumerate(clean_lines, start=1):
        if TS_SLEEP_RE.search(line):
            findings.append(st.Finding(rel_path, line_no, "ts", "sleep-flakiness", "timer/sleep call in test"))
        if TS_TAUT_LIT_RE.search(line):
            findings.append(st.Finding(rel_path, line_no, "ts", "tautological-assertion", "constant truthy/falsy assertion"))
        findings.extend(st.self_eq_findings(rel_path, line_no, "ts", line, (TS_EXPECT_EQ_RE, TS_ASSERT_EQ_RE)))
    return findings
