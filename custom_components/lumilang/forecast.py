"""A weather entity's daily forecast as the arrays a week tile draws (display-fleet HA-44).

Home Assistant has had no `forecast` attribute since 2024.3: the forecast comes from `weather.get_forecasts`. A
binding `{"forecast": "weather.home", "part": "highs", "days": 7}` is one of PARTS for the first `days` days; every
part of an entity comes from one call, made when the screen starts, when the entity changes and every half hour.
The panel never asks: it draws what it was last sent, and the declared defaults until then.

`{"forecast": "weather.home", "type": "hourly", "part": "pos", "hours": 12, "offset": 12}` is one of HOURLY_PARTS for
`hours` of the next 24 hours from the one running now (display-fleet HA-66): the temperature curve and the rain, each
hour one element, all on the scale of the whole 24 hours so two halves of a day line up. The hourly forecast is asked
only for when a binding wants it, and only of an entity that advertises it.
"""

from __future__ import annotations

from datetime import date, datetime
import math
from typing import Any

from homeassistant.util import dt as dt_util

PARTS = ("days", "glyphs", "highs", "lows", "pos", "size", "has")
MAX_DAYS = 7
DASH = "–"


def empty(part: str, n: int) -> list[Any]:
    """A part's value with no forecast: blank columns, no bars."""
    return [50 if part == "pos" else 0 if part in ("size", "has") else ""] * n


def _num(v: Any) -> float | None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def _date(v: Any) -> date | None:
    if not isinstance(v, str):
        return None
    try:
        if (at := dt_util.parse_datetime(v)) is not None:
            return dt_util.as_local(at).date()
        return dt_util.parse_date(v)
    except ValueError:  # a date that is no date: the day keeps its place, unnamed
        return None


def _deg(v: float | None) -> str:
    return DASH if v is None else f"{math.floor(v + 0.5)}°"


def parts(
    forecast: Any, n: int, today: date, names: list[str] | None = None, glyphs: dict[str, str] | None = None
) -> dict[str, list[Any]]:
    """Every part for the first `n` days from `today`; `names` are Today and Monday..Sunday.

    `pos` and `size` place each day's bar in percent of its track, top down, on one scale running from the
    highest high to the lowest low of the days shown: a day missing one end is a dot at the other (`size` 0). `has`
    is 2 for a day with a bar or a dot, 1 for one missing both ends (its sky alone), 0 past the forecast's days."""
    names = names or ["Today", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    days: list[tuple[date | None, float | None, float | None, Any]] = []
    for f in forecast if isinstance(forecast, list) else []:
        if not isinstance(f, dict):
            continue
        d = _date(f.get("datetime"))
        if d is not None and d < today:  # a provider's yesterday
            continue
        hi, lo = _num(f.get("temperature")), _num(f.get("templow"))
        if hi is not None and lo is not None and lo > hi:
            hi, lo = lo, hi
        days.append((d, hi, lo, f.get("condition")))
        if len(days) == n:
            break
    seen = [v for _, hi, lo, _ in days for v in (hi, lo) if v is not None]
    top, bottom = (max(seen), min(seen)) if seen else (1.0, 0.0)
    if top - bottom < 1:  # one temperature all week: the bars sit mid-track
        top, bottom = (top + bottom) / 2 + 0.5, (top + bottom) / 2 - 0.5

    def y(v: float) -> float:
        return round((top - v) * 100 / (top - bottom), 2)

    out = {p: empty(p, n) for p in PARTS}
    for i, (d, hi, lo, cond) in enumerate(days):
        out["days"][i] = "" if d is None else names[0] if d == today else names[1 + d.weekday()]
        out["glyphs"][i] = (glyphs or {}).get(str(cond)) or (glyphs or {}).get("exceptional", "")
        out["highs"][i], out["lows"][i], out["has"][i] = _deg(hi), _deg(lo), 1
        if hi is None and lo is None:
            continue
        a, b = y(hi if hi is not None else lo), y(lo if lo is not None else hi)  # type: ignore[arg-type]
        out["pos"][i], out["size"][i], out["has"][i] = round((a + b) / 2, 2), round(b - a, 2), 2
    return out


HOURLY_PARTS = (
    "ticks",
    "pos",
    "jump",
    "has",
    "rain",
    "wet",
    "top",
    "bottom",
    "total",
    "chance",
    "title",
    "scale",
    "mark",
)
WINDOW = 24  # the hours one scale covers, from the hour running now
TICK_EVERY = 3  # a label on each local hour that is a multiple of this
RAIN_FULL = 5.0  # mm an hour that fills the rain track, unless the window rains harder
RAIN_FLOOR = 16  # percent: any rain, or a chance of it, is a bar this tall at least
SURE = 50  # percent chance from which a bar is solid; below it an outline
STUB = 30  # percent chance that earns an outline stub when the provider names no amount
MM = {"mm": 1.0, "cm": 10.0, "in": 25.4}
HOURLY_SCALARS = ("top", "bottom", "total", "chance", "title", "scale", "mark")
DRAWABLE = frozenset("–—‘’‚“”•…€")  # beside Basic Latin and Latin-1, what the panel's faces draw (glyphcheck.py)


def hourly_empty(part: str, n: int) -> Any:
    """A part's value with no hourly forecast: no dots, no bars, blank texts."""
    if part == "mark":  # 0 sits under the document's hide threshold: no reference line
        return 0
    if part in HOURLY_SCALARS:
        return ""
    return [50 if part == "pos" else "" if part == "ticks" else 0] * n


def hourly_slice(part: str, window: dict[str, Any], hours: int, offset: int) -> Any:
    """`hours` elements of an array part from hour `offset`; a scalar part whole."""
    v = window[part]
    return v if part in HOURLY_SCALARS else v[offset : offset + hours]


def _pct(v: Any) -> float | None:
    n = _num(v)
    return None if n is None or not 0 <= n <= 100 else n


def _hour_slot(v: Any, start: datetime) -> int | None:
    """Which hour from `start` a provider's `datetime` is, None when it is no time or is the provider's past."""
    if not isinstance(v, str):
        return None
    try:
        at = dt_util.parse_datetime(v)
    except ValueError:
        return None
    if at is None:
        return None
    k = round((at.timestamp() - start.timestamp()) / 3600)
    return k if 0 <= k < WINDOW else None


def drawable(text: str) -> bool:
    """Whether every character is in the panel's faces: Basic Latin, Latin-1 less its soft hyphen, a few punctuation."""
    return all(0x20 <= (c := ord(ch)) < 0x7F or (0xA0 <= c <= 0xFF and c != 0xAD) or ch in DRAWABLE for ch in text)


def _figure(value: float, places: int, decimal: str) -> str:
    return f"{round(value, places):g}".replace(".", decimal)


def hourly_parts(
    forecast: Any, now: datetime, precipitation_unit: str = "mm", decimal: str = ".", title: str = ""
) -> dict[str, Any]:
    """Every hourly part for the 24 hours from the one running at `now`, each array 24 long.

    `pos` is the temperature's height in percent of its track, top down, on one scale from the window's highest to its
    lowest (`has` 1 for an hour with one, else 0 and a mid value); `jump` is the previous hour's `pos` less this one's,
    for the vertical that joins two steps (0 where either hour has no temperature, and at the first). `rain` is the
    bar's height in percent of its track: the hour's amount against RAIN_FULL mm, or the window's heaviest hour when
    that rains harder, never under RAIN_FLOOR for an hour with rain; `wet` is 0 for none, 2 for a bar that is sure (a
    chance of SURE percent or more, or none stated) and 1 for one that is only a chance. An hour with no amount but a
    chance of STUB percent or more is a short outline bar. `ticks` is the local hour on each multiple of TICK_EVERY
    that has data. `top` and `bottom` are the window's highest and lowest temperature, `total` its rain in
    `precipitation_unit` and `chance` its highest chance, each blank when the provider states none; `title` is the
    caller's own words for the chart ("Next 24 hours" in the language of the house). `scale` names the amount that
    fills the rain track in `precipitation_unit` an hour ("5 mm/h", the window's heaviest hour when above RAIN_FULL);
    `mark` is the height in percent of a bar of 1 mm an hour on that track: 100 over the full amount in mm."""
    start = dt_util.as_local(now).replace(minute=0, second=0, microsecond=0)
    temp: list[float | None] = [None] * WINDOW
    amount: list[float | None] = [None] * WINDOW
    chance: list[float | None] = [None] * WINDOW
    for f in forecast if isinstance(forecast, list) else []:
        k = _hour_slot(f.get("datetime"), start) if isinstance(f, dict) else None
        if k is None:
            continue
        temp[k], chance[k] = _num(f.get("temperature")), _pct(f.get("precipitation_probability"))
        a = _num(f.get("precipitation"))
        amount[k] = None if a is None or a < 0 else a * MM.get(precipitation_unit, 1.0)
    seen = [t for t in temp if t is not None]
    top, bottom = (max(seen), min(seen)) if seen else (1.0, 0.0)
    if top - bottom < 1:  # one temperature all day: the curve sits mid-track
        top, bottom = (top + bottom) / 2 + 0.5, (top + bottom) / 2 - 0.5
    full = max([RAIN_FULL, *(a for a in amount if a is not None)])
    out: dict[str, Any] = {p: hourly_empty(p, WINDOW) for p in HOURLY_PARTS}
    for k in range(WINDOW):
        t, a, c = temp[k], amount[k], chance[k]
        if t is not None:
            out["pos"][k], out["has"][k] = round((top - t) * 100 / (top - bottom), 2), 1
            if k and out["has"][k - 1]:
                out["jump"][k] = round(out["pos"][k - 1] - out["pos"][k], 2)
        if a is not None and a > 0:
            out["rain"][k] = max(RAIN_FLOOR, min(100, round(a * 100 / full)))
            out["wet"][k] = 2 if c is None or c >= SURE else 1
        elif c is not None and c >= STUB:
            out["rain"][k], out["wet"][k] = RAIN_FLOOR, 1
        if t is not None or a is not None or c is not None:
            hour = dt_util.as_local(dt_util.utc_from_timestamp(start.timestamp() + 3600 * k)).hour
            out["ticks"][k] = f"{hour:02d}" if hour % TICK_EVERY == 0 else ""
    out["top"], out["bottom"] = (_deg(max(seen)), _deg(min(seen))) if seen else ("", "")
    amounts = [a for a in amount if a is not None]
    unit_mm = MM.get(precipitation_unit, 1.0)
    if amounts:
        out["total"] = f"{_figure(sum(amounts) / unit_mm, 1, decimal)} {precipitation_unit}"
    out["scale"] = f"{_figure(full / unit_mm, 1 if unit_mm == 1 else 2, decimal)} {precipitation_unit}/h"
    out["mark"] = round(100 / full, 2)
    peak = [c for c in chance if c is not None]
    out["chance"] = f"{round(max(peak))} %" if peak else ""
    out["title"] = title
    return out
