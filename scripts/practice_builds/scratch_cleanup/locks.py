"""PID file, flock, and Unix socket liveness checks for clean-scratch; never deletes."""

from __future__ import annotations

import errno
import os
import socket
import stat
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path

PID_NAMES = frozenset({"lock", ".lock", "pid", ".pid"})
MAX_PID_FILE_BYTES = 64
MAX_WINDOWS_PID = 0xFFFFFFFF


def _windows_pid_alive(pid: int) -> bool:
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.restype = ctypes.c_void_p
    kernel32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if not handle:
        return ctypes.get_last_error() == 5
    try:
        code = ctypes.c_ulong()
        if not kernel32.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code)):
            return True
        return code.value == 259
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def pid_alive(pid: int) -> bool:
    """Signal 0 probes on POSIX; on Windows os.kill would terminate the process, so ask the kernel."""
    if pid <= 0:
        return False
    if os.name == "nt":
        return pid <= MAX_WINDOWS_PID and _windows_pid_alive(pid)
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, OverflowError, ValueError):
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def read_pid(path: Path) -> int | None:
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PID_FILE_BYTES:
            return None
        text = path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return None
    pid = int(text) if text.isascii() and text.isdecimal() else 0
    return pid if pid > 0 else None


def pid_name(name: str) -> bool:
    return name in PID_NAMES or name.endswith(".pid")


def lock_name(name: str) -> bool:
    return pid_name(name) or name.endswith(".lock")


def lock_files(root: Path) -> list[Path]:
    try:
        entries = list(root.iterdir())
    except OSError:
        return []
    return [entry for entry in entries if lock_name(entry.name)]


def socket_live(path: Path) -> bool:
    if not hasattr(socket, "AF_UNIX"):
        return False
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        sock.settimeout(0.05)
        sock.connect(str(path))
    except TimeoutError:
        return True
    except OSError as exc:
        return exc.errno not in {errno.ECONNREFUSED, errno.ENOENT, errno.ENOTSOCK, errno.ECONNRESET}
    else:
        return True
    finally:
        sock.close()


def try_exclusive_lock(path: Path) -> int | None:
    if os.name != "posix":
        return -1
    try:
        import fcntl
    except ImportError:
        return -1
    try:
        fd = os.open(path, os.O_RDONLY)
    except OSError:
        return -1
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        os.close(fd)
        return None
    return fd


def release_lock(fd: int | None) -> None:
    if fd is None or fd < 0:
        return
    try:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)
    except (ImportError, OSError):
        pass
    os.close(fd)


def flock_busy(path: Path) -> bool:
    fd = try_exclusive_lock(path)
    if fd is None:
        return True
    release_lock(fd)
    return False


def lock_reason(path: Path, *, check_lock: bool) -> str | None:
    if check_lock and flock_busy(path):
        return "active-lock"
    if pid_name(path.name):
        pid = read_pid(path)
        if pid is not None and pid_alive(pid):
            return "active-pid"
    return None
