"""Unified cross-suite sidecar resolution for Agent Practice Builds."""

from __future__ import annotations

import importlib
import os
import shlex
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from typing import Literal

    SidecarSource = Literal["flag", "env", "git-pointer", "sidecar-toml", "agent-ops-config"]
    TomlScalar = str | tuple[str, ...]
    TomlMap = dict[str, TomlScalar]

JUSTFILE_NAMES = ("justfile", "Justfile", ".justfile")
SIDECAR_ENV = "AGENT_PRACTICE_SIDECAR"
POINTER_REL = Path("info") / "agent-practice-sidecar"
SIDECAR_TOML = "sidecar.toml"


class SidecarError(Exception):
    """Raised when a configured sidecar path or APP_ROOT is invalid or unreadable."""


@dataclass(frozen=True, slots=True)
class SidecarContext:
    """Resolved sidecar directory paired with its upstream APP_ROOT."""

    sidecar_root: Path
    app_root: Path
    source: SidecarSource
    test_paths: tuple[str, ...] = ()


def _strip_toml_comment(line: str) -> str:
    quote = ""
    escaped = False
    for idx, ch in enumerate(line):
        if quote == '"':
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                quote = ""
        elif quote == "'":
            if ch == "'":
                quote = ""
        elif ch in {'"', "'"}:
            quote = ch
        elif ch == "#":
            return line[:idx]
    return line


def _unescape_double(raw: str, source: Path) -> str:
    out: list[str] = []
    idx = 0
    escapes = {"\\": "\\", '"': '"', "n": "\n", "r": "\r", "t": "\t"}
    while idx < len(raw):
        ch = raw[idx]
        if ch == "\\":
            if idx + 1 >= len(raw) or raw[idx + 1] not in escapes:
                raise SidecarError(f"invalid escape in {source}")
            out.append(escapes[raw[idx + 1]])
            idx += 2
        else:
            out.append(ch)
            idx += 1
    return "".join(out)


def _parse_toml_string(raw: str, source: Path) -> str:
    text = raw.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return _unescape_double(text[1:-1], source)
    if len(text) >= 2 and text[0] == "'" and text[-1] == "'":
        return text[1:-1]
    raise SidecarError(f"expected quoted string in {source}: {text!r}")


def _split_array_items(inner: str) -> list[str]:
    items: list[str] = []
    buf: list[str] = []
    quote = ""
    escaped = False
    for ch in inner:
        if quote == '"':
            buf.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                quote = ""
        elif quote == "'":
            buf.append(ch)
            if ch == "'":
                quote = ""
        elif ch in {'"', "'"}:
            quote = ch
            buf.append(ch)
        elif ch == ",":
            token = "".join(buf).strip()
            if token:
                items.append(token)
            buf = []
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        items.append(tail)
    return items


def _parse_toml_value(raw: str, source: Path) -> str | tuple[str, ...]:
    text = raw.strip()
    if text.startswith("[") and text.endswith("]"):
        inner = text[1:-1].strip()
        if not inner:
            return ()
        return tuple(_parse_toml_string(item, source) for item in _split_array_items(inner))
    return _parse_toml_string(text, source)


def _normalize_toml_value(value: object) -> TomlScalar | None:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        raw_items = cast("list[object]", value)
        strings: list[str] = []
        for item in raw_items:
            if not isinstance(item, str):
                return None
            strings.append(item)
        return tuple(strings)
    return None


def _flatten_tomllib(data: dict[object, object], prefix: str, top: TomlMap, tables: dict[str, TomlMap]) -> None:
    target = top if not prefix else tables.setdefault(prefix, {})
    for key, value in data.items():
        if not isinstance(key, str):
            continue
        if isinstance(value, dict):
            sub_prefix = f"{prefix}.{key}" if prefix else key
            _flatten_tomllib(cast("dict[object, object]", value), sub_prefix, top, tables)
        elif (norm := _normalize_toml_value(value)) is not None:
            target[key] = norm


def _parse_with_tomllib(text: str, source: Path) -> tuple[TomlMap, dict[str, TomlMap]] | None:
    try:
        tomllib_mod = importlib.import_module("tomllib")
    except ModuleNotFoundError:
        return None
    loads = getattr(tomllib_mod, "loads", None)
    if not callable(loads):
        return None
    try:
        raw: object = loads(text)
    except Exception as exc:
        raise SidecarError(f"invalid TOML in {source}: {exc}") from exc
    if not isinstance(raw, dict):
        raise SidecarError(f"invalid TOML root in {source}")
    top: TomlMap = {}
    tables: dict[str, TomlMap] = {}
    _flatten_tomllib(cast("dict[object, object]", raw), "", top, tables)
    return top, tables


def _join_logical_lines(text: str) -> list[str]:
    joined: list[str] = []
    pending = ""
    bracket_depth = 0
    for raw_line in text.splitlines():
        line = _strip_toml_comment(raw_line).strip()
        if not line:
            continue
        pending = f"{pending} {line}" if bracket_depth > 0 else line
        bracket_depth += line.count("[") - line.count("]")
        if bracket_depth <= 0:
            joined.append(pending)
            pending, bracket_depth = "", 0
    if pending:
        joined.append(pending)
    return joined


def parse_simple_toml(text: str, source: Path, *, strict: bool = False) -> tuple[TomlMap, dict[str, TomlMap]]:
    """Parse flat keys and [table] sections from a TOML file (uses tomllib on 3.11+)."""
    parsed = _parse_with_tomllib(text, source)
    if parsed is not None:
        return parsed
    top: TomlMap = {}
    tables: dict[str, TomlMap] = {}
    current: TomlMap = top
    for line in _join_logical_lines(text):
        if line.startswith("[") and line.endswith("]"):
            header = line[1:-1].strip()
            current = {} if not header or header.startswith("[") else tables.setdefault(header, {})
            continue
        if "=" not in line:
            if strict:
                raise SidecarError(f"invalid TOML line in {source}: {line!r}")
            continue
        key, value = line.split("=", 1)
        key = key.strip().strip('"').strip("'")
        val_str = value.strip()
        if val_str.startswith(('"', "'", "[")):
            try:
                current[key] = _parse_toml_value(val_str, source)
            except SidecarError:
                if strict or key in {"app_root", "repo", "dir", "test_paths"}:
                    raise
        elif key == "app_root":
            raise SidecarError(f"expected quoted string for app_root in {source}: {val_str!r}")
    return top, tables


def _resolve_gitdir_to_common(gitdir: Path) -> Path:
    resolved = gitdir.resolve()
    commondir_file = resolved / "commondir"
    if commondir_file.is_file():
        try:
            raw = commondir_file.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeError):
            return resolved
        if raw:
            rel = Path(raw)
            return (rel if rel.is_absolute() else resolved / rel).resolve()
    return resolved


def git_worktree_root(start: Path) -> Path | None:
    """Return the enclosing Git worktree root for start, or None."""
    base = start.resolve()
    if base.is_file():
        base = base.parent
    for folder in (base, *base.parents):
        if (folder / ".git").exists():
            return folder
    return None


def git_common_dir(start: Path, *, environ: Mapping[str, str] | None = None) -> Path | None:
    """Resolve the shared Git common directory matching git rev-parse --git-common-dir."""
    env = os.environ if environ is None else environ
    env_common = env.get("GIT_COMMON_DIR", "").strip()
    if env_common:
        candidate = Path(env_common).expanduser()
        return candidate.resolve() if candidate.is_dir() else None
    env_git_dir = env.get("GIT_DIR", "").strip()
    if env_git_dir:
        candidate = Path(env_git_dir).expanduser()
        return _resolve_gitdir_to_common(candidate) if candidate.is_dir() else None
    root = git_worktree_root(start)
    if root is None:
        return None
    dot_git = root / ".git"
    if dot_git.is_dir():
        return dot_git.resolve()
    if dot_git.is_file():
        try:
            first = dot_git.read_text(encoding="utf-8").splitlines()[0].strip()
        except (OSError, UnicodeError, IndexError):
            return None
        if first.startswith("gitdir:"):
            raw = first.partition(":")[2].strip()
            if raw:
                target = Path(raw)
                return _resolve_gitdir_to_common(target if target.is_absolute() else root / target)
    return None


def _require_dir(path: Path, label: str) -> Path:
    if not path.exists() or not path.is_dir():
        raise SidecarError(f"{label} is not a readable directory: {path}")
    try:
        next(path.iterdir(), None)
    except OSError as exc:
        raise SidecarError(f"{label} is not a readable directory: {path} ({exc})") from exc
    return path.resolve()


def read_sidecar_toml(sidecar_dir: Path) -> tuple[Path | None, tuple[str, ...]]:
    """Read optional app_root and test_paths from sidecar.toml."""
    toml_path = sidecar_dir / SIDECAR_TOML
    if not toml_path.is_file():
        return None, ()
    try:
        top, tables = parse_simple_toml(toml_path.read_text(encoding="utf-8"), toml_path, strict=True)
    except (OSError, UnicodeError) as exc:
        raise SidecarError(f"cannot read {toml_path}: {exc}") from exc
    sidecar_table = tables.get("sidecar", {})
    raw_app = top.get("app_root", sidecar_table.get("app_root"))
    app_root: Path | None = None
    if raw_app is not None:
        if not isinstance(raw_app, str) or not raw_app.strip():
            raise SidecarError(f"missing app_root in {toml_path}")
        candidate = Path(raw_app.strip()).expanduser()
        if not candidate.is_absolute():
            candidate = sidecar_dir / candidate
        app_root = _require_dir(candidate, "APP_ROOT")
    raw_tests = top.get("test_paths", sidecar_table.get("test_paths"))
    test_paths = raw_tests if isinstance(raw_tests, tuple) else ()
    return app_root, test_paths


def _active_worktree_if_shared(start: Path, toml_app: Path, env: Mapping[str, str]) -> Path:
    start_wt = git_worktree_root(start)
    if start_wt is None or start_wt == toml_app:
        return toml_app
    start_common = git_common_dir(start_wt, environ=env)
    app_common = git_common_dir(toml_app, environ={})
    if start_common is not None and start_common == app_common:
        return start_wt
    return toml_app


def _context_from_sidecar_dir(
    sidecar_dir: Path,
    start: Path,
    source: SidecarSource,
    env: Mapping[str, str],
    fallback_app: Path | None = None,
) -> SidecarContext:
    resolved_sidecar = _require_dir(sidecar_dir, "sidecar directory")
    toml_app, test_paths = read_sidecar_toml(resolved_sidecar)
    if toml_app is not None:
        effective_app = _active_worktree_if_shared(start, toml_app, env)
        return SidecarContext(resolved_sidecar, effective_app, source, test_paths)
    default_app = fallback_app or git_worktree_root(start) or start.resolve()
    return SidecarContext(resolved_sidecar, _require_dir(default_app, "APP_ROOT"), source, test_paths)


def _read_git_pointer(start: Path, env: Mapping[str, str]) -> Path | None:
    common = git_common_dir(start, environ=env)
    if common is None:
        return None
    pointer = common / POINTER_REL
    if not pointer.is_file():
        return None
    try:
        lines = pointer.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as exc:
        raise SidecarError(f"cannot read sidecar pointer {pointer}: {exc}") from exc
    for raw in lines:
        cleaned = raw.strip()
        if cleaned and not cleaned.startswith("#"):
            target = Path(cleaned).expanduser()
            return target if target.is_absolute() else common.parent / target
    return None


def _find_sidecar_toml_ancestor(start: Path) -> Path | None:
    base = start.resolve()
    if base.is_file():
        base = base.parent
    for folder in (base, *base.parents):
        if (folder / SIDECAR_TOML).is_file():
            return folder
    return None


def _agent_ops_sidecars(env: Mapping[str, str], config_override: Path | None) -> list[tuple[Path, Path, bool]]:
    if config_override is not None:
        cfg = config_override
    else:
        xdg_cfg = env.get("XDG_CONFIG_HOME", "").strip()
        cfg = (Path(xdg_cfg) if xdg_cfg else Path.home() / ".config") / "agent-ops" / "config.toml"
    if not cfg.is_file():
        return []
    try:
        _, tables = parse_simple_toml(cfg.read_text(encoding="utf-8"), cfg)
    except (OSError, UnicodeError, SidecarError):
        return []
    xdg_state = env.get("XDG_STATE_HOME", "").strip()
    state_base = (Path(xdg_state) if xdg_state else Path.home() / ".local" / "state") / "agent-ops" / "sidecars"
    found: list[tuple[Path, Path, bool]] = []
    for section, values in tables.items():
        if not section.startswith("sidecars."):
            continue
        name = section.partition(".")[2].strip().strip('"').strip("'")
        repo_val = values.get("repo")
        if not name or not isinstance(repo_val, str) or not repo_val.strip():
            continue
        dir_val = values.get("dir")
        explicit_dir = isinstance(dir_val, str) and bool(dir_val.strip())
        sidecar_dir = Path(dir_val.strip()).expanduser() if explicit_dir and isinstance(dir_val, str) else state_base / name
        found.append((Path(repo_val.strip()).expanduser(), sidecar_dir, explicit_dir))
    return found


def _matches_upstream(start: Path, repo_path: Path, env: Mapping[str, str]) -> bool:
    if not repo_path.exists():
        return False
    resolved_start = start.resolve()
    resolved_repo = repo_path.resolve()
    if resolved_start == resolved_repo or resolved_repo in resolved_start.parents:
        return True
    start_common = git_common_dir(resolved_start, environ=env)
    return start_common is not None and start_common == git_common_dir(resolved_repo, environ={})


def resolve_sidecar(
    start: Path,
    explicit: Path | str | None = None,
    *,
    environ: Mapping[str, str] | None = None,
    agent_ops_config: Path | None = None,
) -> SidecarContext | None:
    """Resolve a sidecar directory using the 4-tier unified cross-suite contract."""
    env = os.environ if environ is None else environ
    if explicit is not None:
        raw = str(explicit).strip()
        if not raw:
            raise SidecarError("sidecar directory is empty")
        return _context_from_sidecar_dir(Path(raw).expanduser().resolve(), start, "flag", env)
    env_val = env.get(SIDECAR_ENV, "").strip()
    if env_val:
        return _context_from_sidecar_dir(Path(env_val).expanduser().resolve(), start, "env", env)
    pointer_target = _read_git_pointer(start, env)
    if pointer_target is not None:
        return _context_from_sidecar_dir(pointer_target, start, "git-pointer", env)
    sidecar_dir = _find_sidecar_toml_ancestor(start)
    if sidecar_dir is not None:
        toml_app, test_paths = read_sidecar_toml(sidecar_dir)
        if toml_app is None:
            raise SidecarError(f"missing app_root in {sidecar_dir / SIDECAR_TOML}")
        return SidecarContext(sidecar_dir.resolve(), toml_app, "sidecar-toml", test_paths)
    for repo_path, sc_dir, explicit_dir in _agent_ops_sidecars(env, agent_ops_config):
        if _matches_upstream(start, repo_path, env):
            if not explicit_dir and not sc_dir.exists():
                return None
            fallback = git_worktree_root(start) or repo_path.resolve()
            return _context_from_sidecar_dir(sc_dir, start, "agent-ops-config", env, fallback_app=fallback)
    return None


def ensure_within_roots(path: Path, roots: Sequence[Path], label: str = "path") -> Path:
    """Ensure path resolves inside one of the allowed roots without escaping via symlinks or '..'."""
    resolved = path.resolve()
    resolved_roots = [root.resolve() for root in roots]
    if any(resolved == root or root in resolved.parents for root in resolved_roots):
        return resolved
    raise SidecarError(f"{label} escapes allowed roots: {path}")


def find_justfile(folder: Path) -> Path | None:
    """Return the first justfile in folder, or None."""
    return next((folder / name for name in JUSTFILE_NAMES if (folder / name).is_file()), None)


def _local_justfile(cwd: Path, walk: bool) -> tuple[Path | None, bool]:
    resolved = cwd.resolve()
    direct = find_justfile(resolved)
    if direct is not None:
        return direct, True
    stop = git_worktree_root(resolved)
    if stop is not None and resolved == stop:
        return None, False
    parents: list[Path] = []
    for folder in resolved.parents:
        parents.append(folder)
        if stop is not None and folder == stop:
            break
    ancestor = next((found for folder in parents if (found := find_justfile(folder)) is not None), None)
    if walk:
        return ancestor, ancestor is not None
    return None, ancestor is not None


@dataclass(frozen=True, slots=True)
class JustTarget:
    """Resolved local or sidecar justfile used by the PreToolUse hook."""

    path: Path
    text: str
    is_sidecar: bool

    def gate_redirect(self) -> str:
        # Forward slashes keep POSIX quoting from wrapping Windows paths; just accepts them everywhere.
        if self.is_sidecar:
            jf = shlex.quote(self.path.as_posix())
            return f"Run just --justfile {jf} test or just --justfile {jf} ci; prefix a targeted run with wait-for-cpu."
        return "Run just test or just ci; prefix a targeted run with wait-for-cpu."

    def reminder_message(self, recipe: str, tail: list[str]) -> str:
        cmd = ["just", "--justfile", self.path.as_posix(), recipe, *tail] if self.is_sidecar else ["just", recipe, *tail]
        return "Use the project's scratch settings with " + shlex.join(cmd)


def just_target(cwd: Path, walk: bool = False) -> JustTarget | None:
    """Return the local or resolved sidecar JustTarget for cwd."""
    local, owned = _local_justfile(cwd, walk)
    if local is not None:
        try:
            return JustTarget(local, local.read_text(encoding="utf-8"), False)
        except (OSError, UnicodeError):
            return None
    if owned:
        return None
    try:
        ctx = resolve_sidecar(cwd)
    except (SidecarError, OSError, UnicodeError):
        return None
    if ctx is None:
        return None
    jf = find_justfile(ctx.sidecar_root)
    if jf is None:
        return None
    try:
        return JustTarget(jf, jf.read_text(encoding="utf-8"), True)
    except (OSError, UnicodeError):
        return None


def resolve_verify_roots(repo_root_arg: str, sidecar_arg: Path | None) -> tuple[Path, Path, Path | None]:
    """Return (app_root, features_root, sidecar_root) for verify_features.py."""
    base = Path(repo_root_arg).resolve()
    ctx = resolve_sidecar(base, sidecar_arg)
    if ctx is None:
        return base, base, None
    return ctx.app_root, ctx.sidecar_root, ctx.sidecar_root


def resolve_drift_roots(repo: Path, sidecar_arg: Path | None) -> tuple[Path, Path]:
    """Return (app_root, sidecar_or_repo_root) for feature_drift.py."""
    ctx = resolve_sidecar(repo, sidecar_arg)
    if ctx is None:
        return repo, repo
    return ctx.app_root, ctx.sidecar_root


def resolve_audit_targets(raw_paths: Sequence[str], sidecar_arg: Path | None, cwd: Path) -> tuple[list[str], Path]:
    """Return (target_paths, display_root) for audit_tests.py with sidecar containment."""
    ctx = resolve_sidecar(cwd, sidecar_arg)
    if ctx is None:
        return list(raw_paths), cwd
    allowed = (ctx.sidecar_root, ctx.app_root)
    if raw_paths:
        resolved_targets: list[str] = []
        for raw in raw_paths:
            candidate = Path(raw)
            if not candidate.is_absolute():
                candidate = next(
                    (base / raw for base in (cwd, ctx.app_root, ctx.sidecar_root) if (base / raw).exists()),
                    cwd / raw,
                )
            resolved_targets.append(str(ensure_within_roots(candidate, allowed, "audit path")))
        return resolved_targets, ctx.app_root
    targets: list[str] = []
    if ctx.test_paths:
        for rel in ctx.test_paths:
            cand = Path(rel)
            if not cand.is_absolute():
                cand = ctx.app_root / cand
            targets.append(str(ensure_within_roots(cand, allowed, "sidecar test_paths entry")))
        targets.append(str(ctx.sidecar_root))
    else:
        targets.extend([str(ctx.app_root), str(ctx.sidecar_root)])
    return targets, ctx.app_root
