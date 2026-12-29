"""Find test smells in Python source."""

from __future__ import annotations

import ast
from typing import TYPE_CHECKING

from .python_tautology import callee_name, is_tautological_assert, is_tautological_call
from .source_text import Finding

if TYPE_CHECKING:

    from .source_text import AuditConfig


def _python_func_has_assertion(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for node in ast.walk(func):
        if isinstance(node, ast.Assert):
            return True
        if isinstance(node, ast.Call):
            name = callee_name(node.func)
            if name.startswith(("assert", "expect")) or name in {"fail", "raises", "warns", "deprecated_call"}:
                return True
    return False


def _audit_python_nodes(rel_path: str, tree: ast.AST) -> list[Finding]:
    findings: list[Finding] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            reason = is_tautological_assert(node)
            if reason:
                findings.append(Finding(rel_path, node.lineno, "python", "tautological-assertion", reason))
        elif isinstance(node, ast.Call):
            if callee_name(node.func) == "sleep":
                findings.append(Finding(rel_path, node.lineno, "python", "sleep-flakiness", f"sleep call ({ast.unparse(node)})"))
            taut = is_tautological_call(node)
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
