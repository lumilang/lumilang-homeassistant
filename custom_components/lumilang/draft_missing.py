"""What a wish needs and Assist may not see: found here, by Home Assistant, for the person who asked.

The AI says only which kind of device was not in its list. The entities that could be meant are looked up from the
registries and go to the administrator's page, never to the AI. Exposing one is Home Assistant's own command
(`homeassistant/expose_entity`), sent when the person presses the button."""  # @req HA-291

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant, State, callback, split_entity_id
from homeassistant.helpers import device_registry as dr, entity_registry as er
import voluptuous as vol

from . import asking
from .const import DOMAIN
from .controls import SAFETY

ASSISTANT = "conversation"
# The kinds an answer may say it lacks, as Home Assistant's domains; `device` is any other, which nothing is found for.
KINDS = ("camera", "button", "switch", "light", "sensor", "device")
DOMAINS = {"button": ("button", "input_button"), "sensor": ("sensor", "binary_sensor")}
GUARDS = frozenset(
    {"carbon_monoxide", "door", "garage_door", "gas", "lock", "opening", "safety", "smoke", "tamper", "window"}
)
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
    """Whether the wish says this name. One word is a name only as written: "volume" is not the device "Volume"."""
    return name.lower() in wish.lower() if " " in name else len(name) > 3 and name[0].isupper() and name in wish


def hidden_named(hass: HomeAssistant, wish: str) -> list[State]:
    """The entities the wish names that Assist may not see."""
    return [
        s
        for s in hass.states.async_all()
        if named(s.name, wish) and not async_should_expose(hass, ASSISTANT, s.entity_id)
    ]


def _guards(hass: HomeAssistant, state: State, siblings: list[er.RegistryEntry]) -> bool:
    """Whether it opens, locks or guards the home, or belongs to a device that does."""
    if state.attributes.get("device_class") in GUARDS or asking.touched(hass, state.entity_id):
        return True
    return any(
        split_entity_id(e)[0] in SAFETY or asking.asks(hass, e)
        for e in (state.entity_id, *(s.entity_id for s in siblings))
    )


def find(hass: HomeAssistant, wish: str, kinds: list[str], used: set[str]) -> dict[str, Any]:
    """`matches`: entities Assist may not see that could be what is missing: of the devices the design uses or the wish
    names, those of the missing kinds, and any the wish names itself. `tick`: may stand ticked in the list; never what
    guards the home, nor a device's own settings. `absent`: the missing kinds they have nothing of."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    seen = {s.entity_id for s in hass.states.async_all() if async_should_expose(hass, ASSISTANT, s.entity_id)}
    near = {entry.device_id for e in used & seen if (entry := entities.async_get(e)) and entry.device_id}
    for device_id in {entry.device_id for entry in entities.entities.values() if entry.device_id} - near:
        if (d := devices.async_get(device_id)) and (name := d.name_by_user or d.name) and named(name, wish):
            near.add(device_id)
    said = {s.entity_id for s in hidden_named(hass, wish)}
    found: dict[str, dict[str, Any]] = {}

    def add(entity_id: str) -> None:
        if (state := hass.states.get(entity_id)) is None or entity_id in found:
            return
        entry = entities.async_get(entity_id)
        device = devices.async_get(entry.device_id) if entry and entry.device_id else None
        siblings = er.async_entries_for_device(entities, device.id) if device else []
        guards = _guards(hass, state, siblings)
        found[entity_id] = {
            "entity": entity_id,
            "name": state.name,
            "device": (device.name_by_user or device.name) if device else None,
            "guards": guards,
            "tick": not guards and not (entry and entry.entity_category),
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
        if near and not any_:
            only = devices.async_get(next(iter(near))) if len(near) == 1 else None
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
