"""What a wish needs and Assist may not see: found here, by Home Assistant, for the person who asked.

What a wish names goes to the AI with that one request (`going`), by id, name, room and what drawing needs, never
a value. What is not found the AI leaves as an empty place and says its kind.  @req HA-292 HA-294"""

from __future__ import annotations

import re
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant, State, split_entity_id
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

from . import asking
from .catalog import secret_state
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
# What a wish calls a kind; it means something only in a room the wish names ("the light in the Garage").
WORDS = {
    "camera": "camera|cameras|kamera|kameras",
    "button": "button|buttons|taste|tasten",
    "switch": "switch|switches|socket|outlet|schalter|steckdose|steckdosen",
    "light": "light|lights|lamp|lamps|licht|lichter|lampe|lampen",
}
CHOICES = ("_modes", "_list", "options")
LIMITS = ("device_class", "max", "max_temp", "min", "min_temp", "step", "target_temp_step", "unit_of_measurement")
ALONG = 30  # devices of one wish that go along; how many more there are is said
RULE = """# A device that is missing
This replaces the rule on {"cannot"} above. A device the wish needs and the data lacks is never a reason to refuse: \
draw everything the data has, and in the place of what is missing a quiet box with its symbol and the words "Choose a \
camera" (or button, switch, light, sensor, device) in the person's language, with no `on`, no value and no made-up \
entity. Then add the key "missing": a list of what is missing, each one of camera, button, switch, light, sensor, \
device. Answer {"cannot": ...} only if the wish is no screen at all.
An entity without a "state" is one the person names in this wish: use it as any other. Its values are not told to you, \
so never write one down."""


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


def _devices(hass: HomeAssistant, wish: str) -> set[str]:
    """The devices the wish names, of those that have an entity."""
    devices, out = dr.async_get(hass), set()
    for device_id in {entry.device_id for entry in er.async_get(hass).entities.values() if entry.device_id}:
        if (d := devices.async_get(device_id)) and (name := d.name_by_user or d.name) and named(name, wish):
            out.add(device_id)
    return out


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


def room_of(hass: HomeAssistant, entity_id: str) -> str | None:
    """The name of the area it is in, itself or by its device."""
    entry = er.async_get(hass).async_get(entity_id)
    device = dr.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    area_id = (entry and entry.area_id) or (device and device.area_id)
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    return area.name if area else None


def _in_room(entities: er.EntityRegistry, devices: dr.DeviceRegistry, room: str) -> list[er.RegistryEntry]:
    """The entities of an area: put there themselves, or by their device."""
    own = er.async_entries_for_area(entities, room)
    held = [e for d in dr.async_entries_for_area(devices, room) for e in er.async_entries_for_device(entities, d.id)]
    return own + [e for e in held if e.area_id is None]


def going(hass: HomeAssistant, wish: str) -> tuple[list[State], int]:
    """What the AI is told of for this one wish though Assist may not see it, and how many more there were: the entities
    the wish names, then those of a device it names, then those of a kind it names in a room it names. Only the first go
    by their name alone where they guard the home or tell where somebody is. Never a state or another value.

    @req HA-294
    """
    entities, devices = er.async_get(hass), dr.async_get(hass)
    found = {s.entity_id: s for s in sorted(hidden_named(hass, wish), key=lambda s: s.entity_id)}
    near: list[er.RegistryEntry] = []
    for device_id in sorted(_devices(hass, wish)):
        near += er.async_entries_for_device(entities, device_id)
    kinds = [k for k, words in WORDS.items() if re.search(rf"(?<!\w)(?:{words})(?!\w)", wish.lower())]
    domains = {d for k in kinds for d in DOMAINS.get(k, (k,))}
    if domains:
        near += [
            e for room in sorted(_rooms(hass, wish)) for e in _in_room(entities, devices, room) if e.domain in domains
        ]
    for entry in near:
        state = hass.states.get(entry.entity_id)
        if state is None or entry.entity_id in found or entry.entity_category or entry.hidden_by:
            continue
        if async_should_expose(hass, ASSISTANT, entry.entity_id) or _tells_where(hass, state, entry.device_id):
            continue
        siblings = er.async_entries_for_device(entities, entry.device_id) if entry.device_id else []
        if state.attributes.get("device_class") in PRESENCE or _guards(hass, state, siblings):
            continue
        found[entry.entity_id] = state
    return list(found.values())[:ALONG], max(0, len(found) - ALONG)


def along(hass: HomeAssistant, wish: str) -> tuple[list[dict[str, Any]], int]:
    """`going` as rows for a design's tiles: id, name, room and unit."""
    states, more = going(hass, wish)
    rows = []
    for state in states:
        row = {"entity": state.entity_id, "name": state.name[:80]}
        if room := room_of(hass, state.entity_id):
            row["room"] = room[:60]
        if unit := state.attributes.get("unit_of_measurement"):
            row["unit"] = str(unit)[:12]
        rows.append(row)
    return rows, more


def unvalued(state: State) -> dict[str, Any]:
    """An entity's attributes as a drawing needs them: the choices and limits, of all others the name only."""
    return {
        k: v if k.endswith(CHOICES) or k in LIMITS else "not told"
        for k, v in state.attributes.items()
        if k not in ("friendly_name", "icon", "attribution", "entity_picture")
    }
