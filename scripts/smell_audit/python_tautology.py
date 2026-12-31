"""Recognise Python assertions that can never fail."""

from __future__ import annotations

import ast
import operator
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

_CMP_OPS: dict[type[ast.cmpop], Callable[[object, object], bool]] = {ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Is: operator.is_, ast.IsNot: operator.is_not}
_ORD_SIGN: dict[type[ast.cmpop], Callable[[int], bool]] = {ast.Lt: lambda s: s < 0, ast.LtE: lambda s: s <= 0, ast.Gt: lambda s: s > 0, ast.GtE: lambda s: s >= 0}


def is_pure_expr(node: ast.expr) -> bool:
    return not any(isinstance(sub, (ast.Call, ast.Yield, ast.YieldFrom, ast.Await, ast.NamedExpr)) for sub in ast.walk(node))


def _eval_cmp(op: ast.cmpop, left: object, right: object) -> tuple[bool, bool]:
    if type(op) in _CMP_OPS:
        return True, _CMP_OPS[type(op)](left, right)
    fn = _ORD_SIGN.get(type(op))
    if fn is not None and isinstance(left, str) and isinstance(right, str):
        return True, fn((left > right) - (left < right))
    if fn is not None and isinstance(left, (int, float)) and isinstance(right, (int, float)):
        return True, fn((left > right) - (left < right))
    return False, False


def _const_value(node: ast.expr) -> tuple[bool, object]:
    if isinstance(node, ast.Constant):
        return True, node.value
    if isinstance(node, ast.UnaryOp):
        ok, val = _const_value(node.operand)
        if ok and isinstance(node.op, ast.Not):
            return True, not bool(val)
        if ok and isinstance(node.op, ast.USub) and isinstance(val, (int, float)) and not isinstance(val, bool):
            return True, -val
    if isinstance(node, ast.Compare) and len(node.ops) == 1 and len(node.comparators) == 1:
        ok_l, left = _const_value(node.left)
        ok_r, right = _const_value(node.comparators[0])
        if ok_l and ok_r:
            return _eval_cmp(node.ops[0], left, right)
    return False, None


def _is_const_bool(node: ast.expr, expected: bool) -> bool:
    ok, val = _const_value(node)
    return ok and bool(val) is expected


def callee_name(func: ast.expr) -> str:
    return func.attr if isinstance(func, ast.Attribute) else (func.id if isinstance(func, ast.Name) else "")


def _tautological_compare(test: ast.Compare) -> str | None:
    if len(test.ops) != 1 or len(test.comparators) != 1:
        return None
    op, left, right = test.ops[0], test.left, test.comparators[0]
    if isinstance(op, (ast.Eq, ast.Is, ast.LtE, ast.GtE)) and is_pure_expr(left) and ast.dump(left) == ast.dump(right):
        return f"self-comparison ({ast.unparse(test)})"
    if isinstance(op, ast.GtE) and isinstance(left, ast.Call) and callee_name(left.func) == "len" and isinstance(right, ast.Constant) and right.value == 0:
        return "len(...) >= 0 is always true"
    return None


def is_tautological_assert(node: ast.Assert) -> str | None:
    test = node.test
    if _is_const_bool(test, True):
        return f"constant truthy assertion ({ast.unparse(test)})"
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or) and any(_is_const_bool(v, True) for v in test.values):
        return f"always-true boolean 'or' ({ast.unparse(test)})"
    if isinstance(test, ast.Compare):
        return _tautological_compare(test)
    if isinstance(test, ast.Call) and callee_name(test.func) == "isinstance" and len(test.args) == 2 and isinstance(test.args[1], ast.Name) and test.args[1].id == "object":
        return "isinstance(..., object) is always true"
    return None


def is_tautological_call(node: ast.Call) -> str | None:
    name = callee_name(node.func)
    if name == "assertTrue" and node.args and _is_const_bool(node.args[0], True):
        return f"{name}({ast.unparse(node.args[0])}) is always true"
    if name == "assertFalse" and node.args and _is_const_bool(node.args[0], False):
        return f"{name}({ast.unparse(node.args[0])}) is always true"
    if name in {"assertEqual", "assertIs"} and len(node.args) >= 2 and is_pure_expr(node.args[0]) and ast.dump(node.args[0]) == ast.dump(node.args[1]):
        return f"{name} compares identical expressions"
    return None
