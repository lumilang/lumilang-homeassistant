"""Where a person is, as three short texts (display-fleet HA-72): the zone, the distance from home and since when.

A binding `{"person": "person.anna", "part": "zone"}` is one of PARTS. The person's coordinates and GPS accuracy are
read here and never leave it: a wall shows a zone name, a rounded distance and a time of day. The time is the moment
the zone changed, not an age, since nothing ticks the panel (HA-40). Read when the screen starts, when the person's
state changes (at most once a minute) and every half hour, the distance moving with the position between zone changes.
"""

from __future__ import annotations

from datetime import timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_HOME, STATE_NOT_HOME, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util
from homeassistant.util.location import distance
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from .forecast import DASH, drawable
from .sources import Source, refuse_options

if TYPE_CHECKING:
    from .bindings import Binding

PARTS = ("zone", "distance", "since")
CUT = 24  # characters of a zone's name
METRES_PER_MILE = 1609.344


def distance_text(metres: float, miles: bool, decimal: str) -> str:
    """A distance as a glance needs it: 800 m, 4.2 km, 38 km (0.3 mi, 4.2 mi, 38 mi)."""
    if miles:
        value, unit = metres / METRES_PER_MILE, "mi"
    elif metres < 1000:
        return f"{round(metres / 100) * 100} m" if metres >= 100 else "< 100 m"
    else:
        value, unit = metres / 1000, "km"
    text = f"{value:.1f}" if value < 10 else f"{value:.0f}"
    return f"{text.replace('.', decimal)} {unit}"


def _zone(state: State, words: dict[str, str]) -> str:
    name = words.get(state.state) or {STATE_HOME: "Home", STATE_NOT_HOME: "Away"}.get(state.state, state.state)
    name = " ".join(name.split())
    name = name if drawable(name) else DASH
    return name if len(name) <= CUT else name[: CUT - 1].rstrip() + "…"


def parts(hass: HomeAssistant, state: State | None, words: dict[str, str], texts: dict[str, str]) -> dict[str, str]:
    """Every part: a dash for a person who is unknown or unavailable, a blank distance at home."""
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return dict.fromkeys(PARTS, DASH)
    at = dt_util.as_local(state.last_changed)
    day = "" if at.date() == dt_util.now().date() else texts["weekdays"].split()[at.weekday()] + " "
    out = {"zone": _zone(state, words), "distance": DASH, "since": f"{day}{at:%H:%M}"}
    if state.state == STATE_HOME:
        out["distance"] = ""
        return out
    lat, lon = state.attributes.get("latitude"), state.attributes.get("longitude")
    if isinstance(lat, int | float) and isinstance(lon, int | float):
        metres = distance(hass.config.latitude, hass.config.longitude, lat, lon)  # hass.config.distance is in km
        if metres is not None:
            miles = hass.config.units is US_CUSTOMARY_SYSTEM
            out["distance"] = distance_text(metres, miles, texts["decimal"])
    return out


def options(key: str, spec: dict[str, Any]) -> dict[str, Any]:
    refuse_options(key, "a person", spec, ())
    return {}


async def read(hass: HomeAssistant, eid: str, bindings: list[Binding], texts: dict[str, str]) -> dict[str, Any]:
    from .bindings import state_words  # a cycle otherwise

    shown = parts(hass, hass.states.get(eid), state_words(hass, "person"), texts)
    return {b.key: shown[b.part] for b in bindings}


SOURCE = Source(
    "person",
    ("person",),
    PARTS,
    timedelta(minutes=30),
    timedelta(minutes=1),
    options,
    lambda part, args: "",
    read,
)
