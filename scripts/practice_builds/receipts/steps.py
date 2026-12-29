"""Check that a receipt's recorded steps prove an isolated install."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .wrappers import TESTER_HOME, is_installer, launch_ok, link_check_ok, split_wrapper

if TYPE_CHECKING:
    from typing import Any

    from .store import Receipt
    from .wrappers import Step

GUI_KINDS = ("omarchy-plugin", "host-config")
REQUIRED_STEPS = {
    "omarchy-plugin": ("install", "link-check", "launch", "validate"),
    "systemd-user": ("install", "link-check", "unit-start"),
    "host-config": ("install", "link-check"),
    "cli": ("install", "link-check", "smoke"),
}


def wrapper_problems(receipt: Receipt, kind: str) -> tuple[list[str], dict[str, list[Step]]]:
    problems: list[str] = []
    steps: dict[str, list[Step]] = {}
    for cmd in receipt.get("commands", []):
        step = split_wrapper([str(a) for a in cmd.get("argv", [])])
        steps.setdefault(str(cmd.get("step")), []).append(step)
        if cmd.get("exit") != 0:
            problems.append(f"failed: step {cmd.get('step')} exited {cmd.get('exit')}")
        if (kind in GUI_KINDS) == (step[0] == "systemd-run"):
            where = "uses the container wrapper in a gui-sandbox" if kind in GUI_KINDS else "does not run in the tester container for a"
            problems.append(f"rejected: step {cmd.get('step')} {where} {kind} receipt")
    problems += [f"missing step: {s}" for s in REQUIRED_STEPS[kind] if s not in steps]
    return problems, steps


def install_problems(steps: list[Step], kind: str) -> tuple[list[str], str]:
    problems: list[str] = []
    scratch = TESTER_HOME
    for wrapper, wdir, inner in steps:
        if kind in GUI_KINDS and wrapper != "env-home":
            problems.append("rejected: install does not run under gui-sandbox env-home")
        if not is_installer(inner):
            problems.append("rejected: install does not run the repo's installer")
        scratch = wdir or scratch
    return problems, scratch


def check_steps(receipt: Receipt, kind: str) -> list[str]:
    problems, steps = wrapper_problems(receipt, kind)
    more, scratch = install_problems(steps.get("install", []), kind)
    problems += more
    plugin = kind == "omarchy-plugin"
    if not all(link_check_ok(inner, scratch, plugin) for _, _, inner in steps.get("link-check", [])):
        problems.append(f"rejected: link-check is not check-live-links home {scratch}" + (" --repo <repo>" if plugin else ""))
    source: dict[str, Any] = receipt.get("runtime_source") or {}
    if plugin and not source.get("copy"):
        problems.append("rejected: runtime_source.copy is missing")
    if not all(launch_ok(step, scratch, source.get("copy")) for step in steps.get("launch", [])):
        problems.append("rejected: launch is not quickshell -p <runtime copy> under gui-sandbox launch --home <scratch>")
    if any(inner[:3] != ["omarchy", "plugin", "validate"] for _, _, inner in steps.get("validate", [])):
        problems.append("rejected: validate does not run omarchy plugin validate")
    return problems
