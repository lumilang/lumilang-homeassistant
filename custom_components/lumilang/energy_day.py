"""Today's energy as four short texts (display-fleet HA-73), from Home Assistant's Energy preferences.

A binding `{"energy": "zone.home", "part": "grid"}` is one of PARTS: the kWh since local midnight, summed over the
preferences' meters, as `12.4 kWh`; a dash where the preferences name no meter for it. The zone only names the house.
Home is import + solar + battery out - export - battery in. Tariffs are not read. The recorder's statistics (5 minute
ones for an entity, hourly for an external one) are read every 5 minutes, which is as often as they move.
"""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components.energy.data import async_get_manager
from homeassistant.core import HomeAssistant, valid_entity_id
from homeassistant.util import dt as dt_util

from .forecast import DASH
from .sources import Source, refuse_options

if TYPE_CHECKING:
    from .bindings import Binding

_LOGGER = logging.getLogger(__name__)

PARTS = ("grid", "solar", "home", "export")
EVERY = timedelta(minutes=5)
ROLES = ("grid", "export", "solar", "out", "in")  # a meter's role: battery `out` discharges, `in` charges


def meters(prefs: Any) -> dict[str, list[str]]:
    """The statistic ids the preferences name, by role; both the 2026.2 grid (one source, `flow_from` and `flow_to`
    lists) and the unified one (a source a meter pair) are read."""
    found: dict[str, list[str]] = {r: [] for r in ROLES}
    for src in (prefs or {}).get("energy_sources") or []:
        kind = src.get("type")
        if kind == "grid":
            flows = [*(src.get("flow_from") or []), *(src.get("flow_to") or []), src]
            for f in flows:
                found["grid"] += [f["stat_energy_from"]] if f.get("stat_energy_from") else []
                found["export"] += [f["stat_energy_to"]] if f.get("stat_energy_to") else []
        elif kind == "solar" and src.get("stat_energy_from"):
            found["solar"].append(src["stat_energy_from"])
        elif kind == "battery":
            found["out"] += [src["stat_energy_from"]] if src.get("stat_energy_from") else []
            found["in"] += [src["stat_energy_to"]] if src.get("stat_energy_to") else []
    return {r: list(dict.fromkeys(ids)) for r, ids in found.items()}


def _kwh(value: float, texts: dict[str, str]) -> str:
    return f"{max(value, 0.0):.1f}".replace(".", texts["decimal"]) + " kWh"


def parts(day: dict[str, float], ids: dict[str, list[str]], texts: dict[str, str]) -> dict[str, str]:
    """Every part from the kWh of each statistic since midnight; a dash where its meters are not named."""

    def total(*roles: str) -> float:
        return sum(day.get(i, 0.0) for r in roles for i in ids[r])

    out = {p: DASH for p in PARTS}
    for part, role in (("grid", "grid"), ("solar", "solar"), ("export", "export")):
        if ids[role]:
            out[part] = _kwh(total(role), texts)
    if ids["grid"] or ids["solar"]:
        out["home"] = _kwh(total("grid", "solar", "out") - total("export", "in"), texts)
    if not any(ids.values()):
        out["grid"] = texts["energy_unset"]
    return out


def _since_midnight(hass: HomeAssistant, wanted: set[str]) -> dict[str, float]:
    """The recorder's change of each statistic since local midnight, in kWh; runs in the recorder's thread. An entity's
    is read in 5 minute steps (the hour running now counts), an external statistic's, which has no short-term one, by
    the hour."""
    from homeassistant.components.recorder.statistics import statistics_during_period

    day: dict[str, float] = {}
    for period, ids in (
        ("5minute", {i for i in wanted if valid_entity_id(i)}),
        ("hour", {i for i in wanted if not valid_entity_id(i)}),
    ):
        if ids:
            rows = statistics_during_period(
                hass, dt_util.start_of_local_day(), None, ids, period, {"energy": "kWh"}, {"change"}
            )
            day |= {i: sum(r.get("change") or 0.0 for r in found) for i, found in rows.items()}
    return day


async def read(hass: HomeAssistant, eid: str, bindings: list[Binding], texts: dict[str, str]) -> dict[str, Any] | None:
    """The bindings' values; dashes without Energy preferences or a recorder, None (the rows stay) when a read fails."""
    try:
        ids = meters((await async_get_manager(hass)).data)
        wanted = {i for found in ids.values() for i in found}
        day: dict[str, float] = {}
        if wanted:
            from homeassistant.components.recorder import get_instance

            day = await get_instance(hass).async_add_executor_job(_since_midnight, hass, wanted)
    except KeyError as err:  # no recorder
        _LOGGER.debug("no recorder: %s", err)
        ids, day = meters(None), {}
    except Exception as err:  # a storage or database fault in a background refresh
        _LOGGER.debug("today's energy not read this time: %s", err)
        return None
    shown = parts(day, ids, texts)
    return {b.key: shown[b.part] for b in bindings}


def options(key: str, spec: dict[str, Any]) -> dict[str, Any]:
    refuse_options(key, "today's energy", spec, ())
    return {}


SOURCE = Source("energy", ("zone",), PARTS, EVERY, EVERY, options, lambda part, args: DASH, read)
