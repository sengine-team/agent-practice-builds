#!/usr/bin/env python3
"""Static test-cleanup pre-check for Python, Bash, TypeScript/JS, and Rust tests."""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path

SKIP_DIRS = frozenset({".git", ".hg", ".venv", "venv", "node_modules", "target", "dist", "build", "mutants", "__pycache__", ".worktrees", ".tox", ".mypy_cache", ".ruff_cache", ".pytest_cache"})
TS_SUFFIXES = (".test.ts", ".spec.ts", ".test.tsx", ".spec.tsx", ".test.js", ".spec.js", ".test.mjs", ".spec.mjs", ".test.cjs", ".spec.cjs")
TS_EXTS = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"})
BASH_EXTS = frozenset({".sh", ".bash", ".bats"})
RUST_TEST_MARKER_RE = re.compile(r"#\[\s*(?:cfg\(\s*test\s*\)|(?:[\w:]+::)?test\b|rstest\b)")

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

RUST_ATTR_TEST_RE = re.compile(r"^\s*#\[\s*(?:(?:[\w:]+::)?test(?:\([^)]*\))?|rstest(?:\([^)]*\))?|test_case\([^)]*\))\s*\]")
RUST_CFG_TEST_RE = re.compile(r"^\s*#\[\s*cfg\(\s*test\s*\)\s*\]")
RUST_FN_RE = re.compile(r"^\s*(?:pub(?:\([^)]*\))?\s+)?(?:async\s+)?fn\s+([A-Za-z_]\w*)\b")
RUST_ASSERT_RE = re.compile(r"\b(?:debug_|prop_)?assert(?:_eq|_ne|_matches|_that)?!|\binsta::assert_\w+!|\bpanic!|\.assert\s*\(|\.expect_err\s*\(")
RUST_SLEEP_RE = re.compile(r"\b(?:thread::sleep|time::sleep|task::sleep|Timer::after)\s*\(")
RUST_ASSERT_EQ_RE = re.compile(r"\bassert_eq!\(\s*([^,]+?)\s*,\s*([^,)]+?)\s*(?:,|\))")
RUST_ASSERT_CMP_RE = re.compile(r"\bassert!\(\s*([^)=!<>\n]+?)\s*==\s*([^)=!<>\n]+?)\s*\)")
RUST_TAUT_LIT_RE = re.compile(r"\bassert!\(\s*true\s*\)|\bassert!\([^)]*\.len\(\)\s*>=\s*0\s*\)")


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    lang: str
    kind: str
    detail: str


@dataclass(frozen=True)
class AuditConfig:
    max_lines: int = 300
    max_tests: int = 20


def normalize_expr(text: str) -> str:
    return re.sub(r"\s+", "", text.strip().strip("\"'`"))


C_COMMENT_OR_STRING_RE = re.compile(
    r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`|//[^\n]*|/\*[\s\S]*?\*/',
)
BRACE_TOKEN_RE = re.compile(r'"(?:\\.|[^"\\])*"|\'[^\']*\'|`(?:\\.|[^`\\])*`|([{}])')


def _replace_c_token(match: re.Match[str]) -> str:
    token = match.group(0)
    if token.startswith("//"):
        return ""
    if token.startswith("/*"):
        return re.sub(r"[^\n]", " ", token)
    return token


def strip_c_comments(text: str) -> list[str]:
    return C_COMMENT_OR_STRING_RE.sub(_replace_c_token, text).splitlines()


def strip_bash_comment(line: str) -> str:
    quote = ""
    idx = 0
    while idx < len(line):
        ch = line[idx]
        if quote:
            if ch == "\\" and quote == '"' and idx + 1 < len(line):
                idx += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and (idx == 0 or line[idx - 1].isspace() or line[idx - 1] in ";(&|"):
            return line[:idx]
        idx += 1
    return line


def _scan_line_braces(line: str, depth: int, started: bool) -> tuple[int, bool, bool]:
    for match in BRACE_TOKEN_RE.finditer(line):
        brace = match.group(1)
        if brace == "{":
            depth += 1
            started = True
        elif brace == "}" and started:
            depth -= 1
            if depth == 0:
                return depth, started, True
    return depth, started, False


def extract_braced_block(lines: list[str], start_idx: int) -> tuple[list[str], int]:
    depth, started = 0, False
    collected: list[str] = []
    idx = start_idx
    while idx < len(lines):
        collected.append(lines[idx])
        depth, started, closed = _scan_line_braces(lines[idx], depth, started)
        if closed or (not started and idx > start_idx + 3):
            return collected, idx
        idx += 1
    return collected, min(idx, len(lines) - 1)


def _is_truthy_constant(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and bool(node.value) is True


def _is_falsy_constant(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and bool(node.value) is False


def _callee_name(func: ast.expr) -> str:
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else ""


def _tautological_compare(test: ast.Compare) -> str | None:
    if len(test.ops) != 1 or len(test.comparators) != 1:
        return None
    op, left, right = test.ops[0], test.left, test.comparators[0]
    if isinstance(op, (ast.Eq, ast.Is, ast.LtE, ast.GtE)) and ast.dump(left) == ast.dump(right):
        return f"self-comparison ({ast.unparse(test)})"
    if isinstance(op, ast.GtE) and isinstance(left, ast.Call) and _callee_name(left.func) == "len" and isinstance(right, ast.Constant) and right.value == 0:
        return "len(...) >= 0 is always true"
    return None


def _is_tautological_assert(node: ast.Assert) -> str | None:
    test = node.test
    if _is_truthy_constant(test):
        return f"constant truthy assertion ({ast.unparse(test)})"
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or) and any(_is_truthy_constant(v) for v in test.values):
        return f"always-true boolean 'or' ({ast.unparse(test)})"
    if isinstance(test, ast.Compare):
        return _tautological_compare(test)
    if isinstance(test, ast.Call) and _callee_name(test.func) == "isinstance" and len(test.args) == 2 and isinstance(test.args[1], ast.Name) and test.args[1].id == "object":
        return "isinstance(..., object) is always true"
    return None


def _is_tautological_call(node: ast.Call) -> str | None:
    name = _callee_name(node.func)
    if name == "assertTrue" and node.args and _is_truthy_constant(node.args[0]):
        return f"{name}({ast.unparse(node.args[0])}) is always true"
    if name == "assertFalse" and node.args and _is_falsy_constant(node.args[0]):
        return f"{name}({ast.unparse(node.args[0])}) is always true"
    if name in {"assertEqual", "assertIs"} and len(node.args) >= 2 and ast.dump(node.args[0]) == ast.dump(node.args[1]):
        return f"{name} compares identical expressions"
    return None


def _python_func_has_assertion(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for node in ast.walk(func):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Call):
            name = _callee_name(node.func)
            if name.startswith(("assert", "expect")) or name in {"fail", "raises", "warns", "deprecated_call"}:
                return True
    return False


def _audit_python_nodes(rel_path: str, tree: ast.AST) -> list[Finding]:
    findings: list[Finding] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            reason = _is_tautological_assert(node)
            if reason:
                findings.append(Finding(rel_path, node.lineno, "python", "tautological-assertion", reason))
        elif isinstance(node, ast.Call):
            if _callee_name(node.func) == "sleep":
                findings.append(Finding(rel_path, node.lineno, "python", "sleep-flakiness", f"sleep call ({ast.unparse(node)})"))
            taut = _is_tautological_call(node)
            if taut:
                findings.append(Finding(rel_path, node.lineno, "python", "tautological-assertion", taut))
    return findings


def audit_python(rel_path: str, text: str, config: AuditConfig) -> list[Finding]:
    lines = text.splitlines()
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [Finding(rel_path, exc.lineno or 1, "python", "parse-error", f"syntax error: {exc.msg}")]
    findings: list[Finding] = []
    test_funcs = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_")]
    if len(lines) > config.max_lines or len(test_funcs) > config.max_tests:
        findings.append(Finding(rel_path, 1, "python", "monolithic-file", f"{len(lines)} lines, {len(test_funcs)} tests (limits: {config.max_lines} lines, {config.max_tests} tests)"))
    findings.extend(
        Finding(rel_path, func.lineno, "python", "assertionless-test", f"{func.name} contains no assertion")
        for func in test_funcs
        if not _python_func_has_assertion(func)
    )
    findings.extend(_audit_python_nodes(rel_path, tree))
    return findings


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


def _self_eq_findings(rel_path: str, line_no: int, lang: str, line: str, regexes: tuple[re.Pattern[str], ...]) -> list[Finding]:
    return [
        Finding(rel_path, line_no, lang, "tautological-assertion", f"self-equality ({m.group(1).strip()})")
        for regex in regexes
        for m in regex.finditer(line)
        if normalize_expr(m.group(1)) == normalize_expr(m.group(2))
    ]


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
        findings.extend(_self_eq_findings(rel_path, line_no, "ts", line, (TS_EXPECT_EQ_RE, TS_ASSERT_EQ_RE)))
    return findings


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
        findings.extend(_self_eq_findings(rel_path, line_no + 1, "rust", line, (RUST_ASSERT_EQ_RE, RUST_ASSERT_CMP_RE)))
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


def _is_rust_test_file(path: Path, explicit: bool, in_tests: bool) -> bool:
    if explicit or in_tests:
        return True
    try:
        return bool(RUST_TEST_MARKER_RE.search(path.read_text(encoding="utf-8", errors="ignore")))
    except OSError:
        return False


def _is_bash_test_file(path: Path, explicit: bool, in_tests: bool) -> bool:
    return explicit or path.suffix.lower() == ".bats" or path.name.startswith("test_") or path.stem.endswith("_test") or in_tests


def classify_file(path: Path, explicit: bool) -> str | None:
    name, suffix = path.name, path.suffix.lower()
    in_tests = "tests" in path.parts or "test" in path.parts
    if suffix == ".py" and (explicit or name.startswith("test_") or name.endswith("_test.py")):
        return "python"
    if suffix in BASH_EXTS and _is_bash_test_file(path, explicit, in_tests):
        return "bash"
    if name.lower().endswith(TS_SUFFIXES) or (explicit and suffix in TS_EXTS):
        return "ts"
    if suffix == ".rs" and _is_rust_test_file(path, explicit, in_tests):
        return "rust"
    return None


def _walk_filtered(root: Path) -> list[tuple[Path, list[str]]]:
    entries: list[tuple[Path, list[str]]] = []
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            children = sorted(current.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        dirs = [c.name for c in children if not c.is_symlink() and c.is_dir() and c.name not in SKIP_DIRS]
        files = [c.name for c in children if not c.is_symlink() and c.is_file()]
        entries.append((current, files))
        stack.extend(current / dname for dname in reversed(dirs))
    return entries


def _maybe_add(candidate: Path, explicit: bool, langs: set[str] | None, seen: set[Path], found: list[tuple[Path, str]]) -> None:
    lang = classify_file(candidate, explicit=explicit)
    resolved = candidate.resolve()
    if lang and (not langs or lang in langs) and resolved not in seen:
        seen.add(resolved)
        found.append((candidate, lang))


def discover_test_files(targets: list[str], langs: set[str] | None) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    seen: set[Path] = set()
    for raw in targets or ["."]:
        target = Path(raw)
        if not target.exists():
            raise FileNotFoundError(f"path not found: {raw}")
        if target.is_file():
            _maybe_add(target, True, langs, seen, found)
            continue
        for current, files in _walk_filtered(target):
            for fname in files:
                _maybe_add(current / fname, False, langs, seen, found)
    return sorted(found, key=lambda pair: pair[0].as_posix())


AUDITOR_BY_LANG = {"python": audit_python, "bash": audit_bash, "ts": audit_ts, "rust": audit_rust}


def format_text(files_scanned: int, findings: list[Finding]) -> str:
    by_kind: dict[str, int] = {}
    lines: list[str] = []
    for item in findings:
        by_kind[item.kind] = by_kind.get(item.kind, 0) + 1
        lines.append(f"{item.path}:{item.line} [{item.kind}] ({item.lang}) {item.detail}")
    breakdown = ", ".join(f"{k}={v}" for k, v in sorted(by_kind.items())) if by_kind else "none"
    lines.append(f"Summary: scanned {files_scanned} test file(s), {len(findings)} finding(s) ({breakdown})")
    return "\n".join(lines)


def build_json(files_scanned: int, findings: list[Finding]) -> dict[str, object]:
    by_kind: dict[str, int] = {}
    for item in findings:
        by_kind[item.kind] = by_kind.get(item.kind, 0) + 1
    return {"files_scanned": files_scanned, "findings": [{"path": f.path, "line": f.line, "lang": f.lang, "kind": f.kind, "detail": f.detail} for f in findings], "summary": {"total": len(findings), "by_kind": by_kind}}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Static pre-check for monolithic, assertionless, sleep-flaky, and tautological tests.")
    parser.add_argument("paths", nargs="*", help="Files or directories to scan (default: .)")
    parser.add_argument("--sidecar", type=Path, default=None, help="Sidecar build directory")
    parser.add_argument("--max-lines", type=int, default=300, help="Max lines per test file before flagging monolithic-file (default: 300)")
    parser.add_argument("--max-tests", type=int, default=20, help="Max test cases per file before flagging monolithic-file (default: 20)")
    parser.add_argument("--lang", action="append", choices=sorted(AUDITOR_BY_LANG), default=[], help="Restrict scan to language(s)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument("--exit-zero", action="store_true", help="Exit 0 even when findings are reported")
    return parser


def _resolve_sidecar_targets(raw_paths: list[str], sidecar: Path | None, cwd: Path) -> tuple[list[str], Path]:
    hooks_dir = str(Path(__file__).resolve().parents[1] / "plugin" / "hooks")
    if hooks_dir not in sys.path:
        sys.path.insert(0, hooks_dir)
    from builds_sidecar import resolve_audit_targets

    return resolve_audit_targets(raw_paths, sidecar, cwd)


def _relative_path(path: Path, cwd: Path) -> str:
    try:
        return path.resolve().relative_to(cwd).as_posix()
    except ValueError:
        return path.as_posix()


def _collect_findings(targets: list[tuple[Path, str]], cwd: Path, config: AuditConfig) -> list[Finding]:
    findings: list[Finding] = []
    for path, lang in targets:
        findings.extend(AUDITOR_BY_LANG[lang](_relative_path(path, cwd), path.read_text(encoding="utf-8", errors="replace"), config))
    findings.sort(key=lambda f: (f.path, f.line, f.kind))
    return findings


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.max_lines < 1 or args.max_tests < 1:
        print("error: --max-lines and --max-tests must be >= 1", file=sys.stderr)
        return 2
    config = AuditConfig(max_lines=args.max_lines, max_tests=args.max_tests)
    try:
        resolved_paths, display_root = _resolve_sidecar_targets(args.paths, args.sidecar, Path.cwd().resolve())
        targets = discover_test_files(resolved_paths, set(args.lang) if args.lang else None)
    except Exception as exc:
        if isinstance(exc, FileNotFoundError) or type(exc).__name__ == "SidecarError":
            print(f"error: {exc}", file=sys.stderr)
            return 2
        raise
    findings = _collect_findings(targets, display_root, config)
    print(json.dumps(build_json(len(targets), findings), indent=2) if args.json else format_text(len(targets), findings))
    return 0 if (args.exit_zero or not findings) else 1


if __name__ == "__main__":
    raise SystemExit(main())
