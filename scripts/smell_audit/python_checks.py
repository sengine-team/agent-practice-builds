"""Find test smells in Python source."""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from .python_tautology import callee_name, is_tautological_assert, is_tautological_call
from .source_text import Finding

if TYPE_CHECKING:
    from .source_text import AuditConfig

FuncNode = ast.FunctionDef | ast.AsyncFunctionDef
REAL_SLEEP_MODULES = frozenset({"time", "asyncio", "trio", "anyio", "gevent", "curio"})
DIRECT_ASSERT_NAMES = frozenset({"fail", "raises", "warns", "deprecated_call"})


def iter_python_tests(tree: ast.Module) -> list[FuncNode]:
    """Collect module-level and class-body test_ functions (excluding nested closures)."""
    found: list[FuncNode] = []
    stack: list[list[ast.stmt]] = [tree.body]
    while stack:
        for stmt in stack.pop():
            if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.name.startswith("test_"):
                found.append(stmt)
            elif isinstance(stmt, ast.ClassDef):
                stack.append(stmt.body)
    return found


def collect_sleep_bindings(tree: ast.Module) -> tuple[set[str], set[str]]:
    mod_aliases = set(REAL_SLEEP_MODULES)
    direct_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            mod_aliases.update(a.asname or a.name for a in node.names if a.name in REAL_SLEEP_MODULES)
        elif isinstance(node, ast.ImportFrom) and node.module in REAL_SLEEP_MODULES:
            direct_names.update(a.asname or "sleep" for a in node.names if a.name == "sleep")
    return mod_aliases, direct_names


def is_real_sleep_call(node: ast.Call, mod_aliases: set[str], direct_names: set[str]) -> bool:
    if isinstance(node.func, ast.Name):
        return node.func.id in direct_names
    return isinstance(node.func, ast.Attribute) and node.func.attr == "sleep" and isinstance(node.func.value, ast.Name) and node.func.value.id in mod_aliases


def _func_asserts_and_calls(fn: FuncNode, local_names: set[str]) -> tuple[bool, set[str]]:
    has_a = False
    calls: set[str] = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Assert):
            has_a = True
        elif isinstance(node, ast.Call):
            name = callee_name(node.func)
            if name in local_names:
                calls.add(name)
            elif name.startswith(("assert", "_assert", "expect")) or name in DIRECT_ASSERT_NAMES:
                has_a = True
    return has_a, calls


def _module_funcs(tree: ast.Module) -> list[FuncNode]:
    funcs: list[FuncNode] = []
    for stmt in tree.body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs.append(stmt)
        elif isinstance(stmt, ast.ClassDef):
            funcs.extend(m for m in stmt.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)))
    return funcs


def _propagate_asserts(edges: dict[int, set[str]], by_name: dict[str, list[int]], asserting: set[int]) -> set[int]:
    while added := {fid for fid, calls in edges.items() if fid not in asserting and any(cid in asserting for c in calls for cid in by_name.get(c, ()))}:
        asserting.update(added)
    return asserting


def _resolve_asserting_funcs(tree: ast.Module) -> set[int]:
    funcs = _module_funcs(tree)
    by_name: dict[str, list[int]] = {}
    for fn in funcs:
        by_name.setdefault(fn.name, []).append(id(fn))
    local_names = set(by_name)
    asserting: set[int] = set()
    edges: dict[int, set[str]] = {}
    for fn in funcs:
        has_a, calls = _func_asserts_and_calls(fn, local_names)
        edges[id(fn)] = calls
        if has_a:
            asserting.add(id(fn))
    return _propagate_asserts(edges, by_name, asserting)


def _audit_python_nodes(rel_path: str, tree: ast.Module) -> list[Finding]:
    findings: list[Finding] = []
    mod_aliases, direct_names = collect_sleep_bindings(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert) and (reason := is_tautological_assert(node)):
            findings.append(Finding(rel_path, node.lineno, "python", "tautological-assertion", reason))
        elif isinstance(node, ast.Call):
            if is_real_sleep_call(node, mod_aliases, direct_names):
                findings.append(Finding(rel_path, node.lineno, "python", "sleep-flakiness", f"sleep call ({ast.unparse(node)})"))
            if taut := is_tautological_call(node):
                findings.append(Finding(rel_path, node.lineno, "python", "tautological-assertion", taut))
    return findings


def audit_python(rel_path: str, text: str, config: AuditConfig) -> list[Finding]:
    lines = text.splitlines()
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError as exc:
        return [Finding(rel_path, exc.lineno or 1, "python", "parse-error", f"syntax error: {exc.msg}")]
    findings: list[Finding] = []
    test_funcs = iter_python_tests(tree)
    if len(lines) > config.max_lines or len(test_funcs) > config.max_tests:
        findings.append(Finding(rel_path, 1, "python", "monolithic-file", f"{len(lines)} lines, {len(test_funcs)} tests (limits: {config.max_lines} lines, {config.max_tests} tests)"))
    asserting = _resolve_asserting_funcs(tree)
    findings.extend(Finding(rel_path, func.lineno, "python", "assertionless-test", f"{func.name} contains no assertion") for func in test_funcs if id(func) not in asserting)
    findings.extend(_audit_python_nodes(rel_path, tree))
    return findings
