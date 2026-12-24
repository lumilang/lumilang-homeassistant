"""What an assistant link may learn of this Home Assistant (HA-80): the entities it may bind, with their values now.

An entity carries its id, domain, device class, unit, options, state and attribute values, read at the call and kept
nowhere; a service its field names and types. Never a template or a secret; friendly names and areas only when ticked;
safety domains (lock, alarm, siren, valve, a garage/door/gate cover) only as counts until ticked.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar, entity_registry as er
from homeassistant.helpers.service import async_get_all_descriptions

from . import assistant_document, pictures
from .calls import async_problems
from .lumilang import LumiLangError, parse_document

SAFETY = ("lock", "alarm_control_panel", "siren", "valve")
SAFETY_COVERS = ("garage", "door", "gate")
COVER = "cover"
SENSITIVE = ("person", "device_tracker", "camera")  # listed, but not ticked until the person does
HIDDEN_ATTRS = ("friendly_name", "entity_picture", "access_token", "token", "password")
MAX_VALUE = 200  # characters of a text value; longer ones and nested ones are left out
MAX_EXCLUDED = 500
_ID = re.compile(r"(?<![\w.])([a-z_]+)\.([a-z0-9_]+)(?!\w)")


def safety_of(entity_id: str, device_class: Any) -> str | None:
    """The safety group an entity belongs to (a domain, or `cover.garage`), else None."""
    domain = entity_id.partition(".")[0]
    if domain in SAFETY:
        return domain
    return f"{COVER}.{device_class}" if domain == COVER and device_class in SAFETY_COVERS else None


def normalise(raw: dict[str, Any] | None, domains: dict[str, int]) -> dict[str, Any]:
    """The person's choice, complete: ticked domains (default every ordinary one), names, areas, safety, exclusions."""
    raw = raw or {}
    ordinary = [d for d in sorted(domains) if d not in SAFETY and d not in SENSITIVE]
    return {
        "domains": sorted({d for d in raw.get("domains", ordinary) if d in domains and d not in SAFETY}),
        "names": raw.get("names") is True,
        "areas": raw.get("areas") is True,
        "safety": sorted({s for s in raw.get("safety", []) if isinstance(s, str)}),
        "exclude": sorted({e for e in raw.get("exclude", []) if isinstance(e, str)})[:MAX_EXCLUDED],
    }


def _field_types(fields: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, field in fields.items():
        if isinstance(field, dict) and isinstance(field.get("fields"), dict):  # a section
            out |= _field_types(field["fields"])
        else:
            selector = field.get("selector") if isinstance(field, dict) else None
            out[key] = next(iter(selector), "any") if isinstance(selector, dict) and selector else "any"
    return out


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
        if entity_id in consent["exclude"] or (group and group not in consent["safety"]):
            continue
        if group or domain in consent["domains"]:
            out[entity_id] = (domain, device_class)
    return out


def _value(v: Any) -> bool:
    return isinstance(v, (int, float, bool)) or (isinstance(v, str) and len(v) <= MAX_VALUE)


async def build(hass: HomeAssistant, consent: dict[str, Any], values: bool = True) -> dict[str, Any]:
    """The `bindings` answer for a consent; `values` False is its shape alone, which a consent's hash covers."""
    names = consent["names"]
    reg = er.async_get(hass)
    areas = ar.async_get(hass)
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
        item["attributes"] = sorted(a for a in attrs if a not in HIDDEN_ATTRS)
        if values:
            item["state"] = state.state
            item["values"] = {a: attrs[a] for a in item["attributes"] if _value(attrs[a])}
        if isinstance(attrs.get("options"), list):
            item["options"] = [o for o in attrs["options"] if isinstance(o, str)][:50]
        if names and (name := attrs.get("friendly_name")):
            item["name"] = name
        entry = reg.async_get(entity_id) if consent["areas"] else None
        if entry and entry.area_id and (area := areas.async_get_area(entry.area_id)):
            item["area"] = area.name
        out_entities.append(pictures.without(item, domain))
    allowed = {d for d, _ in shared(hass, consent).values()}
    # A safety domain's services are offered only when it is ticked; a ticked cover group offers the cover domain.
    descriptions = await async_get_all_descriptions(hass)
    services = [
        {"service": f"{domain}.{name}", "fields": _field_types((desc or {}).get("fields") or {})}
        for domain, by_name in sorted(descriptions.items())
        if domain in allowed
        for name, desc in sorted(by_name.items())
    ]
    _, safety = counts(hass)
    return {
        "entities": out_entities,
        "services": services,
        "safety": {g: n for g, n in sorted(safety.items()) if g not in consent["safety"]},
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
) -> list[dict[str, str]]:
    """What is wrong with a document as Home Assistant sees it: findings only, never a list of what HA has.

    An id not shared answers as an unknown one, so a check is no way to probe the house.
    """
    out: list[dict[str, str]] = []
    try:
        document = parse_document(document)
    except LumiLangError as err:
        return [{"id": "document", "path": "", "severity": "error", "message": str(err)}]
    if why := await assistant_document.async_refusal(hass, document, {"state": state, "bindings": bindings}):
        out.append({"id": "picture", "path": "", "severity": "error", "message": why})
    visible = shared(hass, consent)
    domains = {s.domain for s in hass.states.async_all()}
    for path, text in _walk(document):
        for m in _ID.finditer(text):
            entity_id = m.group(0)
            if m.group(1) not in domains:
                continue  # an ordinary dotted word
            if entity_id not in visible:
                out.append(
                    {
                        "id": "unknown_entity",
                        "path": path,
                        "severity": "warning",
                        "message": f"{entity_id}: no such entity",
                    }
                )
            elif safety_of(entity_id, visible[entity_id][1]):
                out.append(
                    {"id": "safety", "path": path, "severity": "warning", "message": f"{entity_id}: a safety entity"}
                )
    for message in await async_problems(hass, actions or {}, document):
        out.append({"id": "action", "path": "/actions", "severity": "warning", "message": message})
    return out
