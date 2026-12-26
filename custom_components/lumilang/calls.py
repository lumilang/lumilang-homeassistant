"""What a screen calls in HA: a service's and a script's fields, and a screen's call mappings.

A screen's `actions` maps an emitted verb to an HA action sequence, or to a call mapping (docs/api.md):

    cover.set: {call: script.set_blind, field: position, data: {speed: slow}}
    light.toggle:
      - {from: ceiling, call: light.toggle, target: {entity_id: light.ceiling}}

`call` is the service (a script's own, `script.<id>`, waits for its run and fails when it fails), `field` the
field the emit's `value` goes to, `data` the other fields' constants, `from` the node or key the emit must come
from. as_sequences() writes a mapping out as the action sequence it stands for; problems() says what it names
that HA lacks. @req HA-25
"""

from __future__ import annotations

from collections.abc import Callable
import json
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.service import async_get_all_descriptions, async_get_cached_service_description
import voluptuous as vol

from .lumilang import KEY_MAX, written_keys
from .write_out import async_readable

# A problem's status, as wiring's type check reports it.
MISSING, MISMATCH = "missing", "mismatch"
TARGETS = dict.fromkeys(("entity_id", "device_id", "area_id", "floor_id", "label_id"))  # data any service takes

CALL = vol.Schema(
    {
        vol.Required("call"): cv.service,
        vol.Optional("field"): cv.string,
        vol.Optional("data"): dict,
        vol.Optional("target"): dict,
        vol.Optional("from"): cv.string,
    }
)


def _mappings(v: Any) -> list[dict[str, Any]]:
    """A verb's call mappings; [] where it is an action sequence."""
    items = v if isinstance(v, list) else [v]
    return items if items and all(isinstance(x, dict) and "call" in x for x in items) else []


def only_from(key: str, steps: list[dict[str, Any]]) -> dict[str, Any]:
    """`steps`, run only for an emit from `key`."""
    same = f"{{{{ from == {json.dumps(key, ensure_ascii=False)} }}}}"  # Jinja does not join a \u surrogate pair
    return {"if": [{"condition": "template", "value_template": same}], "then": steps}


def _step(m: dict[str, Any]) -> dict[str, Any]:
    step: dict[str, Any] = {"action": m["call"]}
    if "target" in m:
        step["target"] = m["target"]
    data = {**(m.get("data") or {}), **({m["field"]: "{{ value }}"} if "field" in m else {})}
    if data:
        step["data"] = data
    if "from" not in m:
        return step
    return only_from(m["from"], [step])


def as_sequences(actions: dict[str, Any]) -> dict[str, Any]:
    """`actions` with each call mapping written out as its action sequence; raises vol.Invalid for a bad one."""
    out = {}
    for verb, v in actions.items():
        try:
            out[verb] = [_step(CALL(m)) for m in maps] if (maps := _mappings(v)) else v
        except vol.Invalid as err:
            raise vol.Invalid(f"actions.{verb}: {err}") from err
    return out


def checked(actions: dict[str, Any]) -> dict[str, Any]:
    """`actions` as written, once each call mapping in it is known to expand (a schema's validator)."""
    as_sequences(actions)
    return actions


def unknown_fields(where: str, service: str, names: list[str], known: dict[str, Any]) -> list[tuple[str, str]]:
    """The `names` a script that declares fields lacks; one declaring none takes any, and another service's
    description does not list all its schema takes (media_player.play_media), so it is left to HA."""
    if not known or not service.startswith("script."):
        return []
    return [(MISSING, f"{where}: {service} has no field {f}") for f in names if f not in known | TARGETS]


def problems(
    actions: dict[str, Any],
    fields: Callable[[str], dict[str, Any] | None],
    document: dict[str, Any] | None = None,
    services: bool = True,
) -> list[tuple[str, str]]:
    """[(status, message)]: what the call mappings name that HA lacks (a script's field; `services`: a missing
    service too), and every key the document has the panel write longer than lumilang's KEY_MAX bytes."""
    out = []
    for verb, v in actions.items():
        for m in _mappings(v):
            if (known := fields(str(m.get("call")))) is None:
                out += [(MISSING, f"{verb}: there is no action {m.get('call')}")] if services else []
                continue
            named = ([m["field"]] if "field" in m else []) + list(m.get("data") or {})
            out += unknown_fields(verb, m["call"], named, known)
    for key in sorted(written_keys(document or {})):
        if len(key.encode()) > KEY_MAX:
            out.append((MISMATCH, f"{key}: a key the panel sets, longer than the {KEY_MAX} bytes lumilang takes"))
    return out


def service_fields(hass: HomeAssistant, descriptions: dict[str, Any], service: str) -> dict[str, Any] | None:
    """A service's fields ({name: {required, default, selector, ...}}, a section's flattened); None: no such service."""
    domain, _, name = service.partition(".")
    if not hass.services.has_service(domain, name):
        return None
    out: dict[str, Any] = {}
    for key, field in ((descriptions.get(domain, {}).get(name) or {}).get("fields") or {}).items():
        out |= field["fields"] if isinstance(field, dict) and "fields" in field else {key: field}
    return out


async def async_problems(hass: HomeAssistant, actions: dict[str, Any], document: dict[str, Any] | None) -> list[str]:
    """problems() against HA now, as messages."""
    if document is not None:
        document = await async_readable(hass, document)
    descriptions = await async_get_all_descriptions(hass) if any(map(_mappings, actions.values())) else {}
    return [m for _, m in problems(actions, lambda s: service_fields(hass, descriptions, s), document)]


def missing_actions(hass: HomeAssistant, actions: dict[str, Any]) -> list[str]:
    """What the action sequences name, at any depth, that HA lacks: a tap would fail on it. A templated name is left
    to the tap, a call mapping to problems()."""

    def named(value: Any) -> list[str]:
        if isinstance(value, dict):
            own = [value[k] for k in ("action", "service") if isinstance(value.get(k), str)]
            return own + [n for k, v in value.items() if k not in ("data", "target", "variables") for n in named(v)]
        return [n for v in value for n in named(v)] if isinstance(value, list) else []

    return [
        f"{verb}: there is no action {name}"
        for verb, steps in actions.items()
        for name in dict.fromkeys(named(steps))
        if "{" not in name and not hass.services.has_service(*name.partition(".")[::2])
    ]


def script_service(hass: HomeAssistant, reg: er.RegistryEntry | None) -> dict[str, Any] | None:
    """A script's own service and its fields (`script.<its id>`): what running it with its fields calls."""
    if reg is None or reg.domain != "script":
        return None
    # The script integration caches each script's description as it registers it.
    desc = async_get_cached_service_description(hass, "script", reg.unique_id) or {}
    return {"service": f"script.{reg.unique_id}", "fields": dict(desc.get("fields") or {})}


def scripts(hass: HomeAssistant, entity_ids: Any = None) -> dict[str, dict[str, Any]]:
    """Each script's own service and fields, by entity id: `entity_ids`' scripts, or every script."""
    ids = (
        hass.states.async_entity_ids("script") if entity_ids is None else [e for e in entity_ids if e[:7] == "script."]
    )
    reg = er.async_get(hass)
    return {e: s for e in ids if (s := script_service(hass, reg.async_get(e)))}
