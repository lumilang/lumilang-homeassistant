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
from .catalog import secret_state
from .const import DOMAIN
from .controls import SAFETY

ASSISTANT = "conversation"
# The kinds an answer may say it lacks, as Home Assistant's domains; `device` is any other, which nothing is found for.
KINDS = ("camera", "button", "switch", "light", "sensor", "device")
DOMAINS = {"button": ("button", "input_button"), "sensor": ("sensor", "binary_sensor")}
# Where somebody is: a name in the wish ("a screen for Anna") is no request to share it, so it is never offered.
WHEREABOUTS = ("person", "device_tracker")
PRESENCE = frozenset({"motion", "moving", "occupancy", "presence"})
PLACE = re.compile(r"geocod|[bs]ssid|wi_?fi_(name|network|connection)|gps|location|latitude|longitude")
MAC = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}|^[0-9a-f]{12}$", re.IGNORECASE)  # a phone's own id is longer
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


def _follows(hass: HomeAssistant, entry: er.RegistryEntry) -> bool:
    """Whether this entity shows that its device goes where somebody goes: the companion app's, a tracker a person has,
    or any tracker but a router's. A tracker that is disabled or away does not say what it is; then a router's is known
    by the network address in its id."""
    if entry.platform == "mobile_app":
        return True
    if entry.domain != "device_tracker":
        return False
    if any(entry.entity_id in (p.attributes.get("device_trackers") or ()) for p in hass.states.async_all("person")):
        return True
    state = hass.states.get(entry.entity_id)
    if source := state and state.attributes.get("source_type"):
        return source != "router"
    return MAC.search(str(entry.unique_id)) is None  # some integrations register a number


def _tells_where(hass: HomeAssistant, state: State, device_id: str | None) -> bool:
    """Whether it says, or belongs to a device that says, where somebody is. The name and the state of whatever is
    exposed go to the AI, so such an entity is not in the list at all."""
    if state.domain in WHEREABOUTS or secret_state(state.entity_id, state.attributes):
        return True
    entities = er.async_get(hass)
    entry = entities.async_get(state.entity_id)
    if state.domain == "sensor" and PLACE.search(f"{state.entity_id} {entry.unique_id if entry else ''}".lower()):
        return True
    siblings = er.async_entries_for_device(entities, device_id, include_disabled_entities=True) if device_id else []
    return any(_follows(hass, e) for e in (*siblings, *([entry] if entry else [])))


def _in_room(entities: er.EntityRegistry, devices: dr.DeviceRegistry, room: str) -> list[er.RegistryEntry]:
    """The entities of an area: put there themselves, or by their device."""
    own = er.async_entries_for_area(entities, room)
    held = [e for d in dr.async_entries_for_area(devices, room) for e in er.async_entries_for_device(entities, d.id)]
    return own + [e for e in held if e.area_id is None]


def find(hass: HomeAssistant, wish: str, kinds: list[str], used: set[str]) -> dict[str, Any]:
    """`matches`: entities Assist may not see that could be what is missing: any the wish names, and the missing
    kinds of the device it names, or, where it names none, on the devices the design uses and in the room it names. What
    guards the home is there only if the wish names it or its device; what tells where somebody is never is. `tick`: may
    stand ticked in the list; never what guards the home or senses somebody, nor a device's own settings. `absent`: the
    missing kinds nothing was found of."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    seen = {s.entity_id for s in hass.states.async_all() if async_should_expose(hass, ASSISTANT, s.entity_id)}
    asked = set()
    for device_id in {entry.device_id for entry in entities.entities.values() if entry.device_id}:
        if (d := devices.async_get(device_id)) and (name := d.name_by_user or d.name) and named(name, wish):
            asked.add(device_id)
    near = asked or {entry.device_id for e in used & seen if (entry := entities.async_get(e)) and entry.device_id}
    rooms = set() if asked else _rooms(hass, wish)
    said = {s.entity_id for s in hidden_named(hass, wish)}
    found: dict[str, dict[str, Any]] = {}

    def add(entity_id: str) -> None:
        if (state := hass.states.get(entity_id)) is None or entity_id in found:
            return
        entry = entities.async_get(entity_id)
        device = devices.async_get(entry.device_id) if entry and entry.device_id else None
        if _tells_where(hass, state, device.id if device else None):
            return
        siblings = er.async_entries_for_device(entities, device.id) if device else []
        guards = _guards(hass, state, siblings)
        if guards and entity_id not in said and not (device and device.id in asked):
            return
        found[entity_id] = {
            "entity": entity_id,
            "name": state.name,
            "device": (device.name_by_user or device.name) if device else None,
            "guards": guards,
            "tick": not (
                guards or state.attributes.get("device_class") in PRESENCE or (entry and entry.entity_category)
            ),
        }

    absent = []
    for kind in kinds:
        if kind == "device":
            continue
        domains, off = DOMAINS.get(kind, (kind,)), False
        any_ = any(split_entity_id(e)[0] in domains for e in said)
        for device_id in near:
            for entry in er.async_entries_for_device(entities, device_id, include_disabled_entities=True):
                if entry.domain not in domains or entry.entity_id in seen:
                    continue
                if entry.disabled_by:
                    off = True
                elif hass.states.get(entry.entity_id):
                    any_ = True
                    add(entry.entity_id)
        for entry in [e for room in rooms for e in _in_room(entities, devices, room)]:
            if entry.domain in domains and entry.entity_id not in seen and hass.states.get(entry.entity_id):
                any_ = True
                add(entry.entity_id)
        if (near or rooms) and not any_:
            only = devices.async_get(next(iter(near))) if len(near) == 1 and not rooms else None
            absent.append({"kind": kind, "device": (only.name_by_user or only.name) if only else None, "disabled": off})
    for entity_id in said:
        add(entity_id)
    return {"matches": sorted(found.values(), key=lambda m: (m["guards"], m["name"], m["entity"])), "absent": absent}


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/draft/missing",
        vol.Required("wish"): vol.All(str, vol.Length(max=1000)),
        vol.Optional("kinds", default=list): vol.All([vol.In(KINDS)], vol.Length(max=len(KINDS))),
        vol.Optional("used", default=list): vol.All([str], vol.Length(max=300)),
    }
)
@websocket_api.require_admin
@callback
def ws_missing(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What could fill a design's gaps, for an administrator: it names entities Assist may not see."""
    connection.send_result(msg["id"], find(hass, msg["wish"], msg["kinds"], set(msg["used"])))
