#!/usr/bin/env python3
"""Run heavy build commands through a host-wide queue of N flock slots.

`wait-for-cpu` and `build-queue` are thin shell entries for this module. A slot
is held exactly while a process holds an exclusive flock on `slot-K.lock`, so a
dead holder frees its slot with no cleanup. Waiters take tickets and start in
order of aged priority, then arrival, and only when RAM covers their estimate.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import select
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn, cast

if __package__:
    from . import heavy_lane
    from .heavy_lane import Ticket as BaseTicket
    from .heavy_lane import (
        as_obj,
        drop_if_dead,
        get_int,
        get_num,
        get_str,
        load_json,
        lock_free,
        locked,
        path_held,
        write_json,
    )
else:
    import heavy_lane
    from heavy_lane import Ticket as BaseTicket
    from heavy_lane import (
        as_obj,
        drop_if_dead,
        get_int,
        get_num,
        get_str,
        load_json,
        lock_free,
        locked,
        path_held,
        write_json,
    )

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from types import FrameType

JsonObj = dict[str, object]
KIB_PER_GIB = 1024 * 1024
RANK_NAMES = ("high", "normal", "low")
AGING_SECONDS = 1800.0
HISTORY = 5
MIN_ESTIMATE_GIB = 0.25
NOTICE_SECONDS = 60.0
IDLE_ANCHOR_SECONDS = 300.0
SHELLS = frozenset({"sh", "bash", "dash", "zsh", "ksh", "mksh", "ash", "busybox"})
JUST_VALUE_OPTIONS = frozenset({"-f", "--justfile", "-d", "--working-directory", "--dotenv-filename", "--dotenv-path", "-E", "--shell", "--shell-arg", "--color", "--command-color", "--chooser", "--tempdir", "--timestamp-format", "--list-heading", "--list-prefix"})
SEPARATOR_RE = re.compile(r"&&|\|\||[;&|\n]")
TRAILING_RE = re.compile(r"^[\s;&|'\")}]*(?:fi|done|esac|\})?[\s;&|'\")}]*$")
ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
PREFIX_WORDS = frozenset({"exec", "time", "env", "nice", "ionice", "nohup", "command", "builtin"})
BUILTINS = frozenset({"cd", "exit", "true", "false", ":", "export", "set", "unset", "test", "[", "[[", "echo", "printf", "wait", "pushd", "popd", "source", ".", "shift", "return", "trap", "umask", "then", "else", "do", "fi", "done", "esac", "}"})
WAIT_RE = re.compile(r"(?<![\w-])wait-for-cpu(?![\w-])")

USAGE = """Usage: wait-for-cpu [OPTIONS] [--] [COMMAND [ARG...]]

Wait for a slot in the host-wide build queue. Jobs start in order of priority,
then arrival, and only when MemAvailable covers the job's estimated peak. With
COMMAND, run it in the slot and exit with its status. Without COMMAND, the slot
stays held while the calling just run or shell runs (see build-queue status).

Options:
  --lane LANE        Queue lane: normal (default) or heavy (single-holder host lock)
  --heavy            Short alias for --lane heavy
  --threshold PCT    Also wait until the 1-minute load average is below PCT% of the cores
  --max-wait SEC     With --fail-on-timeout, give up after SEC seconds (default: 300)
  --fail-on-timeout  Exit 124 without running anything when --max-wait expires
  --window SEC       Accepted for old recipes and ignored
  --poll SEC         Accepted for old recipes and ignored
  --no-queue         Run at once without taking a slot
  --release TARGET   Release a held slot (number) or heavy lane (heavy) after verifying holder
  --status           Print who holds and who waits, then exit (add --json for JSON)
  -h, --help         Show this help text and exit
"""


class QueueUnavailableError(Exception):
    """The state folder or /proc cannot be used, so the call runs unqueued."""


class LoadUnreadableError(Exception):
    """The CPU gate is on and the load average cannot be read."""


class UsageError(Exception):
    """A flag or its value is invalid."""


@dataclass(frozen=True)
class Settings:
    state: Path
    slots: int
    default_peak_gib: float
    margin_gib: float
    cpu_gate_pct: float
    poll: float
    claim_seconds: float
    idle_anchor_seconds: float
    meminfo: Path
    loadavg: Path
    priority_config: Path


@dataclass(frozen=True)
class Proc:
    pid: int
    ppid: int
    start: int
    argv: tuple[str, ...]

    @property
    def name(self) -> str:
        return Path(self.argv[0]).name.lstrip("-") if self.argv else ""

    @property
    def key(self) -> tuple[int, int]:
        return (self.pid, self.start)


@dataclass(frozen=True)
class Plan:
    mode: str  # "child", "anchored" or "bare"
    anchor: Proc | None
    claim_owner: Proc | None
    cls: str


@dataclass(frozen=True)
class TicketInfo:
    seq: int
    pid: int
    rank: int
    arrived: float
    repo: str
    cls: str
    estimate_gib: float


@dataclass
class Options:
    lane: str = "normal"
    threshold: float | None = None
    max_wait: float = 300.0
    fail_on_timeout: bool = False
    no_queue: bool = False
    status: bool = False
    json: bool = False
    release_slot: int | None = None
    release_heavy: bool = False
    command: tuple[str, ...] = ()


# ---------------------------------------------------------------- small helpers


def env_path(name: str, default: Path) -> Path:
    value = os.environ.get(name)
    return Path(value) if value else default


def xdg(name: str, fallback: str) -> Path:
    value = os.environ.get(name)
    return Path(value) if value else Path.home() / fallback


def load_toml(path: Path) -> JsonObj:
    if sys.version_info < (3, 11):
        return {}
    import tomllib

    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, tomllib.TOMLDecodeError) as exc:
        print(f"wait-for-cpu: ignoring unreadable config {path}: {exc}", file=sys.stderr)
        return {}


def fmt_secs(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m{s % 60:02d}s"
    return f"{s // 3600}h{s % 3600 // 60:02d}m"


# ---------------------------------------------------------------- settings and host readings


def load_settings() -> Settings:
    host = load_toml(env_path("BUILD_QUEUE_CONFIG", xdg("XDG_CONFIG_HOME", ".config") / "agent-practice" / "host.toml"))
    table = as_obj(host.get("build_queue")) or {}
    return Settings(
        state=env_path("BUILD_QUEUE_STATE_DIR", xdg("XDG_STATE_HOME", ".local/state") / "build-queue"),
        slots=max(1, get_int(table, "slots", 3)),
        default_peak_gib=max(MIN_ESTIMATE_GIB, get_num(table, "default_peak_gib", 11.0)),
        margin_gib=max(0.0, get_num(table, "margin_gib", 4.0)),
        cpu_gate_pct=min(100.0, max(0.0, get_num(table, "cpu_gate_pct", 0.0))),
        poll=max(0.01, float(os.environ.get("BUILD_QUEUE_POLL", "2"))),
        claim_seconds=max(0.0, float(os.environ.get("BUILD_QUEUE_CLAIM_SECONDS", "60"))),
        idle_anchor_seconds=max(0.1, float(os.environ.get("BUILD_QUEUE_IDLE_ANCHOR_SECONDS", get_num(table, "idle_anchor_seconds", IDLE_ANCHOR_SECONDS)))),
        meminfo=env_path("BUILD_QUEUE_MEMINFO", Path("/proc/meminfo")),
        loadavg=env_path("BUILD_QUEUE_LOADAVG", Path("/proc/loadavg")),
        priority_config=env_path("BUILD_QUEUE_PRIORITY_CONFIG", xdg("XDG_CONFIG_HOME", ".config") / "agent-ops" / "config.toml"),
    )


def meminfo_gib(path: Path) -> tuple[float, float] | None:
    """Return (MemAvailable, MemTotal) in GiB, or None when unreadable."""
    values: dict[str, float] = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            name, _, rest = line.partition(":")
            parts = rest.split()
            if parts and parts[0].isdigit():
                values[name] = int(parts[0]) / KIB_PER_GIB
    except OSError:
        return None
    if "MemAvailable" not in values or "MemTotal" not in values:
        return None
    return values["MemAvailable"], values["MemTotal"]


def cpu_gate_reason(settings: Settings, threshold: float) -> str | None:
    if threshold <= 0:
        return None
    try:
        load = float(settings.loadavg.read_text(encoding="utf-8").split()[0])
    except (OSError, ValueError, IndexError) as exc:
        raise LoadUnreadableError(f"cannot read load average from {settings.loadavg}") from exc
    limit = threshold / 100 * (os.cpu_count() or 1)
    return None if load < limit else f"CPU gate: load {load:.1f} >= {limit:.1f}"


# ---------------------------------------------------------------- processes


def read_proc(pid: int) -> Proc | None:
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError:
        return None
    fields = stat.rpartition(")")[2].split()
    if len(fields) < 20:
        return None
    argv = tuple(part.decode(errors="replace") for part in raw.split(b"\0") if part)
    return Proc(pid, int(fields[1]), int(fields[19]), argv)


def ancestors(pid: int) -> list[Proc]:
    found: list[Proc] = []
    me = read_proc(pid)
    current = me.ppid if me else 0
    while current > 1 and len(found) < 64:
        proc = read_proc(current)
        if proc is None:
            break
        found.append(proc)
        current = proc.ppid
    return found


def alive(key: tuple[int, int]) -> bool:
    proc = read_proc(key[0])
    return proc is not None and proc.start == key[1]


def child_pids(pid: int) -> list[int] | None:
    """Children of pid from /proc/<pid>/task/*/children, or None when unreadable."""
    found: list[int] = []
    try:
        tasks = tuple(Path(f"/proc/{pid}/task").iterdir())
        for task in tasks:
            found.extend(int(c) for c in (task / "children").read_text(encoding="utf-8").split())
    except (OSError, ValueError):
        return None
    return found


def all_children() -> dict[int, list[int]]:
    children: dict[int, list[int]] = {}
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            with contextlib.suppress(OSError, IndexError, ValueError):
                ppid = int((entry / "stat").read_text(encoding="utf-8").rpartition(")")[2].split()[1])
                children.setdefault(ppid, []).append(int(entry.name))
    return children


def tree_anon_gib(root: int, exclude: int) -> float:
    """Sum RssAnon over root and its descendants: the RAM a build takes from MemAvailable."""
    me = os.getpid()
    table = None if Path(f"/proc/{me}/task/{me}/children").exists() else all_children()
    total_kib, todo = 0, [root]
    while todo:
        pid = todo.pop()
        children = child_pids(pid) if table is None else table.get(pid, [])
        if children is None:
            table = all_children()
            children = table.get(pid, [])
        todo.extend(children)
        if pid == exclude:
            continue
        with contextlib.suppress(OSError, ValueError):
            for line in Path(f"/proc/{pid}/status").read_text(encoding="utf-8").splitlines():
                if line.startswith("RssAnon:"):
                    total_kib += int(line.split()[1])
    return total_kib / KIB_PER_GIB


def descendants(pid: int, exclude: int) -> list[int]:
    """Return live descendants of pid, excluding a detached queue holder."""
    found: list[int] = []
    seen: set[int] = {pid, exclude}
    table: dict[int, list[int]] | None = None
    todo = [pid]
    while todo:
        current = todo.pop()
        children = child_pids(current) if table is None else table.get(current, [])
        if children is None:
            table = all_children()
            children = table.get(current, [])
        for child in children:
            if child in seen:
                continue
            seen.add(child)
            if read_proc(child) is None:
                continue
            found.append(child)
            todo.append(child)
    return found


def is_shell(proc: Proc) -> bool:
    return proc.name in SHELLS


def shell_operand(proc: Proc) -> tuple[bool, str | None]:
    """Return (has -c, first operand) of a shell's argv, skipping option values such as `-euo pipefail`."""
    has_c, args = False, list(proc.argv[1:])
    while args:
        arg = args.pop(0)
        if arg == "--":
            return has_c, args[0] if args else None
        if arg.startswith("--"):
            if arg in {"--rcfile", "--init-file"} and args:
                args.pop(0)
        elif arg.startswith(("-", "+")) and len(arg) > 1:
            has_c = has_c or "c" in arg[1:]
            if arg[-1] in "oO" and args:
                args.pop(0)
        else:
            return has_c, arg
    return has_c, None


def shell_command(proc: Proc) -> str | None:
    """Return the command text of a `sh -c TEXT` process, or None for other processes."""
    has_c, operand = shell_operand(proc) if is_shell(proc) else (False, None)
    return operand if has_c else None


def shell_script(proc: Proc) -> str | None:
    """Return the script a non-interactive shell runs, as in `bash build.sh`, or None."""
    has_c, operand = shell_operand(proc) if is_shell(proc) else (True, None)
    return None if has_c else operand


def is_interactive_shell(proc: Proc) -> bool:
    return is_shell(proc) and shell_operand(proc) == (False, None)


def after_wait(text: str) -> str:
    matches = list(WAIT_RE.finditer(text))
    return text[matches[-1].end() :] if matches else ""


def runs_more(text: str) -> bool:
    rest = after_wait(text)
    parts = SEPARATOR_RE.split(rest, maxsplit=1)
    return len(parts) == 2 and not TRAILING_RE.match(parts[1])


def just_recipe(argv: Sequence[str]) -> str:
    skip = False
    for arg in argv[1:]:
        if skip:
            skip = False
        elif arg in JUST_VALUE_OPTIONS:
            skip = True
        elif arg == "--set":
            continue
        elif not arg.startswith("-") and "=" not in arg:
            return arg
    return "default"


def command_words(words: Sequence[str]) -> list[str]:
    """Drop quotes, leading VAR=value assignments and wrappers such as `env` or `time`."""
    cleaned = [w.strip("()'\"") for w in words]
    cleaned = [w for w in cleaned if w]
    while cleaned and (ASSIGN_RE.match(cleaned[0]) or Path(cleaned[0]).name in PREFIX_WORDS):
        cleaned.pop(0)
    return cleaned


def class_after_wait(text: str) -> str:
    """The class of the first real command after wait-for-cpu, skipping builtins such as `cd` or `exit`."""
    for segment in SEPARATOR_RE.split(after_wait(text))[1:]:
        words = command_words(segment.split())
        if words and words[0] not in BUILTINS:
            return command_class(words)
    return "build"


def command_class(words: Sequence[str]) -> str:
    words = command_words(words)
    if not words:
        return "build"
    first = Path(words[0]).name
    if first == "just":
        return just_recipe(words)
    if first in {"uv", "poetry"} and len(words) > 2 and words[1] == "run":
        return command_class([w for w in words[2:] if not w.startswith("-")])
    return first or "build"


def plan_anchor(me: Proc, chain: Sequence[Proc], command: Sequence[str]) -> Plan:
    if command:
        return Plan("child", me, None, command_class(command))
    just_anchor: Proc | None = None
    for proc in chain:
        if proc.name == "just":
            just_anchor = proc
        elif not is_shell(proc) or is_interactive_shell(proc):
            break
    if just_anchor is not None:
        return Plan("anchored", just_anchor, None, just_recipe(just_anchor.argv))
    return shell_plan(chain) if chain else Plan("bare", None, None, "build")


def shell_plan(chain: Sequence[Proc]) -> Plan:
    """Anchor to a script shell, or to a `sh -c` parent that runs more after wait-for-cpu; otherwise make a bare claim."""
    parent = chain[0]
    text = shell_command(parent)
    if text is not None and runs_more(text):
        return Plan("anchored", parent, None, class_after_wait(text))
    script = shell_script(parent)
    if script is not None:
        return Plan("anchored", parent, None, Path(script).name)
    if text is None:
        return Plan("bare", None, parent, "build")
    return Plan("bare", None, next((p for p in chain if not is_shell(p)), parent), "build")


# ---------------------------------------------------------------- repository, priority and estimates


def repo_name() -> str:
    env = os.environ.get("AGENT_OPS_REPO")
    if env:
        return Path(env).name
    try:
        out = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        out = None
    if out is not None and out.returncode == 0 and out.stdout.strip():
        common = Path(out.stdout.strip())
        return (common.parent if common.name == ".git" else common).name.removesuffix(".git")
    return Path.cwd().name


def to_rank(value: object) -> int | None:
    if isinstance(value, str) and value.lower() in RANK_NAMES:
        return RANK_NAMES.index(value.lower())
    if isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 2:
        return value
    return None


def priority_rank(config: Mapping[str, object], repo: str, division: str | None) -> int:
    table = as_obj(config.get("priority")) or {}
    divisions = as_obj(config.get("divisions")) or {}
    names: list[str] = [repo]
    seen: set[str] = set()
    while division and division not in seen:
        seen.add(division)
        names.append(division)
        division = get_str(as_obj(divisions.get(division)) or {}, "parent") or None
    for name in names:
        rank = to_rank(table.get(name))
        if rank is not None:
            return rank
    return 1


def effective_rank(rank: int, waited: float) -> int:
    return max(0, rank - int(max(0.0, waited) // AGING_SECONDS))


def queue_order(tickets: Sequence[TicketInfo], now: float) -> list[TicketInfo]:
    return sorted(tickets, key=lambda t: (effective_rank(t.rank, now - t.arrived), t.seq))


def load_estimates(settings: Settings) -> dict[str, list[float]]:
    data = load_json(settings.state / "estimates.json") or {}
    result: dict[str, list[float]] = {}
    for key, raw in data.items():
        if isinstance(raw, list):
            peaks = [float(v) for v in cast("list[object]", raw) if isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0]
            if peaks:
                result[key] = peaks[-HISTORY:]
    return result


def estimate_gib(settings: Settings, key: str, mem_total: float | None) -> float:
    peaks = load_estimates(settings).get(key)
    est = max(peaks) * 1.1 if peaks else settings.default_peak_gib
    if mem_total is not None and mem_total - settings.margin_gib > MIN_ESTIMATE_GIB:
        est = min(est, mem_total - settings.margin_gib)
    return max(MIN_ESTIMATE_GIB, est)


def record_peak(settings: Settings, key: str, peak: float) -> None:
    with locked(settings.state / "estimates.lock"):
        data: JsonObj = dict(load_estimates(settings).items())
        previous = data.get(key)
        history = cast("list[float]", previous) if isinstance(previous, list) else []
        data[key] = [*history, round(peak, 3)][-HISTORY:]
        write_json(settings.state / "estimates.json", data)


# ---------------------------------------------------------------- slots


def flock_inodes() -> set[int] | None:
    """Inodes with a granted flock, read from /proc/locks so that checking never takes a slot's lock.

    Only the inode is compared: btrfs reports a different device in /proc/locks than stat does.
    """
    try:
        text = Path("/proc/locks").read_text(encoding="utf-8")
    except OSError:
        return None
    found: set[int] = set()
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 6 and parts[1] == "FLOCK":
            with contextlib.suppress(ValueError, IndexError):
                found.add(int(parts[5].split(":")[2]))
    return found


def slot_paths(settings: Settings) -> list[tuple[int, Path]]:
    found = {int(m.group(1)): p for p in settings.state.glob("slot-*.lock") if (m := re.fullmatch(r"slot-(\d+)\.lock", p.name))}
    for k in range(settings.slots):
        found.setdefault(k, settings.state / f"slot-{k}.lock")
    return sorted(found.items())


def held_slots(settings: Settings) -> list[tuple[int, JsonObj]]:
    inodes = flock_inodes()
    held: list[tuple[int, JsonObj]] = []
    for k, path in slot_paths(settings):
        record = load_json(path.with_suffix(".json"))
        if inodes is None:
            is_held = path_held(path)
        else:
            try:
                is_held = path.stat().st_ino in inodes and record is not None and path_held(path)
            except OSError:
                is_held = False
        if is_held:
            held.append((k, record or {}))
    return held


def try_acquire(settings: Settings) -> tuple[int, int] | None:
    for k in range(settings.slots):
        fd = os.open(settings.state / f"slot-{k}.lock", os.O_RDWR | os.O_CREAT, 0o644)
        if lock_free(fd):
            return k, fd
        os.close(fd)
    return None


def anchor_key(data: Mapping[str, object], prefix: str) -> tuple[int, int]:
    return (get_int(data, f"{prefix}_pid", -1), get_int(data, f"{prefix}_start", -1))


def reentered(settings: Settings, keys: set[tuple[int, int]]) -> bool:
    return any(get_str(data, "mode") == "anchored" and anchor_key(data, "anchor") in keys for _, data in held_slots(settings))


def take_over_claim(settings: Settings, keys: set[tuple[int, int]], plan: Plan, record: JsonObj) -> bool:
    assert plan.anchor is not None
    for k, data in held_slots(settings):
        if get_str(data, "mode") != "claim" or anchor_key(data, "claim") not in keys:
            continue
        request = settings.state / f"slot-{k}.takeover.json"
        deadline = time.monotonic() + max(3.0, 4 * settings.poll)
        sent = False
        try:
            while time.monotonic() < deadline:
                now = load_json(settings.state / f"slot-{k}.json") or {}
                if get_str(now, "mode") == "anchored" and anchor_key(now, "anchor") == plan.anchor.key:
                    return True
                if not sent and get_int(now, "holder") > 0:
                    write_json(request, {**record, "target_holder": get_int(now, "holder")})
                    sent = True
                time.sleep(min(0.05, settings.poll))
        finally:
            request.unlink(missing_ok=True)
    return False


# ---------------------------------------------------------------- tickets


class Ticket(BaseTicket):
    """A waiter's place in line: waiters/<seq>.json, flocked by its owner for as long as it waits."""

    def __init__(self, settings: Settings, info: JsonObj) -> None:
        super().__init__(settings.state, info)


def live_tickets(settings: Settings) -> list[TicketInfo]:
    found: list[TicketInfo] = []
    for path in (settings.state / "waiters").glob("*"):
        stem = path.name.removesuffix(".json")
        if not path.name.endswith(".json") or not stem.isdigit():
            with contextlib.suppress(OSError):
                if path.name.endswith(".tmp") and not path_held(path) and time.time() - path.stat().st_mtime > 60:
                    path.unlink(missing_ok=True)
            continue
        if drop_if_dead(path):
            continue
        data = load_json(path) or {}
        found.append(TicketInfo(int(stem), get_int(data, "pid"), min(2, max(0, get_int(data, "rank", 1))), get_num(data, "arrived", time.time()), get_str(data, "repo", "?"), get_str(data, "class", "?"), get_num(data, "estimate_gib")))
    return found


# ---------------------------------------------------------------- waiting


@dataclass(frozen=True)
class Turn:
    settings: Settings
    ticket: Ticket
    need: float
    threshold: float
    keys: set[tuple[int, int]]
    record: JsonObj


def ram_reason(settings: Settings, held: Sequence[tuple[int, JsonObj]], need: float) -> str | None:
    if not held:
        return None
    mem = meminfo_gib(settings.meminfo)
    if mem is None:
        return None
    growth = sum(max(0.0, get_num(d, "estimate_gib", settings.default_peak_gib) - get_num(d, "rss_gib")) for _, d in held)
    room = mem[0] - growth
    return None if room >= need else f"RAM: need {need:.1f} GiB, {room:.1f} GiB free after running jobs grow"


def try_start(turn: Turn) -> tuple[int, int] | str:
    """Under queue.lock, start the head ticket if it passes every check; otherwise return why not."""
    settings = turn.settings
    turn.ticket.waiters.mkdir(parents=True, exist_ok=True)
    with locked(settings.state / "queue.lock"):
        order = queue_order(live_tickets(settings), time.time())
        if all(t.seq != turn.ticket.seq for t in order):
            turn.ticket.publish()
            order = queue_order(live_tickets(settings), time.time())
        position = next((i for i, t in enumerate(order) if t.seq == turn.ticket.seq), 0)
        if position > 0:
            return f"position {position + 1} of {len(order)}"
        reason = cpu_gate_reason(settings, turn.threshold) or ram_reason(settings, held_slots(settings), turn.need)
        if reason is not None:
            return reason
        got = try_acquire(settings)
        if got is None:
            return f"all {settings.slots} slots held"
        now = time.time()
        turn.record["started"] = now
        if get_str(turn.record, "mode") == "claim":
            turn.record["claim_until"] = now + settings.claim_seconds
        write_json(settings.state / f"slot-{got[0]}.json", turn.record)
        turn.ticket.remove()
        return got


def wait_turn(turn: Turn, opts: Options) -> tuple[int, int] | str | None:
    """Wait for a slot. Return (slot, lock fd), "reentered" when the anchor got a slot meanwhile, or None on timeout."""
    started = time.monotonic()
    last_notice: float | None = None
    while True:
        if reentered(turn.settings, turn.keys):
            return "reentered"
        outcome = try_start(turn)
        if not isinstance(outcome, str):
            if last_notice is not None:
                print(f"wait-for-cpu: got build slot {outcome[0]} after {fmt_secs(time.monotonic() - started)}", file=sys.stderr)
            return outcome
        waited = time.monotonic() - started
        if opts.fail_on_timeout and waited >= opts.max_wait:
            print(f"wait-for-cpu: max-wait {opts.max_wait:g}s reached ({outcome}); aborting", file=sys.stderr)
            return None
        if last_notice is None or time.monotonic() - last_notice >= NOTICE_SECONDS:
            print(f"wait-for-cpu: waiting {fmt_secs(waited)} for a build slot: {outcome}; see build-queue status", file=sys.stderr)
            last_notice = time.monotonic()
        time.sleep(turn.settings.poll)


# ---------------------------------------------------------------- holder


class Holder:
    """A detached child that keeps the slot lock while its anchor lives, or while a bare claim lasts."""

    def __init__(self, settings: Settings, slot: int, record: JsonObj, heavy: bool = False) -> None:
        self.settings: Settings = settings
        self.slot: int = slot
        self.record: JsonObj = record
        self.heavy: bool = heavy
        self.pidfd: int | None = None
        self.peak: float = 0.0
        self.idle_since: float | None = None
        self.json_path: Path = settings.state / f"slot-{slot}.json"

    def adopt(self, pid: int, start: int) -> bool:
        if self.pidfd is not None:
            os.close(self.pidfd)
            self.pidfd = None
        with contextlib.suppress(OSError, AttributeError):
            self.pidfd = os.pidfd_open(pid)
        return alive((pid, start))

    def anchor_wait(self) -> bool:
        """Wait up to one poll; return False once the anchor has exited."""
        key = anchor_key(self.record, "anchor")
        if self.pidfd is not None:
            ready, _, _ = select.select([self.pidfd], [], [], self.settings.poll)
            return not ready and alive(key)
        time.sleep(self.settings.poll)
        return alive(key)

    def claim_wait(self) -> bool:
        """Watch a bare claim; return False when it expires or its owner exits."""
        request = self.settings.state / f"slot-{self.slot}.takeover.json"
        data = load_json(request)
        if data is not None:
            request.unlink(missing_ok=True)
            key = anchor_key(data, "anchor")
            if data.pop("target_holder", None) == os.getpid() and self.adopt(*key):
                self.record.update(data)
                self.record["mode"] = "anchored"
                write_json(self.json_path, self.record)
            return True
        if time.time() >= get_num(self.record, "claim_until") or not alive(anchor_key(self.record, "claim")):
            return False
        time.sleep(min(0.05, self.settings.poll))
        return True

    def release_requested(self) -> bool:
        """Consume a release request only when it names this exact holder process."""
        if self.heavy and heavy_lane.heavy_release_requested(self.settings.state, os.getpid(), get_int(self.record, "holder_start")):
            return True
        request = self.settings.state / f"slot-{self.slot}.release.json"
        data = load_json(request)
        if data is None:
            return False
        if get_int(data, "holder") != os.getpid() or get_int(data, "holder_start") != get_int(self.record, "holder_start"):
            return False
        request.unlink(missing_ok=True)
        return True

    def anchor_idle(self) -> bool:
        """Return true after the anchor has had no work descendants for the configured grace period."""
        if descendants(get_int(self.record, "anchor_pid"), os.getpid()):
            self.idle_since = None
            return False
        now = time.monotonic()
        if self.idle_since is None:
            self.idle_since = now
            return False
        return now - self.idle_since >= self.settings.idle_anchor_seconds

    def run(self) -> None:
        if get_str(self.record, "mode") == "anchored" and not self.adopt(*anchor_key(self.record, "anchor")):
            return
        while True:
            if self.release_requested():
                return
            if get_str(self.record, "mode") == "claim":
                if not self.claim_wait():
                    return
                continue
            if not self.anchor_wait():
                break
            rss = tree_anon_gib(get_int(self.record, "anchor_pid"), os.getpid())
            if abs(rss - get_num(self.record, "rss_gib")) >= 0.05:
                self.record["rss_gib"] = round(rss, 3)
                write_json(self.json_path, self.record)
            self.peak = max(self.peak, rss)
            if self.anchor_idle():
                break
        if self.peak > 0:
            record_peak(self.settings, get_str(self.record, "key"), self.peak)

    def finish(self) -> None:
        data = load_json(self.json_path) or {}
        if get_int(data, "holder") == os.getpid():
            self.json_path.unlink(missing_ok=True)
        if self.heavy:
            heavy_lane.cleanup_heavy_json(self.settings.state, os.getpid())


def spawn_holder(settings: Settings, slot: int, lock_fd: int, record: JsonObj, heavy_fd: int | None = None, heavy_record: JsonObj | None = None) -> None:
    sys.stdout.flush()
    sys.stderr.flush()
    pid = os.fork()
    if pid:
        os.close(lock_fd)
        if heavy_fd is not None:
            os.close(heavy_fd)
        return
    detach_and_hold(settings, slot, lock_fd, record, heavy_fd, heavy_record)


def detach_and_hold(settings: Settings, slot: int, lock_fd: int, record: JsonObj, heavy_fd: int | None = None, heavy_record: JsonObj | None = None) -> NoReturn:
    code = 0
    try:
        os.setsid()
        null = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(null, fd)
        keep = {lock_fd} if heavy_fd is None else {lock_fd, heavy_fd}
        low, high = min(keep), max(keep)
        os.closerange(3, low)
        if low + 1 < high:
            os.closerange(low + 1, high)
        os.closerange(high + 1, 65536)
        record["holder"] = os.getpid()
        me = read_proc(os.getpid())
        if me is None:
            raise OSError("/proc does not show the holder")
        record["holder_start"] = me.start
        write_json(settings.state / f"slot-{slot}.json", record)
        if heavy_record is not None:
            heavy_record["holder"] = os.getpid()
            heavy_record["holder_start"] = me.start
            heavy_lane.write_heavy_holder(settings.state, heavy_record)
        holder = Holder(settings, slot, record, heavy=heavy_fd is not None)
        try:
            holder.run()
        finally:
            holder.finish()
    except BaseException as exc:  # the holder must never return into the caller's code
        code = 1
        with contextlib.suppress(OSError), (settings.state / "holder-errors.log").open("a", encoding="utf-8") as log:
            log.write(f"{time.strftime('%Y-%m-%dT%H:%M:%S')} holder {os.getpid()} slot {slot}: {exc!r}\n")
    os._exit(code)


# ---------------------------------------------------------------- running commands


def run_child(command: Sequence[str]) -> int:
    try:
        proc = subprocess.Popen(list(command))
    except OSError as exc:
        print(f"wait-for-cpu: cannot run {command[0]}: {exc}", file=sys.stderr)
        return 127

    def forward(signum: int, _frame: FrameType | None) -> None:
        with contextlib.suppress(ProcessLookupError):
            proc.send_signal(signum)

    for sig in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, forward)
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # the terminal already sends Ctrl+C to the child
    code = proc.wait()
    return 128 - code if code < 0 else code


def finish_call(command: Sequence[str]) -> int:
    return run_child(command) if command else 0


# ---------------------------------------------------------------- status


def release_slot(settings: Settings, slot: int) -> int:
    """Ask a verified holder to release a slot, waiting briefly for its flock to clear."""
    if slot < 0:
        print(f"build-queue: invalid slot {slot}", file=sys.stderr)
        return 2
    with locked(settings.state / "queue.lock"):
        held = dict(held_slots(settings))
        record = held.get(slot)
        if record is None:
            print(f"build-queue: slot {slot} is not held", file=sys.stderr)
            return 1
        holder = get_int(record, "holder")
        holder_start = get_int(record, "holder_start", -1)
        proc = read_proc(holder)
        if holder <= 0 or holder_start < 0 or proc is None or proc.start != holder_start:
            print(f"build-queue: slot {slot} has no verified holder", file=sys.stderr)
            return 1
        write_json(settings.state / f"slot-{slot}.release.json", {"holder": holder, "holder_start": holder_start})
    deadline = time.monotonic() + max(1.0, 4 * settings.poll)
    while time.monotonic() < deadline:
        if slot not in dict(held_slots(settings)):
            print(f"build-queue: released slot {slot}")
            return 0
        time.sleep(min(0.05, settings.poll))
    print(f"build-queue: holder for slot {slot} did not release it", file=sys.stderr)
    return 1


def status_data(settings: Settings) -> JsonObj:
    now = time.time()
    held: list[JsonObj] = []
    for k, data in held_slots(settings):
        held.append({"slot": k, "mode": get_str(data, "mode", "unknown"), "holder_pid": get_int(data, "holder"), "anchor_pid": get_int(data, "anchor_pid") or None, "repo": get_str(data, "repo", "?"), "class": get_str(data, "class", "?"), "priority": RANK_NAMES[min(2, max(0, get_int(data, "rank", 1)))], "held_seconds": round(now - get_num(data, "started", now), 1), "estimate_gib": get_num(data, "estimate_gib"), "rss_gib": get_num(data, "rss_gib")})
    waiting: list[JsonObj] = [
        {"position": i + 1, "seq": t.seq, "pid": t.pid, "repo": t.repo, "class": t.cls, "priority": RANK_NAMES[t.rank], "effective_priority": RANK_NAMES[effective_rank(t.rank, now - t.arrived)], "waited_seconds": round(now - t.arrived, 1), "estimate_gib": t.estimate_gib}
        for i, t in enumerate(queue_order(live_tickets(settings), now))
    ]
    mem = meminfo_gib(settings.meminfo)
    return {
        "slots": settings.slots,
        "mem_available_gib": round(mem[0], 2) if mem else None,
        "held": held,
        "waiting": waiting,
        "heavy_lane": heavy_lane.heavy_status_data(settings.state, now, effective_rank),
    }


def print_status(settings: Settings, as_json: bool) -> int:
    data = status_data(settings)
    if as_json:
        print(json.dumps(data, indent=2))
        return 0
    held = cast("list[JsonObj]", data["held"])
    waiting = cast("list[JsonObj]", data["waiting"])
    mem = data["mem_available_gib"]
    print(f"build-queue: {len(held)} of {settings.slots} slots held, {len(waiting)} waiting; MemAvailable {mem if mem is not None else '?'} GiB")
    for h in held:
        owner = f"anchor {h['anchor_pid']}" if h["mode"] == "anchored" else "bare claim"
        print(f"  slot {h['slot']}: {h['repo']} {h['class']} ({h['priority']}), held {fmt_secs(get_num(h, 'held_seconds'))}, holder {h['holder_pid']}, {owner}, rss {get_num(h, 'rss_gib'):.1f} of est {get_num(h, 'estimate_gib'):.1f} GiB")
    for w in waiting:
        print(f"  waiting {w['position']}: {w['repo']} {w['class']} ({w['priority']}, now {w['effective_priority']}), pid {w['pid']}, waited {fmt_secs(get_num(w, 'waited_seconds'))}, est {get_num(w, 'estimate_gib'):.1f} GiB")
    for line in heavy_lane.format_heavy_status(cast("JsonObj", data["heavy_lane"]), fmt_secs):
        print(line)
    return 0


# ---------------------------------------------------------------- command line


def parse_number(flag: str, value: str, low: float, high: float | None, strict: bool) -> float:
    if not re.fullmatch(r"[0-9]+(\.[0-9]+)?|\.[0-9]+", value):
        raise UsageError(f"{flag} must be a number: {value}")
    number = float(value)
    if (number <= low if strict else number < low) or (high is not None and number > high):
        raise UsageError(f"{flag} is out of range: {value}")
    return number


def _pop_value(flag: str, eq: str, inline: str, args: list[str], label: str = "a value") -> str:
    if eq:
        return inline
    if not args:
        raise UsageError(f"option {flag} requires {label}")
    return args.pop(0)


def _apply_value_flag(opts: Options, flag: str, value: str) -> None:
    limits = {"--threshold": (0.0, 100.0, False), "--window": (0.0, None, True), "--poll": (0.0, None, True), "--max-wait": (0.0, None, False)}
    if flag in limits:
        number = parse_number(flag, value, *limits[flag])
        if flag == "--threshold":
            opts.threshold = number
        elif flag == "--max-wait":
            opts.max_wait = number
    elif flag == "--lane":
        if value not in {"normal", "heavy"}:
            raise UsageError(f"unknown lane: {value}")
        opts.lane = value
    elif flag == "--release":
        if value == "heavy":
            opts.release_heavy = True
        elif value.isdigit():
            opts.release_slot = int(value)
        else:
            raise UsageError(f"--release must be a slot number or heavy: {value}")


def parse_args(argv: Sequence[str]) -> Options | None:
    opts = Options()
    value_flags = {"--threshold", "--window", "--poll", "--max-wait", "--lane", "--release"}
    args = list(argv)
    while args:
        arg = args.pop(0)
        flag, eq, inline = arg.partition("=")
        if arg in {"-h", "--help"}:
            print(USAGE, end="")
            return None
        if flag in value_flags:
            _apply_value_flag(opts, flag, _pop_value(flag, eq, inline, args))
        elif arg == "--heavy":
            opts.lane = "heavy"
        elif arg in {"--fail-on-timeout", "--no-queue", "--status", "--json"}:
            setattr(opts, arg[2:].replace("-", "_"), True)
        elif arg == "--":
            opts.command = tuple(args)
            break
        elif arg.startswith("-"):
            raise UsageError(f"unknown option: {arg}")
        else:
            opts.command = (arg, *args)
            break
    return opts


def cmd_wait(opts: Options) -> int:
    settings = load_settings()
    if opts.status:
        return print_status(settings, opts.json)
    if opts.release_heavy:
        try:
            settings.state.mkdir(parents=True, exist_ok=True)
            return heavy_lane.release_heavy(settings.state, settings.poll, alive, descendants)
        except OSError as exc:
            print(f"build-queue: cannot release heavy lane ({exc})", file=sys.stderr)
            return 1
    if opts.release_slot is not None:
        try:
            settings.state.mkdir(parents=True, exist_ok=True)
            return release_slot(settings, opts.release_slot)
        except OSError as exc:
            print(f"build-queue: cannot release slot {opts.release_slot} ({exc})", file=sys.stderr)
            return 1
    if opts.no_queue:
        return finish_call(opts.command)
    try:
        settings.state.mkdir(parents=True, exist_ok=True)
        if not os.access(settings.state, os.W_OK | os.X_OK):
            raise QueueUnavailableError(f"{settings.state} is not writable")
        me = read_proc(os.getpid())
        if me is None:
            raise QueueUnavailableError("/proc does not show this process")
        chain = ancestors(me.pid)
    except (OSError, QueueUnavailableError) as exc:
        print(f"wait-for-cpu: build queue unavailable ({exc}); running unqueued", file=sys.stderr)
        return finish_call(opts.command)
    try:
        return queue_and_run(settings, opts, me, chain)
    except OSError as exc:
        print(f"wait-for-cpu: build queue failed ({exc}); not running anything", file=sys.stderr)
        return 1


def _acquire_heavy(
    settings: Settings,
    opts: Options,
    me: Proc,
    keys: set[tuple[int, int]],
    record: JsonObj,
    rank: int,
) -> tuple[int | str | None, JsonObj]:
    heavy_record: JsonObj = {
        "repo": record["repo"],
        "cls": record["class"],
        "mode": record["mode"],
        "anchor_pid": record.get("anchor_pid"),
        "anchor_start": record.get("anchor_start"),
        "started": time.time(),
    }
    hticket = heavy_lane.new_heavy_ticket(settings.state, {"pid": me.pid, "rank": rank, "arrived": time.time(), "repo": record["repo"], "cls": record["class"]})
    try:
        outcome = heavy_lane.wait_heavy(settings.state, hticket, heavy_record, keys, settings.poll, opts.fail_on_timeout, opts.max_wait, effective_rank, fmt_secs, NOTICE_SECONDS)
    finally:
        hticket.remove()
    return outcome, heavy_record


def _acquire_slot(settings: Settings, opts: Options, me: Proc, keys: set[tuple[int, int]], record: JsonObj, need: float, rank: int) -> tuple[int, int] | str | None:
    ticket = Ticket(settings, {"pid": me.pid, "rank": rank, "arrived": time.time(), "repo": record["repo"], "class": record["class"], "estimate_gib": round(need, 3)})
    threshold = opts.threshold if opts.threshold is not None else settings.cpu_gate_pct
    try:
        return wait_turn(Turn(settings, ticket, need, threshold, keys, record), opts)
    finally:
        ticket.remove()


def _prepare_record(settings: Settings, plan: Plan) -> tuple[JsonObj, float, int]:
    repo = repo_name()
    division = os.environ.get("AGENT_OPS_DIVISION") or None
    rank = priority_rank(load_toml(settings.priority_config), repo, division)
    mem = meminfo_gib(settings.meminfo)
    key = f"{repo}|{plan.cls}"
    need = estimate_gib(settings, key, mem[1] if mem else None)
    record: JsonObj = {"repo": repo, "division": division, "class": plan.cls, "key": key, "rank": rank, "estimate_gib": round(need, 3), "rss_gib": 0.0, "started": time.time()}
    if plan.anchor is not None:
        record |= {"mode": "anchored", "anchor_pid": plan.anchor.pid, "anchor_start": plan.anchor.start}
    elif plan.claim_owner is not None:
        record |= {"mode": "claim", "claim_pid": plan.claim_owner.pid, "claim_start": plan.claim_owner.start}
    return record, need, rank


def _close_fd(fd: int | None) -> None:
    if fd is not None:
        os.close(fd)


def _acquire_and_spawn(
    settings: Settings,
    opts: Options,
    me: Proc,
    keys: set[tuple[int, int]],
    record: JsonObj,
    need: float,
    rank: int,
    heavy_fd: int | None,
    heavy_record: JsonObj | None,
) -> int:
    try:
        got = _acquire_slot(settings, opts, me, keys, record, need, rank)
    except BaseException:
        _close_fd(heavy_fd)
        raise
    if got is None or isinstance(got, str):
        _close_fd(heavy_fd)
        return 124 if got is None else finish_call(opts.command)
    spawn_holder(settings, got[0], got[1], record, heavy_fd, heavy_record)
    return finish_call(opts.command)


def queue_and_run(settings: Settings, opts: Options, me: Proc, chain: Sequence[Proc]) -> int:
    keys = {me.key, *(p.key for p in chain)}
    if heavy_lane.reentered_heavy(settings.state, keys) if opts.lane == "heavy" else reentered(settings, keys):
        return finish_call(opts.command)
    plan = plan_anchor(me, chain, opts.command)
    if plan.anchor is None and plan.claim_owner is None:
        return 0
    record, need, rank = _prepare_record(settings, plan)
    if plan.anchor is not None and opts.lane != "heavy" and take_over_claim(settings, keys, plan, record):
        return finish_call(opts.command)
    heavy_fd: int | None = None
    heavy_record: JsonObj | None = None
    if opts.lane == "heavy":
        outcome, heavy_record = _acquire_heavy(settings, opts, me, keys, record, rank)
        if outcome is None or isinstance(outcome, str):
            return 124 if outcome is None else finish_call(opts.command)
        heavy_fd = outcome
    return _acquire_and_spawn(settings, opts, me, keys, record, need, rank, heavy_fd, heavy_record)


def main(argv: Sequence[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    mode = args.pop(0) if args and args[0] in {"wait", "status", "release"} else "wait"
    if mode == "release" and (not args or not args[0].startswith("-")):
        args.insert(0, "--release")
    try:
        opts = parse_args(args)
    except UsageError as exc:
        print(f"wait-for-cpu: {exc}", file=sys.stderr)
        print(USAGE, end="", file=sys.stderr)
        return 2
    if opts is None:
        return 0
    if mode == "status":
        opts.status = True
    if mode == "release" and opts.release_slot is None and opts.lane == "heavy":
        opts.release_heavy = True
    try:
        return cmd_wait(opts)
    except LoadUnreadableError as exc:
        print(f"wait-for-cpu: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
