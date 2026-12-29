"""Recognise Python assertions that can never fail."""

from __future__ import annotations

import ast


def _is_truthy_constant(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and bool(node.value) is True


def _is_falsy_constant(node: ast.expr) -> bool:
    return isinstance(node, ast.Constant) and bool(node.value) is False


def callee_name(func: ast.expr) -> str:
    if isinstance(func, ast.Attribute):
        return func.attr
    return func.id if isinstance(func, ast.Name) else ""


def _tautological_compare(test: ast.Compare) -> str | None:
    if len(test.ops) != 1 or len(test.comparators) != 1:
        return None
    op, left, right = test.ops[0], test.left, test.comparators[0]
    if isinstance(op, (ast.Eq, ast.Is, ast.LtE, ast.GtE)) and ast.dump(left) == ast.dump(right):
        return f"self-comparison ({ast.unparse(test)})"
    if isinstance(op, ast.GtE) and isinstance(left, ast.Call) and callee_name(left.func) == "len" and isinstance(right, ast.Constant) and right.value == 0:
        return "len(...) >= 0 is always true"
    return None


def is_tautological_assert(node: ast.Assert) -> str | None:
    test = node.test
    if _is_truthy_constant(test):
        return f"constant truthy assertion ({ast.unparse(test)})"
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or) and any(_is_truthy_constant(v) for v in test.values):
        return f"always-true boolean 'or' ({ast.unparse(test)})"
    if isinstance(test, ast.Compare):
        return _tautological_compare(test)
    if isinstance(test, ast.Call) and callee_name(test.func) == "isinstance" and len(test.args) == 2 and isinstance(test.args[1], ast.Name) and test.args[1].id == "object":
        return "isinstance(..., object) is always true"
    return None


def is_tautological_call(node: ast.Call) -> str | None:
    name = callee_name(node.func)
    if name == "assertTrue" and node.args and _is_truthy_constant(node.args[0]):
        return f"{name}({ast.unparse(node.args[0])}) is always true"
    if name == "assertFalse" and node.args and _is_falsy_constant(node.args[0]):
        return f"{name}({ast.unparse(node.args[0])}) is always true"
    if name in {"assertEqual", "assertIs"} and len(node.args) >= 2 and ast.dump(node.args[0]) == ast.dump(node.args[1]):
        return f"{name} compares identical expressions"
    return None
