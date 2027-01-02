"""Usefulness smells and per-file metrics for audit-profile static test audits."""

from __future__ import annotations

import ast
import dataclasses
import re

from .python_checks import collect_sleep_bindings, is_real_sleep_call, iter_python_tests
from .python_tautology import callee_name
from .rust_checks import RUST_SLEEP_RE
from .script_checks import BASH_SLEEP_RE, TS_SLEEP_RE
from .source_text import Finding, strip_bash_comment, strip_c_comments

MOCK_FACTORIES = frozenset({"Mock", "MagicMock", "AsyncMock", "create_autospec", "patch", "setattr"})
MOCK_ASSERT_METHODS = frozenset({"assert_called", "assert_called_once", "assert_called_with", "assert_called_once_with", "assert_any_call", "assert_has_calls", "assert_not_called"})
MOCK_ATTR_NAMES = frozenset({"called", "call_count", "call_args", "call_args_list"})
WEAK_UNITTEST_ASSERTS = frozenset({"assertIsNotNone", "assertIsInstance", "assertTrue", "assertFalse"})
BROAD_EXC_NAMES = frozenset({"Exception", "BaseException"})
ERROR_CALL_NAMES = frozenset({"raises", "assertRaises", "assertRaisesRegex", "warns"})
ERROR_WORD_RE = re.compile(r"(?:^|[^a-zA-Z])(?:error|invalid|bad|fail(?:ed|ure|ing)?|reject(?:ed|ing)?|deny|denied|missing|corrupt(?:ed)?|timeout|refuse[ds]?|empty|unreadable|broken|boom|unavailable)s?(?:$|[^a-zA-Z])", re.IGNORECASE)
EXIT_CODE_NAMES = frozenset({"returncode", "exit_code"})
OK_FLAG_NAMES = frozenset({"ok", "success", "valid"})
_NON_PY_SLEEP = {"bash": BASH_SLEEP_RE, "ts": TS_SLEEP_RE, "rust": RUST_SLEEP_RE}
_NON_PY_SKIP = {"ts": (re.compile(r"\b(?:it|test|describe)\.skip\s*\("), "skipped test without reason"), "rust": (re.compile(r"#\[\s*ignore\s*\]"), "#[ignore] without reason")}
_NON_PY_TEST = {"ts": r"(?:(?<![\w.$])(?:it|test)|\bDeno\.test)(?:\.(?:only|skip|concurrent|fail|serial))?(?:\.each)?\s*\(", "rust": r"#\[\s*(?:[\w:]+::)?test\b", "bash": r"^\s*(?:@test\b|(?:function\s+)?test_\w+)"}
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
    if isinstance(test, ast.Compare) and len(test.ops) == 1 and isinstance(test.ops[0], ast.IsNot):
        return isinstance(test.comparators[0], ast.Constant) and test.comparators[0].value is None
    return isinstance(test, ast.Call) and callee_name(test.func) == "isinstance"


def _is_mock_assert_expr(node: ast.expr) -> bool:
    return any(isinstance(sub, ast.Attribute) and sub.attr in MOCK_ATTR_NAMES for sub in ast.walk(node))


def _is_mock_setup(node: ast.expr) -> bool:
    return isinstance(node, ast.Call) and (callee_name(node.func) in MOCK_FACTORIES or (isinstance(node.func, ast.Attribute) and node.func.attr in {"object", "dict", "multiple"} and callee_name(node.func.value) == "patch"))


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
    return any(isinstance(n, ast.Assert) or (isinstance(n, ast.Call) and (callee_name(n.func).startswith(("assert", "expect")) or callee_name(n.func) in {"fail", "skipTest"})) for s in stmts for n in ast.walk(s))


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


def _mentions_name(node: ast.AST, names: frozenset[str]) -> bool:
    return any((isinstance(n, ast.Name) and n.id in names) or (isinstance(n, ast.Attribute) and n.attr in names) for n in ast.walk(node))


def _is_nonzero_int(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and type(node.value) is int and node.value != 0


def _is_empty_or_none(node: ast.AST) -> bool:
    return (isinstance(node, ast.Constant) and node.value in {None, ""}) or (isinstance(node, (ast.List, ast.Tuple, ast.Set)) and not node.elts) or (isinstance(node, ast.Dict) and not node.keys)


def _is_false_flag(node: ast.AST) -> bool:
    if isinstance(node, ast.keyword):
        return node.arg in OK_FLAG_NAMES and isinstance(node.value, ast.Constant) and node.value.value is False
    return isinstance(node, ast.Dict) and any(isinstance(k, ast.Constant) and k.value in OK_FLAG_NAMES and isinstance(v, ast.Constant) and v.value is False for k, v in zip(node.keys, node.values, strict=False))


def _has_error_token(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        if (isinstance(sub, ast.Constant) and isinstance(sub.value, str) and ERROR_WORD_RE.search(sub.value)) or (isinstance(sub, (ast.Name, ast.Attribute)) and ERROR_WORD_RE.search(sub.id if isinstance(sub, ast.Name) else sub.attr)) or _is_false_flag(sub):
            return True
    return False


def _is_nonzero_exit_compare(op: ast.cmpop, left: ast.expr, comp: ast.expr) -> bool:
    if isinstance(op, (ast.NotEq, ast.Gt)) or (isinstance(op, ast.In) and isinstance(comp, (ast.Tuple, ast.List, ast.Set)) and any(_is_nonzero_int(e) for e in comp.elts)):
        return True
    return isinstance(op, (ast.Eq, ast.GtE)) and (_is_nonzero_int(comp) or _is_nonzero_int(left))


def _is_negative_compare(node: ast.Compare) -> bool:
    if len(node.ops) != 1:
        return _has_error_token(node)
    op, comp = node.ops[0], node.comparators[0]
    if _mentions_name(node.left, EXIT_CODE_NAMES) or _mentions_name(comp, EXIT_CODE_NAMES):
        return _is_nonzero_exit_compare(op, node.left, comp)
    if isinstance(op, (ast.Eq, ast.Is)) and any(isinstance(side, ast.Constant) and side.value is False for side in (node.left, comp)):
        return True
    return not (isinstance(op, (ast.Is, ast.Eq)) and _is_empty_or_none(comp)) and _has_error_token(node)


def _is_negative_exit_call(name: str, args: list[ast.expr]) -> bool:
    return name in {"assertNotEqual", "assertGreater", "assertGreaterEqual"} or (name == "assertEqual" and any(_is_nonzero_int(arg) for arg in args))


def _is_negative_assert_call(node: ast.Call) -> bool:
    name = callee_name(node.func)
    if name in ERROR_CALL_NAMES or name == "assertFalse":
        return True
    if not name.startswith(("assert", "expect")) or name == "assertIsNone":
        return False
    args = node.args[:2]
    if any(_mentions_name(arg, EXIT_CODE_NAMES) for arg in args):
        return _is_negative_exit_call(name, args)
    if name in {"assertEqual", "assertIs"} and any(isinstance(arg, ast.Constant) and arg.value is False for arg in args):
        return True
    return not (name == "assertEqual" and len(args) == 2 and _is_empty_or_none(args[1])) and any(_has_error_token(arg) for arg in args)


def _is_negative_assert(node: ast.Assert) -> bool:
    t = node.test
    return (isinstance(t, ast.UnaryOp) and isinstance(t.op, ast.Not)) or (_is_negative_compare(t) if isinstance(t, ast.Compare) else (_has_error_token(t) or _mentions_name(t, EXIT_CODE_NAMES)))


def _audit_body_node(rel_path: str, node: ast.AST, findings: list[Finding]) -> tuple[int, bool]:
    if isinstance(node, ast.Call):
        mocks = int(_is_mock_setup(node))
        if target := _internal_mock_target(node):
            findings.append(Finding(rel_path, node.lineno, "python", "internal-mock", f"mocks private target {target!r}"))
        if _is_broad_raises(node):
            findings.append(Finding(rel_path, node.lineno, "python", "broad-exception-check", f"broad exception check ({ast.unparse(node)}) without match="))
        if _is_unreasoned_skip_call(node):
            findings.append(Finding(rel_path, node.lineno, "python", "unreasoned-skip", "skip call without reason"))
        has_false_ok = any(kw.arg in OK_FLAG_NAMES and isinstance(kw.value, ast.Constant) and kw.value.value is False for kw in node.keywords)
        return mocks, _is_negative_assert_call(node) or has_false_ok
    if isinstance(node, ast.Assert):
        return 0, _is_negative_assert(node)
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
    clean = [strip_bash_comment(line) for line in lines] if lang == "bash" else strip_c_comments(text)
    sleeps = sum(1 for line in clean if _NON_PY_SLEEP[lang].search(line))
    skip_spec = _NON_PY_SKIP.get(lang)
    findings = [Finding(rel_path, i, lang, "unreasoned-skip", skip_spec[1]) for i, line in enumerate(clean, 1) if skip_spec and skip_spec[0].search(line)]
    joined = "\n".join(clean)
    test_count = len(re.findall(_NON_PY_TEST[lang], joined, re.MULTILINE))
    err_checks = len(re.findall(r"\b(?:toThrow|rejects|should_panic|expect_err|is_err|status.*-ne\s*0|returncode|exit_code)\b", joined))
    if test_count >= 5 and err_checks == 0 and not ERROR_WORD_RE.search(joined):
        findings.append(Finding(rel_path, 1, lang, "happy-path-only", f"{test_count} tests with 0 error/negative path checks"))
    return findings, FileMetrics(rel_path, lang, False, len(lines), test_count, 0, 0, 0, sleeps, err_checks, len(findings))
