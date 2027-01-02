"""A measured value as Home Assistant writes it, in two parts: its number (`as: reading`) and its unit (`as: unit`). The
glass draws the number large with digits alone, and where a line is short it is the unit that goes."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import math
from typing import Any

from .values import decimals

# A unit's own larger steps: a reading of a million or more moves up them before it takes a k, M, G or T.
LADDERS = (("W", "kW", "MW", "GW", "TW"), ("Wh", "kWh", "MWh", "GWh", "TWh"), ("B", "kB", "MB", "GB", "TB"))
BIG = 1_000_000  # from here a reading is shown at 4 significant digits, so it keeps its unit on a tile
SMALL = 0.00001  # below this (not 0) as 1,23e-06: more zeros would not fit


def parts(
    raw: Any, attributes: Mapping[str, Any], domain: str, attribute: str | None, rounded: Callable[[], str]
) -> tuple[str, str]:
    """The number and the unit of a state or an `attribute`; a state that is no number is a word, in the unit's place.
    `rounded`: the state as Home Assistant rounds it."""
    try:
        value = float(raw)
    except (TypeError, ValueError):
        value = math.nan
    if not math.isfinite(value):
        return "", "" if attribute or raw is None else str(raw)
    unit = "" if attribute else str(attributes.get("unit_of_measurement") or "")
    if attribute:
        text = f"{round(value, 1):g}"
    elif abs(value) >= BIG:
        for ladder in LADDERS:
            while unit in ladder[:-1] and abs(value) >= 1000:
                value, unit = value / 1000, ladder[ladder.index(unit) + 1]
        size = ""
        for size_up in "kMGT":
            if abs(value) >= 1000:
                value, size = value / 1000, size_up
        text = f"{value:.4g}{size}"
    elif 0 < abs(value) < SMALL:
        text = f"{value:.2e}"
    elif domain in ("number", "input_number") and (n := decimals(attributes.get("step", 1))) is not None:
        text = f"{value:.{n}f}"  # at its step's decimals, as Home Assistant's own page: 30 for a step of 1
    else:
        text = rounded()
    return text, unit


def said(what: str, number: str, unit: str, mark: str, percent: str) -> str:
    """One of the parts as the language sets it: its decimal mark, and a share with its sign at the number."""
    if unit == "%":
        number, unit = number and percent.replace("{n}", number), ""
    return number.replace(".", mark) if what == "reading" else unit
