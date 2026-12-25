"""A sensor's last 24 hours as the arrays a history card draws (display-fleet HA-49).

A binding `{"history": "sensor.humidity", "part": "first"}` is one of PARTS: `first` and `second` are the heights of
the older and newer twelve hours' bars, in percent of the graph on one scale, `first_next` and `second_next` each
hour's following hour, the end a line through them is drawn to; `read<k>` is hour k's header line while a
finger is on it ("14:00 · 45 %"); `since` the first hour's time under the graph. The hours are the recorder's hourly
statistics means, and for an hour that has none (a sensor without `state_class`, or the hour still running) the
time-weighted mean of the sensor's state history. Fetched when the screen starts, when the sensor changes at most every
5 minutes and every 5 minutes; the panel never asks, and a finger on the graph is the panel's alone (UI-91).
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
import math
from typing import Any

HOURS = 24
HALF = HOURS // 2  # a repeat holds 16 at most: the bars are two runs of 12
STATS = ("low", "high", "range", "change")
NEXT = ("first_next", "second_next")  # each hour's following hour, so a line joins the two (the last hour its own)
PARTS = ("first", "second", *NEXT, "since", *STATS, *(f"read{k}" for k in range(HOURS)))
CARD = tuple(p for p in PARTS if p not in ("low", "high", *NEXT))  # the 2x2 tile's: its range line, not the ends
# How the card draws its hours (HA-49): a spec tile's `chart`; the first is the default. The parts each adds to CARD.
CHARTS = ("bars", "line", "columns", "segments", "area")
CHART_PARTS = {"line": NEXT, "columns": ("high",)}
DASH = "–"
FLOOR = 8.0  # the lowest hour's bar, in percent: every hour with a value stays visible beside an outlier


def empty(part: str) -> Any:
    """A part's value before the first fetch: no bars, blank texts."""
    return [0] * HALF if part in ("first", "second", *NEXT) else ""


def as_number(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _ts(v: Any) -> float | None:
    """A recorder row's `start`, a timestamp in seconds or a datetime."""
    if isinstance(v, datetime):
        return v.timestamp()
    return as_number(v)


def means_from_stats(rows: Iterable[dict[str, Any]], start: datetime) -> list[float | None]:
    """The hourly statistics rows' means, by hour from `start`."""
    out: list[float | None] = [None] * HOURS
    t0 = start.timestamp()
    for r in rows or []:
        at, mean = _ts(r.get("start")), as_number(r.get("mean"))
        if at is None or mean is None:
            continue
        k = round((at - t0) / 3600)
        if 0 <= k < HOURS:
            out[k] = mean
    return out


def means_from_states(
    points: Iterable[tuple[float, float | None]], start: datetime, now: datetime
) -> list[float | None]:
    """Time-weighted hour means of a state history: each value holds until the next; a value that is no number (or
    unavailable) holds nothing. `points` are (timestamp, value) in time order, the state at `start` first."""
    t0, t_end = start.timestamp(), now.timestamp()
    area = [0.0] * HOURS
    held = [0.0] * HOURS
    pts = list(points)
    for i, (at, v) in enumerate(pts):
        until = pts[i + 1][0] if i + 1 < len(pts) else t_end
        a, b = max(at, t0), min(until, t_end)
        if v is None or b <= a:
            continue
        k = int((a - t0) // 3600)
        while a < b and k < HOURS:
            edge = min(b, t0 + (k + 1) * 3600)
            if k >= 0:
                area[k] += v * (edge - a)
                held[k] += edge - a
            a, k = edge, k + 1
    return [area[k] / held[k] if held[k] > 0 else None for k in range(HOURS)]


def merged(primary: list[float | None], fallback: list[float | None]) -> list[float | None]:
    """Each hour's statistics mean, else its state-history mean."""
    return [p if p is not None else f for p, f in zip(primary, fallback, strict=True)]


def _text(v: float, digits: int, decimal: str) -> str:
    return f"{v:.{digits}f}".replace(".", decimal)


def parts(
    means: list[float | None], start: datetime, unit: str = "", decimal: str = ".", digits: int | None = None
) -> dict[str, Any]:
    """Every part from 24 hour means starting at `start` (local time).

    One scale from the lowest to the highest mean: the lowest hour's bar is FLOOR percent, the highest 100, so a hot
    outlier stretches the scale and every other hour stays visible; a missing hour is no bar and a dash."""
    seen = [m for m in means if m is not None]
    lo, hi = (min(seen), max(seen)) if seen else (0.0, 1.0)
    if digits is None:  # what a reading of this size shows: 45 %, 1024 W, 21.5 °C, 0.42 kW
        big = max((abs(m) for m in seen), default=0.0)
        digits = 0 if unit == "%" or big >= 100 else 1 if big >= 1 else 2

    def height(m: float | None) -> float:
        if m is None:
            return 0
        if hi - lo < 1e-9:
            return round((FLOOR + 100) / 2, 1)
        return round(FLOOR + (100 - FLOOR) * (m - lo) / (hi - lo), 1)

    heights = [height(m) for m in means]
    following = heights[1:] + heights[-1:]
    out: dict[str, Any] = {"first": heights[:HALF], "second": heights[HALF:], "since": f"{start.hour:02d}:00"}
    out |= {"first_next": following[:HALF], "second_next": following[HALF:]}
    out |= stats(seen, digits, unit, decimal)
    for k, m in enumerate(means):
        at = start + timedelta(hours=k)
        value = DASH if m is None else f"{_text(m, digits, decimal)} {unit}".strip()
        out[f"read{k}"] = f"{at.hour:02d}:00 · {value}"
    return out


def stats(seen: list[float], digits: int, unit: str, decimal: str) -> dict[str, str]:
    """The lowest and highest hour mean and the change from first to last; dashes where none.  @req HA-68"""
    if not seen:
        return dict.fromkeys(STATS, DASH)

    def text(v: float) -> str:
        return _text(v, digits, decimal)

    lo, hi, delta = min(seen), max(seen), seen[-1] - seen[0]
    # A change that rounds to nothing is "0", never "-0.0" or "+0.0".
    shown = "0" if float(_text(delta, digits, ".")) == 0 else text(delta) if delta < 0 else f"+{text(delta)}"
    return {
        "low": f"{text(lo)} {unit}".strip(),
        "high": f"{text(hi)} {unit}".strip(),
        "range": f"{text(lo)}{DASH}{text(hi)} {unit}".strip(),
        "change": f"{shown} {unit}".strip(),
    }


def window(now: datetime) -> tuple[datetime, datetime]:
    """The 24 hours shown: the hour running now and the 23 before it, as (start, end)."""
    top = now.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    return top - timedelta(hours=HOURS), top
