"""The sun's day as short texts and one small array (display-fleet HA-71), computed from the house's place.

A binding `{"sun": "sun.sun", "part": "arc"}` is one of PARTS. Nothing is read from the recorder or a service: the
sun's elevation is astral's, for the latitude and longitude Home Assistant is set to, so a polar day or night draws as
what it is. `arc` is SLOTS samples, one a two-hour slot of the local day, in percent of the highest sun that latitude
can have; `now` is the slot the day stands in. Refreshed when the sun entity changes (at most every 5 minutes) and every
10, which is as often as the elevation moves a bar.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.util import dt as dt_util

from .forecast import DASH
from .sources import Source, refuse_options

if TYPE_CHECKING:
    from .bindings import Binding

PARTS = ("rise", "set", "length", "elevation", "arc", "now")
SLOTS = 12
SLOT_HOURS = 24 // SLOTS
AXIAL_TILT = 23.44  # the highest sun a latitude gets is on its solstice: 90 - |latitude| + tilt


def _elevation(hass: HomeAssistant, at: datetime) -> float:
    import astral.sun  # the observer is built here: HA 2026.2 has no get_astral_observer

    place = astral.Observer(hass.config.latitude, hass.config.longitude, hass.config.elevation)
    return astral.sun.elevation(place, at)


def empty(part: str, args: dict[str, Any] | None = None) -> Any:
    """A part's value before the first read: no arc, no marker, blank texts."""
    return [0] * SLOTS if part == "arc" else 0 if part in ("elevation", "now") else ""


def _clock(at: datetime | None) -> str:
    return DASH if at is None else f"{dt_util.as_local(at):%H:%M}"


def _length(rise: datetime | None, set_: datetime | None, up_at_noon: bool) -> str:
    if rise is None or set_ is None:
        return "24 h" if up_at_noon else "0 h"
    minutes = int(((set_ - rise) % timedelta(days=1)).total_seconds() // 60)
    return f"{minutes // 60} h {minutes % 60:02d} min"


def parts(hass: HomeAssistant, now: datetime) -> dict[str, Any]:
    """Every part for the local day `now` is in."""
    lat = hass.config.latitude
    top = max(1.0, min(90.0, 90 - abs(lat) + AXIAL_TILT))
    start = dt_util.start_of_local_day(now)
    arc = []
    for slot in range(SLOTS):
        degrees = _elevation(hass, start + timedelta(hours=slot * SLOT_HOURS + SLOT_HOURS / 2))
        arc.append(round(max(0.0, min(degrees, top)) / top * 100))
    rise, set_ = get_astral_event_date(hass, "sunrise", now), get_astral_event_date(hass, "sunset", now)
    noon = get_astral_event_date(hass, "noon", now)
    up_at_noon = noon is not None and _elevation(hass, noon) > 0
    return {
        "rise": _clock(rise),
        "set": _clock(set_),
        "length": _length(rise, set_, up_at_noon),
        "elevation": round(_elevation(hass, now)),
        "arc": arc,
        "now": dt_util.as_local(now).hour // SLOT_HOURS,
    }


def options(key: str, spec: dict[str, Any]) -> dict[str, Any]:
    refuse_options(key, "a sun", spec, ())
    return {}


async def read(hass: HomeAssistant, eid: str, bindings: list[Binding], texts: dict[str, str]) -> dict[str, Any]:
    shown = parts(hass, dt_util.now())
    return {b.key: shown[b.part] for b in bindings}


SOURCE = Source("sun", ("sun",), PARTS, timedelta(minutes=10), timedelta(minutes=5), options, empty, read)
