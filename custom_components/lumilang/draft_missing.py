"""What a wish needs and Assist may not see: found here, by Home Assistant, for the person who asked.

`along`: what a wish for a design's tiles names goes to the AI with that one request, by id, name and room.
@req HA-294

`find`: for a drawn screen the AI says only which kind of device was not in its list. The entities that could be meant
are looked up from the registries and go to the administrator's page, never to the AI. Exposing one is Home Assistant's
own command (`homeassistant/expose_entity`), sent when the person presses the button."""  # @req HA-292

from __future__ import annotations

from collections.abc import Iterable, Iterator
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
# What ends, breaks off or wipes something, by its name, id, key or class: never ticked, also where the wish names it.
ENDS = re.compile(
    r"cancel|abort|stop|quit|kill|halt|delet|remov|eras|wipe|clear|reset|format|restart|reboot|shut_?down|power_?off"
    r"|turn_?off|emergency|abbr[ue]ch|abbrech|beend|l[oö]e?sch|entfern|zur(?:ue|ü|u)ck_?setz|werks|neu_?start|not_?aus"
    r"|aus_?schalt|herunter_?fahr|terminat|purg|discard|factory|(?:^|_)end(?:_|$)|verw[ei]rf|verworf|leeren"
)
LOOKS = frozenset({"binary_sensor", "camera", "light", "sensor"})  # nothing ends by showing one of these
# A kind, not a name: "with a camera" does not mean the one entity called "Camera".
COMMON = frozenset({"button", "camera", "kamera", "licht", "light", "schalter", "sensor", "switch", "taste", "tasten"})
# What a wish calls a kind; it means something only in a room the wish names ("the light in the Garage").
WORDS = {
    "camera": "camera|cameras|kamera|kameras",
    "button": "button|buttons|taste|tasten",
    "switch": "switch|switches|socket|outlet|schalter|steckdose|steckdosen",
    "light": "light|lights|lamp|lamps|licht|lichter|lampe|lampen",
}
ALONG = 30  # devices of one wish that go along; how many more there are is said
EVERYTHING = 400  # and where the person gives the AI the whole list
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


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.lower())


def _same(a: str, b: str) -> bool:
    """Whether two words are one in another form or compound: "Pause" and "pausieren", "Kamera" and "Kamerabild"."""
    short = min(len(a), len(b))
    return a == b or (short >= 4 and a[: max(4, short - 1)] == b[: max(4, short - 1)])


def _wished(state: State, device: str | None, wish: str, only_camera: bool) -> bool:
    """Whether the wish asks for this very entity: it says every word of its name that is not its device's, or it asks
    for a camera and there is but this one."""
    said, of_device = _words(wish), _words(device or "")
    own = [w for w in _words(state.name) if w not in of_device]
    if own and all(any(_same(w, x) for x in said) for w in own):
        return True
    return only_camera and any(_same(w, x) for w in ("camera", "kamera") for x in said)


def _ends(state: State, entry: er.RegistryEntry | None) -> bool:
    """Whether pressing it may stop, cancel or delete something."""
    if state.domain in LOOKS:
        return False
    more = (entry.original_name, entry.translation_key) if entry else ()
    told = (state.name, state.entity_id, state.attributes.get("device_class"), *more)
    return ENDS.search("_".join(_words(" ".join(str(x) for x in told if x)))) is not None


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


def _kinds_said(wish: str) -> list[str]:
    """The kinds of device the wish names in words."""
    return [k for k, words in WORDS.items() if re.search(rf"(?<!\w)(?:{words})(?!\w)", wish.lower())]


def _tiers(hass: HomeAssistant, wish: str, used: Iterable[str], domains: set[str]) -> Iterator[list[str]]:
    """The entities a wish can mean beside those it names in full, the nearest first: of a device it names, of the
    devices on the screen (the kinds it names first), of a kind it names in a room it names, and then anywhere."""
    entities, devices = er.async_get(hass), dr.async_get(hass)

    def of(held: set[str]) -> list[str]:
        return [e.entity_id for d in sorted(held) for e in er.async_entries_for_device(entities, d)]

    def wanted(entity_id: str) -> bool:
        return split_entity_id(entity_id)[0] in domains

    yield of(_devices(hass, wish))
    shown = {entry.device_id for e in used if (entry := entities.async_get(e)) and entry.device_id}
    yield sorted(of(shown), key=lambda e: not wanted(e))
    if domains:
        near = [e for r in sorted(_rooms(hass, wish)) for e in _in_room(entities, devices, r)]
        yield [e.entity_id for e in near if wanted(e.entity_id)]
        yield sorted(e for e in hass.states.async_entity_ids() if wanted(e))


def _silent(hass: HomeAssistant, state: State) -> bool:
    """Whether it goes along only by its own full name: what guards the home, senses or follows somebody, and a device's
    own settings."""
    entry = er.async_get(hass).async_get(state.entity_id)
    device_id = entry.device_id if entry else None
    if entry and (entry.entity_category or entry.hidden_by):
        return True
    if state.attributes.get("device_class") in PRESENCE or _tells_where(hass, state, device_id):
        return True
    return _guards(hass, state, er.async_entries_for_device(er.async_get(hass), device_id) if device_id else [])


def _row(hass: HomeAssistant, state: State) -> dict[str, Any]:
    """What the AI reads of an entity Assist may not see: which it is and what it measures, never its state."""
    row = {"entity": state.entity_id, "name": state.name[:80]}
    if room := room_of(hass, state.entity_id):
        row["room"] = room[:60]
    if unit := state.attributes.get("unit_of_measurement"):
        row["unit"] = str(unit)[:12]
    return row


def along(
    hass: HomeAssistant, wish: str, used: Iterable[str] = (), everything: bool = False
) -> tuple[list[dict[str, Any]], int]:
    """What the AI is told of for this one wish though Assist may not see it, and how many more there were: the entities
    the wish names in full, then by `_tiers`, then, where the person has turned that on (`everything`), the rest of the
    home. Only what is named in full goes along where it guards the home or tells where somebody is. Never a state.

    @req HA-294
    """
    found = {s.entity_id: s for s in sorted(hidden_named(hass, wish), key=lambda s: s.entity_id)}
    domains = {d for k in _kinds_said(wish) for d in DOMAINS.get(k, (k,))}

    def add(entity_id: str) -> None:
        state = hass.states.get(entity_id)
        if state is None or entity_id in found or async_should_expose(hass, ASSISTANT, entity_id):
            return
        if not _silent(hass, state):
            found[entity_id] = state

    for tier in _tiers(hass, wish, used, domains):
        for entity_id in tier:
            add(entity_id)
    if everything:
        for entity_id in sorted(hass.states.async_entity_ids()):
            add(entity_id)
    most = EVERYTHING if everything else ALONG
    return [_row(hass, state) for state in list(found.values())[:most]], max(0, len(found) - most)


def fits(hass: HomeAssistant, wish: str, used: Iterable[str] = ()) -> dict[str, list[str]]:
    """For each kind the wish names, the entities that can be meant, of the nearest place that has any: the one there
    is, or those the person chooses from; none where the home has none. For the page, so that an AI's "you have no
    camera" is never the last word."""
    found: dict[str, list[str]] = {}
    said = [s.entity_id for s in hass.states.async_all() if named(s.name, wish)]
    for kind in _kinds_said(wish):
        domains = set(DOMAINS.get(kind, (kind,)))
        if own := [e for e in said if split_entity_id(e)[0] in domains]:
            found[kind] = own
            continue
        found[kind] = []
        for tier in _tiers(hass, wish, used, domains):
            live = [
                e
                for e in tier
                if split_entity_id(e)[0] in domains and (st := hass.states.get(e)) and not _silent(hass, st)
            ]
            if live:
                found[kind] = list(dict.fromkeys(live))[:ALONG]
                break
    return found


def find(hass: HomeAssistant, wish: str, kinds: list[str], used: set[str]) -> dict[str, Any]:
    """`matches`: entities Assist may not see that could be what is missing: any the wish names, and the missing
    kinds of the device it names, or, where it names none, on the devices the design uses and in the room it names. What
    guards the home is there only if the wish names it or its device; what tells where somebody is never is. `tick`:
    stands ticked in the list, as the wish asks for this one; never what guards the home, senses somebody or may stop,
    cancel or delete something, nor a device's own settings. `absent`: the missing kinds nothing was found of."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    seen = {s.entity_id for s in hass.states.async_all() if async_should_expose(hass, ASSISTANT, s.entity_id)}
    asked = _devices(hass, wish)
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
                guards
                or state.attributes.get("device_class") in PRESENCE
                or (entry and entry.entity_category)
                or _ends(state, entry)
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
    cameras = [e for e in found if split_entity_id(e)[0] == "camera"]
    for entity_id, match in found.items():
        state = hass.states.get(entity_id)
        match["tick"] = (
            match["tick"]
            and state is not None
            and (entity_id in said or _wished(state, match["device"], wish, cameras == [entity_id]))
        )
    return {"matches": sorted(found.values(), key=lambda m: (m["guards"], m["name"], m["entity"])), "absent": absent}
