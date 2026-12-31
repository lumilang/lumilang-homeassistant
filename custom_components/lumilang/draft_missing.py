"""What a wish needs and Assist may not see: found here, by Home Assistant, for the person who asked.

The AI says only which kind of device was not in its list. The entities that could be meant are looked up from the
registries and go to the administrator's page, never to the AI. Exposing one is Home Assistant's own command
(`homeassistant/expose_entity`), sent when the person presses the button."""  # @req HA-292

from __future__ import annotations

import re
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant, State, callback, split_entity_id
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
import voluptuous as vol

from . import asking
from .const import DOMAIN
from .controls import SAFETY

ASSISTANT = "conversation"
# The kinds an answer may say it lacks, as Home Assistant's domains; `device` is any other, which nothing is found for.
KINDS = ("camera", "button", "switch", "light", "sensor", "device")
DOMAINS = {"button": ("button", "input_button"), "sensor": ("sensor", "binary_sensor")}
FOUND_MOST = 50  # rows of one search; how many more there are is said
# What tells where somebody is stands in the list like all else, but never ticked: "a screen for Anna" asks for no such.
PRESENCE = frozenset({"motion", "occupancy", "presence"})
WHEREABOUTS = ("person", "device_tracker")
GUARDS = frozenset(
    {"carbon_monoxide", "door", "garage_door", "gas", "lock", "opening", "safety", "smoke", "tamper", "window"}
)
# A kind, not a name: "with a camera" does not mean the one entity called "Camera".
COMMON = frozenset({"button", "camera", "kamera", "licht", "light", "schalter", "sensor", "switch", "taste", "tasten"})
RULE = """# A device that is missing
This replaces the rule on {"cannot"} above. A device the wish needs and the data lacks is never a reason to refuse: \
draw everything the data has, and in the place of what is missing a quiet box with its symbol and the words "Choose a \
camera" (or button, switch, light, sensor, device) in the person's language, with no `on`, no value and no made-up \
entity. Then add the key "missing": a list of what is missing, each one of camera, button, switch, light, sensor, \
device. Answer {"cannot": ...} only if the wish is no screen at all."""


def kinds_of(value: Any) -> list[str]:
    """The kinds an answer says are missing: words of the list only, each once."""
    return [k for k in KINDS if k in value] if isinstance(value, list) else []


def named(name: str, wish: str) -> bool:
    """Whether the wish says this name, as whole words. One word is a name only as written: "volume" is not the device
    "Volume", nor is a word for a kind."""
    if " " not in name:
        if len(name) < 4 or name == name.lower() or name.lower() in COMMON:
            return False
    else:
        name, wish = name.lower(), wish.lower()
    return re.search(rf"(?<!\w){re.escape(name)}(?!\w)", wish) is not None


def _rooms(hass: HomeAssistant, wish: str) -> set[str]:
    """The areas the wish names."""
    return {a.id for a in ar.async_get(hass).async_list_areas() if named(a.name, wish)}


def hidden_named(hass: HomeAssistant, wish: str) -> list[State]:
    """The entities the wish names that Assist may not see. A room's name means the room: "a light in the Garage" does
    not ask for the opener called "Garage"."""
    rooms = {a.name.lower() for a in ar.async_get(hass).async_list_areas()}
    return [
        s
        for s in hass.states.async_all()
        if named(s.name, wish) and s.name.lower() not in rooms and not async_should_expose(hass, ASSISTANT, s.entity_id)
    ]


def _guards(hass: HomeAssistant, state: State, siblings: list[er.RegistryEntry]) -> bool:
    """Whether it opens, locks or guards the home, or belongs to a device that does."""
    if state.attributes.get("device_class") in GUARDS or asking.touched(hass, state.entity_id):
        return True
    return any(
        split_entity_id(e)[0] in SAFETY or asking.asks(hass, e)
        for e in (state.entity_id, *(s.entity_id for s in siblings))
    )


def _in_room(entities: er.EntityRegistry, devices: dr.DeviceRegistry, room: str) -> list[er.RegistryEntry]:
    """The entities of an area: put there themselves, or by their device."""
    own = er.async_entries_for_area(entities, room)
    held = [e for d in dr.async_entries_for_area(devices, room) for e in er.async_entries_for_device(entities, d.id)]
    return own + [e for e in held if e.area_id is None]


def _where(state: State, siblings: list[State]) -> bool:
    """Whether it tells where somebody is: a person, a tracker, presence in a room, and what a phone that knows its
    place reports (the address it is at)."""
    return (
        state.domain in WHEREABOUTS
        or state.attributes.get("device_class") in PRESENCE
        or any(s.domain == "device_tracker" and s.attributes.get("source_type") == "gps" for s in siblings)
    )


def _row(hass: HomeAssistant, state: State) -> dict[str, Any]:
    """An entity as the list shows it. `tick`: may stand ticked beforehand; never what guards the home or tells where
    somebody is, nor a device's own settings."""
    entities = er.async_get(hass)
    entry = entities.async_get(state.entity_id)
    device = dr.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    siblings = er.async_entries_for_device(entities, device.id) if device else []
    guards = _guards(hass, state, siblings)
    where = _where(state, [s for e in siblings if (s := hass.states.get(e.entity_id))])
    return {
        "entity": state.entity_id,
        "name": state.name,
        "device": (device.name_by_user or device.name) if device else None,
        "guards": guards,
        "where": where,
        "tick": not (guards or where or (entry and entry.entity_category)),
    }


def search(hass: HomeAssistant, text: str) -> dict[str, Any]:
    """Every entity Assist may not see with all of these words in its name, its id, its device's or its room's name:
    no kind is left out. `more`: how many the first `FOUND_MOST` leave."""  # @req HA-293
    words = text.casefold().split()
    entities, devices, areas = er.async_get(hass), dr.async_get(hass), ar.async_get(hass)
    found = []
    for state in hass.states.async_all() if words else ():
        entry = entities.async_get(state.entity_id)
        device = devices.async_get(entry.device_id) if entry and entry.device_id else None
        area_id = (entry.area_id if entry else None) or (device.area_id if device else None)
        room = areas.async_get_area(area_id) if area_id else None
        said = (state.name, state.entity_id, (device.name_by_user or device.name) if device else "", room and room.name)
        line = " ".join(s for s in said if s).casefold()
        if all(w in line for w in words) and not async_should_expose(hass, ASSISTANT, state.entity_id):
            found.append(state)
    found.sort(key=lambda s: (s.name.casefold(), s.entity_id))
    return {"matches": [_row(hass, s) for s in found[:FOUND_MOST]], "more": max(0, len(found) - FOUND_MOST)}


def find(hass: HomeAssistant, wish: str, kinds: list[str], used: set[str]) -> dict[str, Any]:
    """`matches`: entities Assist may not see that could be what is missing: any the wish names, and the missing kinds
    of the device it names, or, where it names none, on the devices the design uses and in the room it names. Whatever
    fits is there, also what guards the home or tells where somebody is. `absent`: the missing kinds nothing was found
    of."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    seen = {s.entity_id for s in hass.states.async_all() if async_should_expose(hass, ASSISTANT, s.entity_id)}
    asked = set()
    for device_id in {entry.device_id for entry in entities.entities.values() if entry.device_id}:
        if (d := devices.async_get(device_id)) and (name := d.name_by_user or d.name) and named(name, wish):
            asked.add(device_id)
    near = asked or {entry.device_id for e in used & seen if (entry := entities.async_get(e)) and entry.device_id}
    rooms = set() if asked else _rooms(hass, wish)
    found = {s.entity_id: s for s in hidden_named(hass, wish)}
    said, absent = set(found), []
    for kind in kinds:
        if kind == "device":
            continue
        domains = DOMAINS.get(kind, (kind,))
        fits = [e for d in near for e in er.async_entries_for_device(entities, d, include_disabled_entities=True)]
        off = any(e.domain in domains and e.disabled_by and e.entity_id not in seen for e in fits)
        fits += [e for room in rooms for e in _in_room(entities, devices, room)]
        states = [hass.states.get(e.entity_id) for e in fits if e.domain in domains and not e.disabled_by]
        new = {s.entity_id: s for s in states if s and s.entity_id not in seen}
        found |= new
        if (near or rooms) and not new and not any(split_entity_id(e)[0] in domains for e in said):
            only = devices.async_get(next(iter(near))) if len(near) == 1 and not rooms else None
            absent.append({"kind": kind, "device": (only.name_by_user or only.name) if only else None, "disabled": off})
    rows = [_row(hass, s) for s in found.values()]
    rows.sort(key=lambda m: (m["guards"] or m["where"], m["name"], m["entity"]))
    return {"matches": rows, "absent": absent}


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/draft/missing",
        vol.Required("wish"): vol.All(str, vol.Length(max=1000)),
        vol.Optional("kinds", default=list): vol.All([vol.In(KINDS)], vol.Length(max=len(KINDS))),
        vol.Optional("search"): vol.All(str, vol.Length(max=100)),
        vol.Optional("used", default=list): vol.All([str], vol.Length(max=300)),
    }
)
@websocket_api.require_admin
@callback
def ws_missing(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What could fill a design's gaps, for an administrator: it names entities Assist may not see. With `search`, what
    the person looks for in its place."""
    if "search" in msg:
        connection.send_result(msg["id"], search(hass, msg["search"]))
        return
    connection.send_result(msg["id"], find(hass, msg["wish"], msg["kinds"], set(msg["used"])))
