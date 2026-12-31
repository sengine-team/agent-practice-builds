"""Speed-hazard and parallel-safety smells for audit-profile static test audits."""

from __future__ import annotations

import ast
import re

from .python_tautology import callee_name
from .source_text import Finding, strip_bash_comment, strip_c_comments

SUBPROCESS_FUNCS = frozenset({"run", "Popen", "check_output", "check_call", "call", "system"})
EXPENSIVE_FIXTURE_CALLS = frozenset({"run", "Popen", "check_output", "check_call", "copytree", "connect"})
GIT_INIT_RE = re.compile(r"\bgit\s+init\b")
TS_SUBPROC_RE = re.compile(r"\b(?:execFileSync|execSync|spawnSync|spawn|execFile)\s*\(")
RUST_SUBPROC_RE = re.compile(r"\bCommand::new\s*\(")
TMP_HARDCODED_RE = re.compile(r"^/tmp/[A-Za-z0-9._/-]+")


def _is_subprocess_call(node: ast.Call) -> bool:
    name = callee_name(node.func)
    if name not in SUBPROCESS_FUNCS:
        return False
    return isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id in {"subprocess", "os"}


def _is_git_init_call(node: ast.Call) -> bool:
    if not _is_subprocess_call(node) or not node.args:
        return False
    arg0 = node.args[0]
    if isinstance(arg0, ast.Constant) and isinstance(arg0.value, str):
        return bool(GIT_INIT_RE.search(arg0.value))
    if isinstance(arg0, (ast.List, ast.Tuple)) and len(arg0.elts) >= 2:
        vals = [e.value for e in arg0.elts[:3] if isinstance(e, ast.Constant) and isinstance(e.value, str)]
        return len(vals) >= 2 and vals[0] == "git" and "init" in vals[1:]
    return False


def _is_function_scoped_fixture(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in func.decorator_list:
        if isinstance(dec, ast.Attribute) and dec.attr == "fixture":
            return True
        if isinstance(dec, ast.Name) and dec.id == "fixture":
            return True
        if isinstance(dec, ast.Call) and callee_name(dec.func) == "fixture":
            scope = next((kw.value.value for kw in dec.keywords if kw.arg == "scope" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str)), "function")
            if scope == "function":
                return True
    return False


def _fixture_is_expensive(func: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for node in ast.walk(func):
        if isinstance(node, ast.Call):
            if _is_subprocess_call(node) or _is_git_init_call(node) or callee_name(node.func) in EXPENSIVE_FIXTURE_CALLS:
                return True
            if callee_name(node.func) == "range" and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, int) and node.args[0].value >= 100:
                return True
    return False


def _is_environ_subscript(target: ast.expr) -> bool:
    if not isinstance(target, ast.Subscript):
        return False
    val = target.value
    return isinstance(val, ast.Attribute) and val.attr == "environ" and isinstance(val.value, ast.Name) and val.value.id == "os"


def _check_parallel_node(rel_path: str, node: ast.AST) -> Finding | None:
    if isinstance(node, ast.Assign) and any(_is_environ_subscript(t) for t in node.targets):
        return Finding(rel_path, node.lineno, "python", "parallel-blocker", "direct os.environ mutation blocks parallel execution")
    if isinstance(node, ast.Delete) and any(_is_environ_subscript(t) for t in node.targets):
        return Finding(rel_path, node.lineno, "python", "parallel-blocker", "direct os.environ deletion blocks parallel execution")
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "chdir" and isinstance(node.func.value, ast.Name) and node.func.value.id == "os":
        return Finding(rel_path, node.lineno, "python", "parallel-blocker", "os.chdir mutates process cwd and blocks parallel execution")
    if isinstance(node, ast.Constant) and isinstance(node.value, str) and TMP_HARDCODED_RE.match(node.value):
        return Finding(rel_path, node.lineno, "python", "parallel-blocker", f"hardcoded temp path {node.value!r} risks parallel collisions")
    return None


def _parallel_blocker_findings(rel_path: str, tree: ast.Module) -> list[Finding]:
    return [f for node in ast.walk(tree) if (f := _check_parallel_node(rel_path, node)) is not None]


def audit_python_speed(rel_path: str, text: str) -> list[Finding]:
    try:
        tree = ast.parse(text, filename=rel_path)
    except SyntaxError:
        return []
    findings: list[Finding] = []
    subproc_lines: list[int] = []
    git_init_lines: list[int] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if _is_subprocess_call(node):
                subproc_lines.append(node.lineno)
            if _is_git_init_call(node):
                git_init_lines.append(node.lineno)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_function_scoped_fixture(node) and _fixture_is_expensive(node):
            findings.append(Finding(rel_path, node.lineno, "python", "fixture-scope-waste", f"function-scoped fixture {node.name} runs expensive setup"))
    if len(subproc_lines) >= 5:
        findings.append(Finding(rel_path, subproc_lines[0], "python", "subprocess-spam", f"{len(subproc_lines)} subprocess calls in one file (>= 5)"))
    if len(git_init_lines) >= 3:
        findings.append(Finding(rel_path, git_init_lines[0], "python", "git-init-spam", f"{len(git_init_lines)} git init calls in one file (>= 3)"))
    findings.extend(_parallel_blocker_findings(rel_path, tree))
    return findings


def audit_non_python_speed(rel_path: str, lang: str, text: str) -> list[Finding]:
    clean = [strip_bash_comment(line) for line in text.splitlines()] if lang == "bash" else strip_c_comments(text)
    findings: list[Finding] = []
    git_lines = [i for i, line in enumerate(clean, 1) if GIT_INIT_RE.search(line)]
    if len(git_lines) >= 3:
        findings.append(Finding(rel_path, git_lines[0], lang, "git-init-spam", f"{len(git_lines)} git init calls in one file (>= 3)"))
    subproc_re = TS_SUBPROC_RE if lang == "ts" else (RUST_SUBPROC_RE if lang == "rust" else None)
    if subproc_re is not None:
        sp_lines = [i for i, line in enumerate(clean, 1) if subproc_re.search(line)]
        if len(sp_lines) >= 5:
            findings.append(Finding(rel_path, sp_lines[0], lang, "subprocess-spam", f"{len(sp_lines)} subprocess calls in one file (>= 5)"))
    for line_no, line in enumerate(clean, 1):
        if re.search(r"['\"]/tmp/[A-Za-z0-9._/-]+", line):
            findings.append(Finding(rel_path, line_no, lang, "parallel-blocker", "hardcoded /tmp/... path risks parallel collisions"))
    return findings
