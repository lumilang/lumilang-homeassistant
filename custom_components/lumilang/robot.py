"""A vacuum's or lawn mower's state and battery as two short texts (display-fleet HA-75), and the services it takes.

A binding `{"vacuum": "vacuum.robot", "part": "state"}` is one of PARTS: the state in Home Assistant's own words, or
the battery as `87%`. The battery is the `battery_entity` the binding names, else the robot's own `battery_level`
(older Home Assistants), else the battery sensor on the robot's device; a dash where there is none. Read from the state
machine when the robot's state moves and every 5 minutes, which is when a battery sensor of its own is read.
"""

from __future__ import annotations

from datetime import timedelta
import math
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .agenda import clean
from .forecast import DASH
from .sources import Source, refuse_options

if TYPE_CHECKING:
    from .bindings import Binding

PARTS = ("state", "battery")
# Per domain, each key's verb, its service, the supported_features bit that offers it and the states it already is.
KEYS = {
    "vacuum": (
        ("go", "start", 8192, ("cleaning",)),
        ("stop", "pause", 4, ("paused",)),
        ("dock", "return_to_base", 16, ("docked", "returning")),
    ),
    "lawn_mower": (
        ("go", "start_mowing", 1, ("mowing",)),
        ("stop", "pause", 2, ("paused",)),
        ("dock", "dock", 4, ("docked",)),
    ),
}


def _percent(value: Any) -> int | None:
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    return round(n) if math.isfinite(n) and 0 <= n <= 100 else None


def _sibling(hass: HomeAssistant, eid: str) -> str | None:
    """The battery sensor on the robot's own device, if the registry has one."""
    registry = er.async_get(hass)
    if (entry := registry.async_get(eid)) is None or entry.device_id is None:
        return None
    for other in er.async_entries_for_device(registry, entry.device_id):
        if other.domain == "sensor" and (other.device_class or other.original_device_class) == "battery":
            return other.entity_id
    return None


def battery(hass: HomeAssistant, eid: str, named: str | None) -> int | None:
    st = hass.states.get(eid)
    if named is None and (own := _percent(st.attributes.get("battery_level") if st else None)) is not None:
        return own
    other = hass.states.get(named or _sibling(hass, eid) or "")
    return _percent(other.state) if other is not None else None


def parts(hass: HomeAssistant, eid: str, named: str | None, texts: dict[str, str]) -> dict[str, str]:
    from .bindings import state_words  # bindings imports this module

    st = hass.states.get(eid)
    if st is None or st.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):  # in HA's words, as a tile says them
        word = "not_found" if st is None else st.state
        return {"state": texts[word], "battery": DASH}
    word = state_words(hass, eid.split(".")[0]).get(st.state) or st.state.replace("_", " ").capitalize()
    level = battery(hass, eid, named)
    return {"state": clean(word), "battery": DASH if level is None else texts["percent"].replace("{n}", str(level))}


def options(key: str, spec: dict[str, Any]) -> dict[str, Any]:
    refuse_options(key, "a robot", spec, ("battery_entity",))
    return {"battery_entity": spec.get("battery_entity")}


async def read(hass: HomeAssistant, eid: str, bindings: list[Binding], texts: dict[str, str]) -> dict[str, Any]:
    return {b.key: parts(hass, eid, b.args["battery_entity"], texts)[b.part] for b in bindings}


SOURCE = Source(
    "vacuum",
    ("vacuum", "lawn_mower"),
    PARTS,
    timedelta(minutes=5),
    timedelta(0),
    options,
    lambda part, args: DASH,
    read,
)
