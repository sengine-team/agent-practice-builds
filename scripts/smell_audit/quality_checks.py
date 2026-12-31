"""Usefulness smells and per-file metrics for audit-profile static test audits."""

from __future__ import annotations

import ast
import dataclasses
import re

from .python_checks import collect_sleep_bindings, is_real_sleep_call, iter_python_tests
from .python_tautology import callee_name
from .source_text import Finding, strip_c_comments

MOCK_FACTORIES = frozenset({"Mock", "MagicMock", "AsyncMock", "create_autospec", "patch", "setattr"})
MOCK_ASSERT_METHODS = frozenset({
    "assert_called", "assert_called_once", "assert_called_with", "assert_called_once_with",
    "assert_any_call", "assert_has_calls", "assert_not_called",
})
MOCK_ATTR_NAMES = frozenset({"called", "call_count", "call_args", "call_args_list"})
WEAK_UNITTEST_ASSERTS = frozenset({"assertIsNotNone", "assertIsInstance", "assertTrue", "assertFalse"})
BROAD_EXC_NAMES = frozenset({"Exception", "BaseException"})
ERROR_CALL_NAMES = frozenset({"raises", "assertRaises", "assertRaisesRegex", "warns"})
ERROR_WORD_RE = re.compile(r"\b(?:error|invalid|bad|fail|reject|deny|missing|corrupt|timeout|refuse|empty|unreadable|broken|boom)\b", re.IGNORECASE)
TS_SKIP_RE = re.compile(r"\b(?:it|test|describe)\.skip\s*\(")
RUST_IGNORE_RE = re.compile(r"#\[\s*ignore\s*\]")
SUBPROCESS_NAMES = frozenset({"run", "Popen", "check_output", "check_call", "call", "system"})


@dataclasses.dataclass(frozen=True)
class FileMetrics:
    path: str
    lang: str
    is_helper: bool
    loc: int
    test_count: int
    assertion_count: int
    mock_count: int
    subprocess_count: int
    sleep_count: int
    error_checks: int
    finding_count: int = 0


def _is_weak_assert(node: ast.Assert) -> bool:
    test = node.test
    if isinstance(test, (ast.Name, ast.Attribute)):
        return True
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], (ast.IsNot, ast.Is)) and isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value is None:
        return True
    return isinstance(test, ast.Call) and callee_name(test.func) == "isinstance"


def _is_mock_assert_expr(node: ast.expr) -> bool:
    return any(isinstance(sub, ast.Attribute) and sub.attr in MOCK_ATTR_NAMES for sub in ast.walk(node))


def _is_mock_setup(node: ast.expr) -> bool:
    if isinstance(node, ast.Call):
        name = callee_name(node.func)
        if name in MOCK_FACTORIES:
            return True
        if isinstance(node.func, ast.Attribute) and node.func.attr in {"object", "dict", "multiple"} and callee_name(node.func.value) == "patch":
            return True
    return False


def _internal_mock_target(node: ast.Call) -> str | None:
    name = callee_name(node.func)
    if name == "patch" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
        target = node.args[0].value
        if any(seg.startswith("_") and not seg.startswith("__") for seg in target.split(".")):
            return target
    if name in {"object", "setattr"} and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant) and isinstance(node.args[1].value, str):
        attr = node.args[1].value
        if attr.startswith("_") and not attr.startswith("__"):
            return attr
    return None


def _is_broad_raises(node: ast.Call) -> bool:
    if callee_name(node.func) not in {"raises", "assertRaises"} or not node.args:
        return False
    first = node.args[0]
    if not (isinstance(first, ast.Name) and first.id in BROAD_EXC_NAMES):
        return False
    return not any(kw.arg == "match" and not (isinstance(kw.value, ast.Constant) and kw.value.value is None) for kw in node.keywords)


def _is_unreasoned_skip_call(node: ast.Call) -> bool:
    if callee_name(node.func) not in {"skip", "skipTest"}:
        return False
    if isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id not in {"pytest", "unittest", "self"}:
        return False
    if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str) and node.args[0].value.strip():
        return False
    return not any(kw.arg == "reason" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str) and kw.value.value.strip() for kw in node.keywords)


def _has_assert_in_stmts(stmts: list[ast.stmt]) -> bool:
    for stmt in stmts:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Assert):
                return True
            if isinstance(node, ast.Call) and (callee_name(node.func).startswith(("assert", "expect")) or callee_name(node.func) in {"fail", "skipTest"}):
                return True
    return False


def _conditional_assert_lines(func: ast.FunctionDef | ast.AsyncFunctionDef) -> list[int]:
    return [node.lineno for node in ast.walk(func) if isinstance(node, ast.If) and _has_assert_in_stmts(node.body) and not _has_assert_in_stmts(node.orelse)]


def _classify_assertions(func: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple[int, int, int]:
    total, weak, mock_a = 0, 0, 0
    for node in ast.walk(func):
        if isinstance(node, ast.Assert):
            total += 1
            if _is_mock_assert_expr(node.test):
                mock_a += 1
            elif _is_weak_assert(node):
                weak += 1
        elif isinstance(node, ast.Call):
            name = callee_name(node.func)
            if name in MOCK_ASSERT_METHODS:
                total += 1
                mock_a += 1
            elif name in WEAK_UNITTEST_ASSERTS:
                total += 1
                weak += 1
            elif name.startswith(("assert", "expect")) or name in ERROR_CALL_NAMES:
                total += 1
    return total, weak, mock_a


def _audit_decorators(rel_path: str, func: ast.FunctionDef | ast.AsyncFunctionDef, findings: list[Finding]) -> int:
    mocks = 0
    for dec in func.decorator_list:
        if _is_mock_setup(dec):
            mocks += 1
        if isinstance(dec, ast.Attribute) and dec.attr == "skip":
            findings.append(Finding(rel_path, dec.lineno, "python", "unreasoned-skip", f"{func.name} has @skip without reason"))
        elif isinstance(dec, ast.Call) and _is_unreasoned_skip_call(dec):
            findings.append(Finding(rel_path, dec.lineno, "python", "unreasoned-skip", f"{func.name} has skip decorator without reason"))
    return mocks


def _audit_body_node(rel_path: str, node: ast.AST, findings: list[Finding]) -> tuple[int, bool]:
    if isinstance(node, ast.Call):
        mocks = int(_is_mock_setup(node))
        if target := _internal_mock_target(node):
            findings.append(Finding(rel_path, node.lineno, "python", "internal-mock", f"mocks private target {target!r}"))
        if _is_broad_raises(node):
            findings.append(Finding(rel_path, node.lineno, "python", "broad-exception-check", f"broad exception check ({ast.unparse(node)}) without match="))
        if _is_unreasoned_skip_call(node):
            findings.append(Finding(rel_path, node.lineno, "python", "unreasoned-skip", "skip call without reason"))
        return mocks, callee_name(node.func) in ERROR_CALL_NAMES
    if isinstance(node, ast.ExceptHandler) and (node.type is None or (isinstance(node.type, ast.Name) and node.type.id in BROAD_EXC_NAMES)):
        findings.append(Finding(rel_path, node.lineno, "python", "broad-exception-check", "broad except handler in test"))
    return 0, False


def _audit_python_func(rel_path: str, func: ast.FunctionDef | ast.AsyncFunctionDef, findings: list[Finding]) -> tuple[int, int, bool]:
    total_a, weak_a, mock_a = _classify_assertions(func)
    if total_a > 0 and mock_a == total_a:
        findings.append(Finding(rel_path, func.lineno, "python", "mock-only-assertion", f"{func.name} asserts only mock interactions"))
    elif total_a > 0 and weak_a == total_a:
        findings.append(Finding(rel_path, func.lineno, "python", "weak-assertion-only", f"{func.name} has only existence/type/truthiness assertions"))
    mocks = _audit_decorators(rel_path, func, findings)
    has_err = bool(ERROR_WORD_RE.search(func.name))
    for node in ast.walk(func):
        add_m, is_err = _audit_body_node(rel_path, node, findings)
        mocks += add_m
        has_err = has_err or is_err
    if mocks >= 3:
        findings.append(Finding(rel_path, func.lineno, "python", "over-mocked", f"{func.name} creates {mocks} mocks (>= 3)"))
    findings.extend(Finding(rel_path, ln, "python", "conditional-assertion", f"assertion inside conditional branch in {func.name}") for ln in _conditional_assert_lines(func))
    return total_a, mocks, has_err


def audit_python_quality(rel_path: str, text: str, *, is_helper: bool = False) -> tuple[list[Finding], FileMetrics]:
    lines = text.splitlines()
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError:
        return [], FileMetrics(rel_path, "python", is_helper, len(lines), 0, 0, 0, 0, 0, 0, 0)
    findings: list[Finding] = []
    tests = iter_python_tests(tree)
    total_a, total_mocks, error_tests = 0, 0, 0
    for func in tests:
        fa, fm, has_err = _audit_python_func(rel_path, func, findings)
        total_a += fa
        total_mocks += fm
        error_tests += int(has_err)
    if not is_helper and len(tests) >= 5 and error_tests == 0:
        findings.append(Finding(rel_path, 1, "python", "happy-path-only", f"{len(tests)} tests with 0 error/negative path checks"))
    mod_aliases, direct_names = collect_sleep_bindings(tree)
    sleeps = sum(1 for n in ast.walk(tree) if isinstance(n, ast.Call) and is_real_sleep_call(n, mod_aliases, direct_names))
    subprocs = sum(1 for n in ast.walk(tree) if isinstance(n, ast.Call) and callee_name(n.func) in SUBPROCESS_NAMES and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id in {"subprocess", "os"})
    return findings, FileMetrics(rel_path, "python", is_helper, len(lines), len(tests), total_a, total_mocks, subprocs, sleeps, error_tests, len(findings))


def audit_non_python_quality(rel_path: str, lang: str, text: str) -> tuple[list[Finding], FileMetrics]:
    lines = text.splitlines()
    findings: list[Finding] = []
    clean = strip_c_comments(text) if lang in {"ts", "rust"} else lines
    for line_no, line in enumerate(clean, start=1):
        if lang == "ts" and TS_SKIP_RE.search(line):
            findings.append(Finding(rel_path, line_no, lang, "unreasoned-skip", "skipped test without reason"))
        elif lang == "rust" and RUST_IGNORE_RE.search(line):
            findings.append(Finding(rel_path, line_no, lang, "unreasoned-skip", "#[ignore] without reason"))
    joined = "\n".join(clean)
    test_re = r"\b(?:it|test|Deno\.test)\s*\(" if lang == "ts" else (r"#\[\s*(?:[\w:]+::)?test\b" if lang == "rust" else r"^\s*(?:@test\b|(?:function\s+)?test_\w+)")
    test_count = len(re.findall(test_re, joined, re.MULTILINE))
    err_checks = len(re.findall(r"\b(?:toThrow|rejects|should_panic|expect_err|is_err|status.*-ne\s*0|returncode)\b", joined))
    if test_count >= 5 and err_checks == 0 and not ERROR_WORD_RE.search(joined):
        findings.append(Finding(rel_path, 1, lang, "happy-path-only", f"{test_count} tests with 0 error/negative path checks"))
    return findings, FileMetrics(rel_path, lang, False, len(lines), test_count, 0, 0, 0, 0, err_checks, len(findings))
