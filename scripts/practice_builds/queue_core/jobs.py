"""Run one command or recipe through the queue."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .anchors import plan_anchor
from .estimates import estimate_gib
from .heavy_lane import HeavyTurn, new_heavy_ticket, reentered_heavy, wait_heavy
from .lease import HeavyLease, Lease, spawn_holder
from .line import Patience
from .priority import priority_rank, repo_name
from .settings import load_toml, meminfo_gib
from .slots import reentered, take_over_claim
from .state_files import Ticket
from .waiting import Turn, wait_turn

if TYPE_CHECKING:
    from collections.abc import Sequence
    from types import FrameType

    from .anchors import Plan
    from .options import Options
    from .processes import Proc
    from .settings import Settings
    from .state_files import JsonObj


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


@dataclass(frozen=True)
class Job:
    """One call that waits for a slot: who asks, for which work, and with what priority."""

    settings: Settings
    opts: Options
    me: Proc
    keys: set[tuple[int, int]]
    record: JsonObj
    need: float
    rank: int

    def patience(self) -> Patience:
        return Patience(self.settings.poll, self.opts.fail_on_timeout, self.opts.max_wait)

    def ticket_info(self) -> JsonObj:
        return {"pid": self.me.pid, "rank": self.rank, "arrived": time.time(), "repo": self.record["repo"]}


def _acquire_heavy(job: Job) -> HeavyLease | str | None:
    record = job.record
    heavy_record: JsonObj = {
        "repo": record["repo"],
        "cls": record["class"],
        "mode": record["mode"],
        "anchor_pid": record.get("anchor_pid"),
        "anchor_start": record.get("anchor_start"),
        "started": time.time(),
    }
    state = job.settings.state
    ticket = new_heavy_ticket(state, {**job.ticket_info(), "cls": record["class"]})
    try:
        outcome = wait_heavy(HeavyTurn(state, ticket, heavy_record, job.keys), job.patience())
    finally:
        ticket.remove()
    return HeavyLease(outcome, heavy_record) if isinstance(outcome, int) else outcome


def _acquire_slot(job: Job) -> tuple[int, int] | str | None:
    settings = job.settings
    ticket = Ticket(settings.state, {**job.ticket_info(), "class": job.record["class"], "estimate_gib": round(job.need, 3)})
    threshold = job.opts.threshold if job.opts.threshold is not None else settings.cpu_gate_pct
    try:
        return wait_turn(Turn(settings, ticket, job.need, threshold, job.keys, job.record), job.patience())
    finally:
        ticket.remove()


def _prepare_record(settings: Settings, plan: Plan) -> tuple[JsonObj, float, int]:
    repo = repo_name()
    division = os.environ.get("AGENT_OPS_DIVISION") or None
    rank = priority_rank(load_toml(settings.priority_config, {}, "using no project priorities"), repo, division)
    mem = meminfo_gib(settings.meminfo)
    key = f"{repo}|{plan.cls}"
    need = estimate_gib(settings, key, mem[1] if mem else None)
    record: JsonObj = {"repo": repo, "division": division, "class": plan.cls, "key": key, "rank": rank, "estimate_gib": round(need, 3), "rss_gib": 0.0, "started": time.time()}
    if plan.anchor is not None:
        record |= {"mode": "anchored", "anchor_pid": plan.anchor.pid, "anchor_start": plan.anchor.start}
    elif plan.claim_owner is not None:
        record |= {"mode": "claim", "claim_pid": plan.claim_owner.pid, "claim_start": plan.claim_owner.start}
    return record, need, rank


def _acquire_and_spawn(job: Job, heavy: HeavyLease | None) -> int:
    got: tuple[int, int] | str | None = None
    try:
        got = _acquire_slot(job)
    finally:
        if heavy is not None and not isinstance(got, tuple):
            os.close(heavy.lock_fd)
    if isinstance(got, tuple):
        spawn_holder(job.settings, Lease(got[0], got[1], job.record, heavy))
    return 124 if got is None else finish_call(job.opts.command)


def queue_and_run(settings: Settings, opts: Options, me: Proc, chain: Sequence[Proc]) -> int:
    """Take a slot, and the heavy lane when asked, then run the command or leave the slot to its anchor."""
    keys = {me.key, *(p.key for p in chain)}
    wants_heavy = opts.lane == "heavy"
    if reentered_heavy(settings.state, keys) if wants_heavy else reentered(settings, keys):
        return finish_call(opts.command)
    plan = plan_anchor(me, chain, opts.command)
    if plan.anchor is None and plan.claim_owner is None:
        return 0
    record, need, rank = _prepare_record(settings, plan)
    if plan.anchor is not None and not wants_heavy and take_over_claim(settings, keys, plan.anchor, record):
        return finish_call(opts.command)
    job = Job(settings, opts, me, keys, record, need, rank)
    heavy = _acquire_heavy(job) if wants_heavy else None
    if wants_heavy and not isinstance(heavy, HeavyLease):
        return 124 if heavy is None else finish_call(opts.command)
    return _acquire_and_spawn(job, heavy if isinstance(heavy, HeavyLease) else None)
