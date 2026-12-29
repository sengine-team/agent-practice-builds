"""Remember peak memory per job class and estimate the next run."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

from .settings import MIN_ESTIMATE_GIB
from .state_files import load_json, locked, write_json

if TYPE_CHECKING:

    from .settings import Settings
    from .state_files import JsonObj

HISTORY = 5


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
