"""Find test smells in Bash and TypeScript or JavaScript source."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from .source_text import (
    Finding,
    extract_braced_block,
    normalize_expr,
    self_eq_findings,
    strip_bash_comment,
    strip_c_comments,
)

if TYPE_CHECKING:

    from .source_text import AuditConfig

BASH_TEST_RE = re.compile(r'^\s*(?:@test\s+["\']([^"\']+)["\']|(?:function\s+)?(test_[A-Za-z0-9_]+)\s*(?:\(\s*\))?)\s*\{')
BASH_ASSERT_RE = re.compile(r"\bassert\w*\b|\[\[?|(?<!\w)test\s+|\bcmp\s+|\bdiff\s+|\bgrep\b[^\n]*-[a-zA-Z]*q|\bfail\b|\|\|\s*(?:exit|return|fail|die)\b")
BASH_SLEEP_RE = re.compile(r"(?:^|[;&|(\s])sleep\s+[0-9.$]")
BASH_CMP_RE = re.compile(r"(?:\[\[?|test)\s+([^\s\]\[]+?)\s+(?:==|=|-eq)\s+([^\s\]\[]+?)(?:\s+\]\]?|\s*$)")
BASH_ASSERT_EQ_RE = re.compile(r"\bassert_equal\s+([^\s]+)\s+([^\s]+)")
BASH_TEST_TRUE_RE = re.compile(r"(?:\[\s*true\s*\]|\btest\s+true\b|\bassert\w*\b[^\n]*\|\|\s*true\b)")
TS_TEST_RE = re.compile(r"\b(?:it|test|Deno\.test)(?:\.(?:only|skip|concurrent|each\([^)]*\)))?\s*\(\s*(?:(['\"`])(.*?)\1)?")
TS_ASSERT_RE = re.compile(r"\bexpect\s*\(|\bassert(?:Equals|StrictEquals|NotEquals|Match|ObjectMatch|Throws|Rejects|Exists|ArrayIncludes)?\s*[.(]|\.should\b|\.toThrow\b|\.rejects\b|\.resolves\b")
TS_SLEEP_RE = re.compile(r"\b(?:setTimeout|Atomics\.wait|waitForTimeout|sleep|delay)\s*\(")
TS_EXPECT_EQ_RE = re.compile(r"\bexpect\(\s*([^)]+?)\s*\)\.(?:toBe|toEqual|toStrictEqual)\(\s*([^)]+?)\s*\)")
TS_ASSERT_EQ_RE = re.compile(r"\bassert(?:Equals|StrictEquals|\.strictEqual|\.deepStrictEqual|\.equal)\(\s*([^,]+?)\s*,\s*([^,)]+?)\s*(?:,|\))")
TS_TAUT_LIT_RE = re.compile(r"\bexpect\(\s*true\s*\)\.toBeTruthy\(\s*\)|\bexpect\(\s*false\s*\)\.toBeFalsy\(\s*\)|\bassert(?:\.ok)?\(\s*true\s*\)")


def _audit_bash_line(rel_path: str, line_no: int, line: str) -> list[Finding]:
    found: list[Finding] = []
    if BASH_SLEEP_RE.search(line):
        found.append(Finding(rel_path, line_no, "bash", "sleep-flakiness", "sleep invocation in test"))
    if BASH_TEST_TRUE_RE.search(line):
        found.append(Finding(rel_path, line_no, "bash", "tautological-assertion", "always-true or || true neutralized check"))
        return found
    for regex in (BASH_CMP_RE, BASH_ASSERT_EQ_RE):
        cmp_match = regex.search(line)
        if cmp_match and normalize_expr(cmp_match.group(1)) == normalize_expr(cmp_match.group(2)):
            found.append(Finding(rel_path, line_no, "bash", "tautological-assertion", f"identical operands ({cmp_match.group(1)} == {cmp_match.group(2)})"))
    return found


def audit_bash(rel_path: str, text: str, config: AuditConfig) -> list[Finding]:
    raw_lines = text.splitlines()
    clean_lines = [strip_bash_comment(line) for line in raw_lines]
    findings: list[Finding] = []
    test_count, idx = 0, 0
    while idx < len(clean_lines):
        match = BASH_TEST_RE.match(clean_lines[idx])
        if match:
            test_count += 1
            name = match.group(1) or match.group(2) or f"line_{idx + 1}"
            body, end_idx = extract_braced_block(clean_lines, idx)
            inner = "\n".join(body[1:]) if len(body) > 1 else body[0]
            if not BASH_ASSERT_RE.search(inner):
                findings.append(Finding(rel_path, idx + 1, "bash", "assertionless-test", f"{name} contains no assertion"))
            idx = end_idx + 1
            continue
        idx += 1
    if len(raw_lines) > config.max_lines or test_count > config.max_tests:
        findings.append(Finding(rel_path, 1, "bash", "monolithic-file", f"{len(raw_lines)} lines, {test_count} tests (limits: {config.max_lines} lines, {config.max_tests} tests)"))
    for line_no, line in enumerate(clean_lines, start=1):
        findings.extend(_audit_bash_line(rel_path, line_no, line))
    return findings


def audit_ts(rel_path: str, text: str, config: AuditConfig) -> list[Finding]:
    clean_lines = strip_c_comments(text)
    findings: list[Finding] = []
    test_count, idx = 0, 0
    while idx < len(clean_lines):
        match = TS_TEST_RE.search(clean_lines[idx])
        if match and ".todo(" not in clean_lines[idx]:
            test_count += 1
            name = match.group(2) or f"test@{idx + 1}"
            body, end_idx = extract_braced_block(clean_lines, idx)
            if not TS_ASSERT_RE.search("\n".join(body)):
                findings.append(Finding(rel_path, idx + 1, "ts", "assertionless-test", f"{name} contains no assertion"))
            idx = end_idx + 1
            continue
        idx += 1
    if len(clean_lines) > config.max_lines or test_count > config.max_tests:
        findings.append(Finding(rel_path, 1, "ts", "monolithic-file", f"{len(clean_lines)} lines, {test_count} tests (limits: {config.max_lines} lines, {config.max_tests} tests)"))
    for line_no, line in enumerate(clean_lines, start=1):
        if TS_SLEEP_RE.search(line):
            findings.append(Finding(rel_path, line_no, "ts", "sleep-flakiness", "timer/sleep call in test"))
        if TS_TAUT_LIT_RE.search(line):
            findings.append(Finding(rel_path, line_no, "ts", "tautological-assertion", "constant truthy/falsy assertion"))
        findings.extend(self_eq_findings(rel_path, line_no, "ts", line, (TS_EXPECT_EQ_RE, TS_ASSERT_EQ_RE)))
    return findings
