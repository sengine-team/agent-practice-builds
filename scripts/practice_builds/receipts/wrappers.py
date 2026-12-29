"""Read the sandbox wrapper and inner command of one recorded step."""

from __future__ import annotations

from pathlib import Path

TESTER_HOME = "/home/tester"
SYSTEMD_RUN = ["systemd-run", "--machine=tester@.host", "--user", "--pipe", "--wait", "--"]


def split_wrapper(argv: list[str]) -> tuple[str | None, str | None, list[str]]:
    if argv[:2] == ["gui-sandbox", "env-home"] and len(argv) > 4 and argv[4] == "--":
        return "env-home", argv[3], argv[5:]
    if argv[:2] == ["gui-sandbox", "launch"] and len(argv) > 5 and argv[3] == "--home" and argv[5] == "--":
        return "launch", argv[4], argv[6:]
    if argv[:2] == ["gui-sandbox", "exec"] and len(argv) > 3 and argv[3] == "--":
        return "exec", None, argv[4:]
    if argv[: len(SYSTEMD_RUN)] == SYSTEMD_RUN:
        return "systemd-run", TESTER_HOME, argv[len(SYSTEMD_RUN) :]
    return None, None, argv


def is_installer(argv: list[str]) -> bool:
    if argv[:1] in (["sh"], ["bash"]):
        argv = argv[1:]
    return argv[:2] == ["just", "install"] or (bool(argv) and Path(argv[0]).name == "install.sh")


Step = tuple[str | None, str | None, list[str]]


def link_check_ok(inner: list[str], scratch: str, needs_repo: bool) -> bool:
    tail = inner[3:]
    has_repo = len(tail) == 2 and tail[0] == "--repo"
    return inner[:3] == ["check-live-links", "home", scratch] and (has_repo or not (tail or needs_repo))


def launch_ok(step: Step, scratch: str, copy: object) -> bool:
    wrapper, wdir, inner = step
    launched = inner[inner.index("-p") + 1] if "-p" in inner[:-1] else None
    return wrapper == "launch" and wdir == scratch and bool(inner) and Path(inner[0]).name == "quickshell" and launched == copy
