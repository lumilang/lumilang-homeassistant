"""What an assistant link may learn of this Home Assistant (HA-80): the entities it may bind, with their values now.

An entity carries its id, domain, device class, unit, options, state and attribute values, read at the call and kept
nowhere, and what a kept screen may operate on it (controls.py); a panel its glass. Never a service, a template or a
secret; friendly names, a panel's among them, and areas only when ticked; safety domains (lock, alarm, siren, valve, a
garage/door/gate cover) only as counts until ticked.
"""

from __future__ import annotations

from collections.abc import Container, Mapping
import hashlib
import json
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

from . import assistant_document, controls, pictures
from .bindings import SHORT, implied, named_entity
from .calls import async_problems, named_actions
from .const import DOMAIN
from .controls import SAFETY, safety_of
from .lumilang import LumiLangError, parse_document, state_keys, written_keys
from .spec import PAGE_KEY
from .tiles import wait_keys

SENSITIVE = ("person", "device_tracker", "camera")  # listed, but not ticked until the person does
HIDDEN_ATTRS = ("friendly_name", "entity_picture", "access_token", "token", "password")
# Where the home and its people are, by any name an integration gives it: no screen needs it.
_PLACE = ("latitude", "longitude", "gps", "location", "address", "coordinates", "postal", "zip_code", "zip code")
_PLACE += ("locality", "thoroughfare", "administrative area")
MAX_VALUE = 200  # characters of a text value; longer ones and nested ones are left out
MAX_EXCLUDED = 500
_ID = re.compile(r"(?<![\w.])([a-z_]+)\.([a-z0-9_]+)(?!\w)")


def _hidden(attr: str) -> bool:
    name = attr.lower()
    return name in HIDDEN_ATTRS or any(part in name for part in _PLACE)


def secret_state(entity_id: str, attrs: Mapping[str, Any]) -> bool:
    """Whether the state itself is not given out: a password field's text, or a sensor that says where somebody is."""
    if attrs.get("mode") == "password":
        return True
    if not entity_id.startswith("sensor."):
        return False
    return "geocode" in entity_id or any(part in a.lower() for a in attrs for part in _PLACE)


def normalise(raw: dict[str, Any] | None, domains: dict[str, int]) -> dict[str, Any]:
    """The person's choice, complete: ticked domains (default every ordinary one), names, areas, safety, exclusions.
    `all` (HA-146): everything is read, devices added later too; it gives no control (claim.py decides that)."""
    raw = raw or {}
    if raw.get("all") is True:
        return {"all": True, "domains": sorted(domains), "names": True, "areas": True, "safety": [], "exclude": []}
    ordinary = [d for d in sorted(domains) if d not in SAFETY and d not in SENSITIVE]
    return {
        "domains": sorted({d for d in raw.get("domains", ordinary) if d in domains and d not in SAFETY}),
        "names": raw.get("names") is True,
        "areas": raw.get("areas") is True,
        "safety": sorted({s for s in raw.get("safety", []) if isinstance(s, str)}),
        "exclude": sorted({e for e in raw.get("exclude", []) if isinstance(e, str)})[:MAX_EXCLUDED],
    }


def _entities(hass: HomeAssistant) -> list[tuple[str, str, Any]]:
    return [(s.entity_id, s.domain, s.attributes.get("device_class")) for s in hass.states.async_all()]


def counts(hass: HomeAssistant) -> tuple[dict[str, int], dict[str, int]]:
    """Entities per domain (safety ones left out) and per safety group, for the consent screen."""
    domains: dict[str, int] = {}
    safety: dict[str, int] = {}
    for entity_id, domain, device_class in _entities(hass):
        if group := safety_of(entity_id, device_class):
            safety[group] = safety.get(group, 0) + 1
        else:
            domains[domain] = domains.get(domain, 0) + 1
    return domains, safety


def shared(hass: HomeAssistant, consent: dict[str, Any]) -> dict[str, tuple[str, Any]]:
    """The entities the consent shares: id -> (domain, device_class)."""
    out: dict[str, tuple[str, Any]] = {}
    for entity_id, domain, device_class in _entities(hass):
        group = safety_of(entity_id, device_class)
        if consent.get("all"):
            out[entity_id] = (domain, device_class)
            continue
        if entity_id in consent["exclude"] or (group and group not in consent["safety"]):
            continue
        if group or domain in consent["domains"]:
            out[entity_id] = (domain, device_class)
    return out


def _value(v: Any) -> bool:
    return isinstance(v, (int, float, bool)) or (isinstance(v, str) and len(v) <= MAX_VALUE)


def panels(hass: HomeAssistant, consent: dict[str, Any]) -> list[dict[str, Any]]:
    """The panels a screen may be drawn for: each one's glass, its name and room as far as the consent goes, no id."""
    devices, areas = dr.async_get(hass), ar.async_get(hass)
    out = []
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        if (panel := getattr(entry, "runtime_data", None)) is None:  # an account's entry has none
            continue
        glass = panel.display
        item: dict[str, Any] = {"board": f"{glass.w}x{glass.h}", "dpi": glass.dpi, "shape": glass.shape}
        if glass.paper:
            item["paper"] = True
        device = devices.async_get(panel.device_id) if panel.device_id else None
        if consent["names"] and device and (name := device.name_by_user or device.name):
            item["name"] = name
        if consent["areas"] and device and device.area_id and (area := areas.async_get_area(device.area_id)):
            item["area"] = area.name
        out.append(item)
    return sorted(out, key=lambda p: (p.get("name", ""), p["board"], p["dpi"]))


async def build(hass: HomeAssistant, consent: dict[str, Any], values: bool = True) -> dict[str, Any]:
    """The `bindings` answer for a consent; `values` False is its shape alone, which a consent's hash covers."""
    names = consent["names"]
    reg = er.async_get(hass)
    areas, devices = ar.async_get(hass), dr.async_get(hass)
    out_entities = []
    for entity_id, (domain, device_class) in sorted(shared(hass, consent).items()):
        state = hass.states.get(entity_id)
        if state is None:
            continue
        attrs = state.attributes
        item: dict[str, Any] = {"entity_id": entity_id, "domain": domain}
        if device_class:
            item["device_class"] = device_class
        if unit := attrs.get("unit_of_measurement"):
            item["unit"] = unit
        item["attributes"] = sorted(a for a in attrs if not _hidden(a))
        if values and not secret_state(entity_id, attrs):
            item["state"] = state.state
            item["values"] = {a: attrs[a] for a in item["attributes"] if _value(attrs[a])}
        if isinstance(attrs.get("options"), list):
            item["options"] = [o for o in attrs["options"] if isinstance(o, str)][:50]
        if names and (name := attrs.get("friendly_name")):
            item["name"] = name
        entry = reg.async_get(entity_id) if consent["areas"] else None
        device = devices.async_get(entry.device_id) if entry and entry.device_id else None
        area_id = (entry and entry.area_id) or (device and device.area_id)
        if area_id and (area := areas.async_get_area(area_id)):
            item["area"] = area.name
        item |= controls.described(state, names)
        out_entities.append(pictures.without(item, domain))
    operated = {item["domain"] for item in out_entities if "verb" in item}
    _, safety = counts(hass)
    return {
        "entities": out_entities,
        "controls": {domain: controls.table(domain) for domain in sorted(operated)},
        "panels": panels(hass, consent),
        "safety": {g: n for g, n in sorted(safety.items()) if g not in consent["safety"] and not consent.get("all")},
    }


def sha_of(*parts: Any) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _walk(value: Any, path: str = ""):
    if isinstance(value, str):
        yield path, value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _walk(v, f"{path}/{str(k).replace('~', '~0').replace('/', '~1')}")
    elif isinstance(value, list):
        for i, v in enumerate(value):
            yield from _walk(v, f"{path}/{i}")


async def findings(
    hass: HomeAssistant,
    consent: dict[str, Any],
    document: Any,
    actions: dict[str, Any] | None = None,
    state: dict[str, Any] | None = None,
    bindings: dict[str, Any] | None = None,
    handled: Container[str] | None = None,
    bound: Container[str] = (),
) -> list[dict[str, str]]:
    """What is wrong with a document as Home Assistant sees it: findings only, never a list of what HA has.

    An id not shared answers as an unknown one, so a check is no way to probe the house. `handled`: the verbs a kept
    screen's own actions answer, None where that is not known; any other control needs a name Home Assistant knows.
    `bound`: keys a binding Home Assistant holds already fills.
    """
    out: list[dict[str, str]] = []
    try:
        document = parse_document(document)
    except LumiLangError as err:
        return [{"id": "document", "path": "", "severity": "error", "message": str(err)}]
    # Judged with what its keys will be bound to once it is kept (claim.py), so a short name's picture is known as one.
    visible = shared(hass, consent)
    side = {"state": state, "bindings": _implied(hass, device_keys(document), visible) | (bindings or {})}
    if why := await assistant_document.async_refusal(hass, document, side):
        out.append({"id": "picture", "path": "", "severity": "error", "message": why})
    domains = {s.domain for s in hass.states.async_all()}
    for path, text in _walk(document):
        for m in _ID.finditer(text):
            entity_id = m.group(0)
            if SHORT.fullmatch(entity_id):
                meant = named_entity(hass, entity_id)
                entity_id = meant.entity_id if meant and meant.entity_id in visible else entity_id
            elif m.group(1) not in domains:
                continue  # an ordinary dotted word
            if entity_id not in visible:
                out.append(_finding("unknown_entity", path, f"{entity_id}: no such entity"))
            elif safety_of(entity_id, visible[entity_id][1]):
                out.append(_finding("safety", path, f"{entity_id}: a safety entity"))
    dead = controls.dead(hass, document, handled, state, visible, consent["names"])
    lacking = _lacking(hass, actions or {}, visible, handled if isinstance(handled, dict) else {})
    known = {verb: steps for verb, steps in (actions or {}).items() if verb not in lacking}
    for message in [*await async_problems(hass, known, document), *(m for found in lacking.values() for m in found)]:
        out.append(_finding("action", "/actions", message))
    out += [_finding("dead_control", _path_of(document, verb), why) for verb, why in dead]
    out += [_finding("unbound", "", why) for why in _unbound(hass, document, domains, visible, bound)]
    return out


def device_keys(document: dict[str, Any]) -> set[str]:
    """The state keys that stand for a value of the home: not one the panel writes itself, the page, or a tile's
    wait (waits.py: a tile with no wait leaves its `busy` unsent)."""
    try:
        return state_keys(document) - written_keys(document) - {PAGE_KEY} - set(wait_keys(document))
    except (AttributeError, TypeError):
        return set()


def _implied(hass: HomeAssistant, keys: set[str], visible: Container[str]) -> dict[str, Any]:
    """`implied` among the entities that are shared: any other answers as one that does not exist."""
    return {key: to for key, to in implied(hass, keys).items() if to["entity_id"] in visible}


def _unbound(
    hass: HomeAssistant,
    document: dict[str, Any],
    domains: Container[str],
    visible: Container[str],
    held: Container[str] = (),
) -> list[str]:
    """What to say of each value the screen shows that names no device of this house (R73): it would show only a
    sample, never the home's value. A key the panel writes itself, the page, and an entity id (judged above) are not."""
    keys = device_keys(document)
    bound = _implied(hass, keys, visible)
    out = []
    for key in sorted(k for k in keys - set(bound) if k not in held):
        parts = key.split(".")
        if len(parts) >= 2 and parts[0] in domains:
            continue
        out.append(
            f"{key}: linked to no device of this home, so the screen shows a fixed or sample value here. Bind it to "
            "an entity id from the list, or tell the person it stays fixed."
        )
    return out


def _lacking(
    hass: HomeAssistant, actions: dict[str, Any], visible: Container[str], own: dict[str, Any]
) -> dict[str, list[str]]:
    """{verb: what to say of each service it names that is not here}. One of a domain, or a script, that is not shared
    answers as one that is not here; `own`, the design's actions, were told already."""
    told = {name for _, name in named_actions(own)}
    domains = {"homeassistant", *(entity_id.partition(".")[0] for entity_id in visible)}
    out: dict[str, list[str]] = {}
    for verb, name in named_actions(actions):
        domain, _, service = name.lower().partition(".")
        may = domain in domains
        if domain == "script" and service not in ("turn_on", "turn_off", "toggle", "reload"):  # a script's own service
            script = er.async_get(hass).async_get_entity_id("script", "script", service) or f"script.{service}"
            may = script in visible
        if not (may or name in told) or not hass.services.has_service(domain, service):
            out.setdefault(verb, []).append(f"{verb}: there is no action {name}")
    return out


def _finding(kind: str, path: str, message: str) -> dict[str, str]:
    return {"id": kind, "path": path, "severity": "warning", "message": message}


def _path_of(document: dict[str, Any], verb: str) -> str:
    """Where a verb is written: its first mention, a component's own by its last part."""
    texts = [(path, text.removeprefix("/")) for path, text in _walk(document)]
    whole = next((path for path, text in texts if text == verb), None)
    return whole or next((path for path, text in texts if text and verb.endswith(f".{text}")), "")
