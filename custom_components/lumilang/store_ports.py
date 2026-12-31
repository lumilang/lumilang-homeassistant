"""A store design's ports (HA-30, HA-76, CLD-69): what it reads from a home, which of this home's entities could feed
each one, and whether a person's mapping holds. Pure functions over `hass.states` and the registries; no network.

A port is a state key the document reads (`{"$": key}`). A shared version names its ports in `bindings.json`
(format 1); an older version without one falls back to the state keys its document reads, each optional. A port nobody
mapped reaches a panel as missing; its sample value is the preview's. Safety entities (locks, alarm panels,
garage/gate/door covers, ...) are never picked by themselves and are offered only to a port that names that class.
"""

from __future__ import annotations

import re
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er

from .bindings import ON_OFF, TWO_STATE
from .connect_hints import pictures
from .controls import SAFETY, SAFETY_COVERS, safety_of
from .lumilang import panel_only_keys, state_keys
from .spec import PAGE_KEY

FORMAT = 1
MAX_PORTS = 64
MAX_CANDIDATES = 8
KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
DOMAIN_RE = re.compile(r"^(\*|[a-z_]{1,40})$")
SERVICE = re.compile(r"^[a-z_]+\.[a-z_]+$")
CONTROL = re.compile(r"^[a-z_]{1,40}$")
# What the author says of a need, in words for a person: plain text, never markup and never an instruction to an AI.
TEXTS = (("name_hint", 80), ("description", 160), ("group", 40))
AWAY = ("unavailable", "unknown")
AS = ("number", "string", "bool", "auto")
# A port of one of these is never bound by itself (HA-30): it may only be chosen by hand.
SAFETY_DOMAINS = (*SAFETY, "cover")
_ENTITY_KEY = re.compile(r"^([a-z_]+)\.([a-z0-9_]+)(?:\.([a-z0-9_]+))?$")


class PortsError(Exception):
    """A bindings file this integration cannot use: `bad_bindings` (with the path) or `needs_newer`."""

    def __init__(self, code: str, path: str = "") -> None:
        super().__init__(f"{code}: {path}" if path else code)
        self.code, self.path = code, path


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _str(v: Any, cap: int) -> str | None:
    return v if isinstance(v, str) and len(v) <= cap else None


def parse_bindings_file(raw: Any) -> list[dict[str, Any]]:
    """The ports of a `bindings.json` (PLAN §3.1), checked; PortsError naming the first path that does not hold."""
    if not isinstance(raw, dict) or not isinstance(raw.get("format"), int):
        raise PortsError("bad_bindings", "/format")
    if raw["format"] > FORMAT:
        raise PortsError("needs_newer")
    ports = raw.get("ports")
    if not isinstance(ports, list) or len(ports) > MAX_PORTS:
        raise PortsError("bad_bindings", "/ports")
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for i, p in enumerate(ports):
        at = f"/ports/{i}"
        if not isinstance(p, dict) or not isinstance(p.get("key"), str) or not KEY.match(p["key"]) or p["key"] in seen:
            raise PortsError("bad_bindings", f"{at}/key")
        if not isinstance(p.get("domain"), str) or not DOMAIN_RE.match(p["domain"]):
            raise PortsError("bad_bindings", f"{at}/domain")
        direction = p.get("direction", "in")
        if direction not in ("in", "out"):
            raise PortsError("bad_bindings", f"{at}/direction")
        port: dict[str, Any] = {
            "key": p["key"],
            "direction": direction,
            "domain": p["domain"],
            "required": p.get("required", True) is True,
        }
        for field, cap in (*TEXTS, ("device_class", 32), ("unit", 32), ("attribute", 64)):
            if p.get(field) is not None:
                if (v := _str(p[field], cap)) is None:
                    raise PortsError("bad_bindings", f"{at}/{field}")
                port[field] = v
        if p.get("as") is not None:
            if p["as"] not in AS:
                raise PortsError("bad_bindings", f"{at}/as")
            port["as"] = p["as"]
        if p.get("range") is not None:  # the screen's own scale for the value (R77)
            span = p["range"]
            if not (isinstance(span, list) and len(span) == 2 and all(_number(x) for x in span) and span[0] != span[1]):
                raise PortsError("bad_bindings", f"{at}/range")
            port["range"] = [float(x) for x in span]
        if direction == "out":
            if p.get("control") is not None:  # the kind of control a connected button wants: `toggle`, `brightness`
                if not isinstance(p["control"], str) or not CONTROL.match(p["control"]):
                    raise PortsError("bad_bindings", f"{at}/control")
                port["control"] = p["control"]
            elif not isinstance(p.get("service"), str) or not SERVICE.match(p["service"]):
                raise PortsError("bad_bindings", f"{at}/service")
            if p.get("service") is not None:
                if not isinstance(p["service"], str) or not SERVICE.match(p["service"]):
                    raise PortsError("bad_bindings", f"{at}/service")
                port["service"] = p["service"]
            port["required"] = False  # an output is installed unbound this round (PLAN §5.5)
        seen.add(p["key"])
        out.append(port)
    return out


def legacy_ports(document: dict[str, Any], sample: dict[str, Any]) -> list[dict[str, Any]]:
    """A version without a bindings file: every key its document reads, optional, with its sample value; a key that
    names an entity (`sensor.outdoor`, the author's own) suggests its domain."""
    out = []
    for key in sorted(state_keys(document)):
        m = _ENTITY_KEY.match(key)
        port: dict[str, Any] = {"key": key, "direction": "in", "domain": m[1] if m else "*", "required": False}
        if m and m[3]:
            port["attribute"] = m[3]
        if key in sample:
            port["sample"] = sample[key]
        out.append(port)
    return out[:MAX_PORTS]


def is_safety_port(port: dict[str, Any]) -> bool:
    return port["domain"] in SAFETY_DOMAINS or port.get("device_class") in SAFETY_COVERS


def _safety_allowed(port: dict[str, Any], st: State) -> bool:
    """A safety entity goes only to a port naming its class: its domain, or the cover's device class."""
    group = safety_of(st.entity_id, st.attributes.get("device_class"))
    if group is None:
        return True
    if group.startswith("cover."):
        return port["domain"] == "cover" and port.get("device_class") == group.partition(".")[2]
    return port["domain"] == group


def _tokens(text: str | None) -> set[str]:
    return {t for t in re.split(r"[^a-z0-9]+", (text or "").lower()) if len(t) > 2}


class Places:
    """Each entity's area (its own, else its device's) and the area names, read once per answer."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.ents, self.devs, self.areas = er.async_get(hass), dr.async_get(hass), ar.async_get(hass)

    def area_of(self, entity_id: str) -> str | None:
        ent = self.ents.async_get(entity_id)
        if ent is None:
            return None
        if ent.area_id:
            return ent.area_id
        dev = self.devs.async_get(ent.device_id) if ent.device_id else None
        return dev.area_id if dev else None

    def device_area(self, device_id: str | None) -> str | None:
        dev = self.devs.async_get(device_id) if device_id else None
        return dev.area_id if dev else None

    def name(self, area_id: str | None) -> str | None:
        area = self.areas.async_get_area(area_id) if area_id else None
        return area.name if area else None


def candidates(
    hass: HomeAssistant, port: dict[str, Any], panel_area: str | None = None, places: Places | None = None
) -> tuple[list[dict[str, Any]], str | None]:
    """At most MAX_CANDIDATES entities for a port, best first, and the one picked by itself (or None).

    Ranked by domain (required) > device class > unit > the panel's area > words of the hint; picked by itself only
    when exactly one strong candidate exists and neither port nor entity is a safety one (HA-30)."""
    if port["direction"] != "in":
        return [], None
    places = places or Places(hass)
    domain = port["domain"]
    states = hass.states.async_all(domain) if domain != "*" else hass.states.async_all()
    hint = _tokens(port.get("name_hint")) | _tokens(port["key"])
    scored = []
    for st in states:
        if not _safety_allowed(port, st):
            continue
        if port.get("attribute") and port["attribute"] not in st.attributes:
            continue
        why: list[str] = ["domain"] if domain != "*" else []
        score = 1 if domain != "*" else 0
        dc = st.attributes.get("device_class")
        if port.get("device_class"):
            if dc == port["device_class"]:
                score, why = score + 8, [*why, "device_class"]
            else:
                continue  # a humidity sensor is no candidate for a temperature port, a blind none for a garage door
        unit = st.attributes.get("unit_of_measurement")
        if port.get("unit") and unit == port["unit"]:
            score, why = score + 4, [*why, "unit"]
        area = places.area_of(st.entity_id)
        if panel_area and area == panel_area:
            score, why = score + 2, [*why, "area"]
        overlap = len(hint & (_tokens(st.entity_id) | _tokens(st.name)))
        if overlap:
            score, why = score + min(overlap, 3), [*why, "name"]
        if domain == "*" and not overlap:
            continue
        scored.append((score, st, area, unit, why))
    scored.sort(key=lambda s: (s[1].state in AWAY, -s[0], s[1].entity_id))  # what says nothing now stands last
    out = [
        {
            "entity_id": st.entity_id,
            "name": st.name,
            "area": places.name(area),
            "state": st.state[:64],
            "unit": unit if isinstance(unit, str) else None,
            "score": score,
            "why": why,
        }
        for score, st, area, unit, why in scored[:MAX_CANDIDATES]
    ]
    auto = None
    strong = [c for c in out if c["state"] not in AWAY and ("device_class" in c["why"] or not port.get("device_class"))]
    if (
        domain != "*"
        and len(strong) == 1
        and not is_safety_port(port)
        and safety_of(strong[0]["entity_id"], hass.states.get(strong[0]["entity_id"]).attributes.get("device_class"))
        is None
    ):
        auto = strong[0]["entity_id"]
    return out, auto


def check(hass: HomeAssistant, ports: list[dict[str, Any]], mapping: dict[str, str]) -> list[dict[str, Any]]:
    """What is wrong with a mapping: errors block an install (a required port unmapped, a wrong domain, a safety entity
    on a port not naming it), warnings say what will look off (unit, device class, unavailable)."""
    found: list[dict[str, Any]] = []
    by_key = {p["key"]: p for p in ports}
    for key in mapping:
        if key not in by_key:
            found.append({"port": key, "code": "unknown_port", "level": "error", "detail": {}})
    for port in ports:
        key = port["key"]
        entity_id = mapping.get(key)
        if not entity_id:
            if port["required"] and port["direction"] == "in":
                found.append({"port": key, "code": "missing_required", "level": "error", "detail": {}})
            continue
        st = hass.states.get(entity_id)
        domain = entity_id.partition(".")[0]
        if port["domain"] != "*" and domain != port["domain"]:
            found.append(
                {
                    "port": key,
                    "code": "wrong_domain",
                    "level": "error",
                    "detail": {"have": domain, "want": port["domain"]},
                }
            )
            continue
        if st is None:
            found.append({"port": key, "code": "entity_unavailable", "level": "warning", "detail": {"have": entity_id}})
            continue
        if not _safety_allowed(port, st):
            found.append({"port": key, "code": "safety_class", "level": "error", "detail": {"have": entity_id}})
            continue
        if st.state in ("unavailable", "unknown"):
            found.append({"port": key, "code": "entity_unavailable", "level": "warning", "detail": {"have": st.state}})
        dc = st.attributes.get("device_class")
        if port.get("device_class") and dc != port["device_class"]:
            found.append(
                {
                    "port": key,
                    "code": "device_class_mismatch",
                    "level": "warning",
                    "detail": {"have": str(dc or ""), "want": port["device_class"]},
                }
            )
        unit = st.attributes.get("unit_of_measurement")
        if port.get("unit") and unit != port["unit"]:
            found.append(
                {
                    "port": key,
                    "code": "unit_mismatch",
                    "level": "warning",
                    "detail": {"have": str(unit or ""), "want": port["unit"]},
                }
            )
        if port.get("attribute") and port["attribute"] not in st.attributes:
            found.append(
                {"port": key, "code": "missing_attribute", "level": "warning", "detail": {"want": port["attribute"]}}
            )
    return found


def sidecar_bindings(
    hass: HomeAssistant, ports: list[dict[str, Any]], mapping: dict[str, str], numeric: set[str]
) -> dict[str, dict[str, Any]]:
    """The mapping as a sidecar's `bindings` (BINDINGS_SCHEMA): a two-state entity reads 1/0 where the document reads
    its key as a number, as `bindings.implied` does."""
    out: dict[str, dict[str, Any]] = {}
    for port in ports:
        entity_id = mapping.get(port["key"])
        if not entity_id or port["direction"] != "in":
            continue
        spec: dict[str, Any] = {"entity_id": entity_id}
        if port.get("attribute"):
            spec["attribute"] = port["attribute"]
        if port.get("as") and port["as"] != "auto":
            spec["as"] = port["as"]
        elif entity_id.partition(".")[0] in TWO_STATE and port["key"] in numeric and not port.get("attribute"):
            spec["map"] = dict(ON_OFF)
        out[port["key"]] = spec
    return out


def unmapped_state(sidecar: dict[str, Any], document: dict[str, Any]) -> dict[str, str | None]:
    """What a panel is sent for the inputs of an installed store design or a connected screen that follow no entity:
    null, not the sample its sidecar holds, and not nothing, for a panel keeps what it was last sent for a key left
    out."""  # @req HA-76 @req HA-145
    ports = (sidecar.get("store") or {}).get("ports") or []
    keys = {port["key"] for port in ports if port["direction"] == "in"}
    if len(ports) == MAX_PORTS:  # a pin lists no more: the design may read others
        keys |= state_keys(document)
    keys |= set((sidecar.get("connect") or {}).get("inputs") or [])
    return missing_inputs(document, keys, sidecar.get("bindings") or {})


def missing_inputs(document: dict[str, Any], keys: set[str], bindings: dict[str, Any]) -> dict[str, str | None]:
    """Those of `keys` that follow no entity, as missing. The page a document opens on and what only its own controls
    write are the panel's, never a reading: they start as the design says. A picture's key is "", as the camera feed
    says it when it has none: the design shows what it keeps for that, where null would draw an empty picture."""
    own = set(bindings) | {PAGE_KEY} | panel_only_keys(document)
    out: dict[str, str | None] = dict.fromkeys(sorted(keys - own))
    empty = (keys - own) & pictures(document)
    return out | dict.fromkeys(sorted((empty | {f"{key}_since" for key in empty}) - own), "")


PORT_FIELDS = (
    "key",
    "direction",
    "domain",
    "required",
    "device_class",
    "unit",
    "attribute",
    "as",
    "service",
    "range",
    "control",
)


def port_snapshot(ports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What a pin keeps of a version's ports (STORE_PIN): the fields a check, a re-map and an update compare."""
    return [{k: p[k] for k in PORT_FIELDS if k in p} for p in ports]


def changed_ports(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[str]:
    """The keys of a newer version's ports that are new, or whose domain or unit changed: an update asks only these."""
    before = {p["key"]: p for p in old}
    return [
        p["key"]
        for p in new
        if p["key"] not in before
        or before[p["key"]]["domain"] != p["domain"]
        or before[p["key"]].get("unit") != p.get("unit")
    ]
