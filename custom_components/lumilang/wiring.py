"""Typed wiring: the types a tile's inputs take, what each HA thing offers of them, and which tile fits it.

A tile kind (tiles.KINDS) has inputs (KIND_INPUTS), each of one type (TYPES). An entity offers typed parts
(OFFERS), by its domain, its supported_features and its attributes. A kind fits an entity when the entity offers
every input the kind always draws; a kind a domain owns (tiles.OWN_KIND) fits that domain only, as its builder
calls the domain's own services. The toggle and button rows are tiles.TOGGLE_DOMAINS and tiles.BUTTON_DOMAINS,
which the builders call, so the typed model says what the compiler does. @req HA-5
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, NamedTuple

import voluptuous as vol

from .bindings import SOURCES
from .calls import MISMATCH, MISSING, as_sequences, problems
from .tiles import (
    _ARM,
    ALIASES,
    BUTTON_DOMAINS,
    OWN_KIND,
    TOGGLE_DOMAINS,
    Entity,
    default_kind,
    default_size,
    field_control,
)

# The input types.
ONOFF = "onoff"  # switched on and off, and read as on or off
NUMBER = "number"  # a settable number: range, step and unit
VALUE = "value"  # a readable value: its unit or device class
RUN = "run"  # runs: a script, scene, button or service, with its fields
OPTIONS = "options"  # one of a list of options is selected
PAGE = "page"  # a page of the design
TIME, DATE, NAV = "time", "date", "nav"  # the panel's own: its clock, its date, its page navigation
TYPES = (ONOFF, NUMBER, VALUE, RUN, OPTIONS, PAGE, TIME, DATE, NAV)
PANEL_SOURCES = (TIME, DATE, NAV)  # bound by the panel itself: they count as bound


class Attr(NamedTuple):
    """A detail read from the entity's attribute `name`, `default` when it has none."""

    name: str
    default: Any = None


TEMP_UNIT = "temp_unit"  # the unit is HA's temperature unit
ARM_MODES = "arm_modes"  # the options are the alarm modes the panel supports (tiles._ARM)
DIMMABLE = "dimmable"  # a light with a colour mode beyond on/off
PCT = {"lo": 0, "hi": 100, "step": 1, "unit": "%"}


class Row(NamedTuple):
    """One typed part an entity of a domain offers, when it has `bits` (any of them) and `needs`."""

    type: str
    part: str
    service: str | None = None  # sets or runs it; None: read only
    field: str | None = None  # the service's data field the value goes in
    attribute: str | None = None  # read from this attribute; None: the state
    bits: int = 0  # needs one of these supported_features bits; 0: none
    needs: str | None = None  # needs this attribute (or DIMMABLE)
    detail: dict[str, Any] = {}  # noqa: RUF012  # lo, hi, step, unit, options: a value or an Attr


# supported_features an entity needs for its toggle's services (tiles.TOGGLE_DOMAINS); a domain not listed needs none.
ONOFF_BITS = {
    "cover": 1 | 2,  # OPEN | CLOSE
    "valve": 1 | 2,
    "media_player": 1 | 16384,  # PAUSE | PLAY
    "vacuum": 8192 | 16,  # START | RETURN_HOME
    "siren": 1 | 2,  # TURN_ON | TURN_OFF
}


def _setpoint(domain: str, lo: float, hi: float) -> Row:
    detail = {"lo": Attr("min_temp", lo), "hi": Attr("max_temp", hi), "step": Attr("target_temp_step", 0.5)}
    return Row(
        NUMBER,
        "setpoint",
        f"{domain}.set_temperature",
        "temperature",
        "temperature",
        1,
        None,
        detail | {"unit": TEMP_UNIT},
    )


def _set_value(domain: str) -> Row:
    detail = {
        "lo": Attr("min", 0),
        "hi": Attr("max", 100),
        "step": Attr("step", 1),
        "unit": Attr("unit_of_measurement"),
    }
    return Row(NUMBER, "value", f"{domain}.set_value", "value", None, 0, None, detail)


def _choice(part: str, service: str, field: str, options: str, attribute: str | None, bits: int = 0) -> Row:
    return Row(OPTIONS, part, service, field, attribute, bits, options, {"options": Attr(options, [])})


# Every domain's typed parts beyond its state (every entity is a readable VALUE) and its toggle and run services.
OFFERS: dict[str, tuple[Row, ...]] = {
    "light": (Row(NUMBER, "brightness", "light.turn_on", "brightness_pct", "brightness", 0, DIMMABLE, PCT),),
    "fan": (
        Row(NUMBER, "speed", "fan.set_percentage", "percentage", "percentage", 1, None, PCT),
        _choice("preset", "fan.set_preset_mode", "preset_mode", "preset_modes", "preset_mode", 8),
    ),
    "cover": (
        Row(NUMBER, "position", "cover.set_cover_position", "position", "current_position", 4, None, PCT),
        Row(NUMBER, "tilt", "cover.set_cover_tilt_position", "tilt_position", "current_tilt_position", 128, None, PCT),
    ),
    "valve": (Row(NUMBER, "position", "valve.set_valve_position", "position", "current_position", 4, None, PCT),),
    "media_player": (
        Row(NUMBER, "volume", "media_player.volume_set", "volume_level", "volume_level", 4, None, PCT),
        _choice("source", "media_player.select_source", "source", "source_list", "source", 2048),
        Row(RUN, "next", "media_player.media_next_track", bits=32),
        Row(RUN, "previous", "media_player.media_previous_track", bits=16),
    ),
    "climate": (
        _setpoint("climate", 7, 35),
        _choice("mode", "climate.set_hvac_mode", "hvac_mode", "hvac_modes", None),
        _choice("preset", "climate.set_preset_mode", "preset_mode", "preset_modes", "preset_mode", 16),
        _choice("fan_mode", "climate.set_fan_mode", "fan_mode", "fan_modes", "fan_mode", 8),
        Row(VALUE, "current", attribute="current_temperature", needs="current_temperature", detail={"unit": TEMP_UNIT}),
    ),
    "water_heater": (
        _setpoint("water_heater", 30, 60),
        _choice("mode", "water_heater.set_operation_mode", "operation_mode", "operation_list", None, 2),
    ),
    "humidifier": (
        Row(
            NUMBER,
            "humidity",
            "humidifier.set_humidity",
            "humidity",
            "humidity",
            0,
            "humidity",
            {"lo": Attr("min_humidity", 0), "hi": Attr("max_humidity", 100), "step": 1, "unit": "%"},
        ),
        _choice("mode", "humidifier.set_mode", "mode", "available_modes", "mode", 1),
    ),
    "number": (_set_value("number"),),
    "input_number": (_set_value("input_number"),),
    "select": (_choice("option", "select.select_option", "option", "options", None),),
    "input_select": (_choice("option", "input_select.select_option", "option", "options", None),),
    "alarm_control_panel": (
        Row(OPTIONS, "arm", "alarm_control_panel.alarm_arm_*", "code", None, 0, None, {"options": ARM_MODES}),
    ),
    "lock": (Row(RUN, "open", "lock.open", bits=1),),
    "timer": (Row(RUN, "cancel", "timer.cancel"),),
    "vacuum": (Row(RUN, "dock", "vacuum.return_to_base", bits=16),),
}


class Input(NamedTuple):
    """One input of a tile kind: its type, the part of the entity it takes, and when the tile draws it."""

    name: str
    type: str
    part: str | None = None  # this part only; None: any part of the type
    size: str | None = None  # drawn at this size or larger only ("2x1": wide, "2x2"); None: always


# What each kind's builder draws from its entity (tiles.BUILDERS); `lumilang` is a raw node, its bindings its own.
KIND_INPUTS: dict[str, tuple[Input, ...]] = {
    "toggle": (Input("on", ONOFF),),
    "button": (Input("run", RUN, "run"),),
    "sensor": (Input("value", VALUE, "state"),),
    "light": (Input("on", ONOFF), Input("brightness", NUMBER, "brightness", "2x1")),
    "fan": (Input("on", ONOFF),),
    "cover": (Input("on", ONOFF),),
    "lock": (Input("on", ONOFF),),
    "vacuum": (Input("on", ONOFF),),
    "timer": (Input("on", ONOFF),),
    "media": (Input("play", ONOFF), Input("volume", NUMBER, "volume", "2x2")),
    "climate": (Input("setpoint", NUMBER, "setpoint"),),
    "weather": (Input("value", VALUE, "state"),),
    "camera": (
        Input("value", VALUE, "state"),
    ),  # its picture is a feed's, not an input; the state reads whether it has one
    "select": (Input("option", OPTIONS, "option"),),
    "number": (Input("value", NUMBER, "value"),),
    "alarm": (Input("mode", OPTIONS, "arm"),),
    "clock": (Input("time", TIME), Input("date", DATE)),
    "page": (Input("page", PAGE),),
    "lumilang": (),
    "energy_today": (),  # its meters are HA's Energy preferences' too, read by a binding (HA-73)
    "energy": (),  # its sensors are HA's Energy preferences', read at each compile (HA-45)
}
_AREA = {"1x1": 1, "2x1": 2, "2x2": 4}


def dimmable(attrs: dict[str, Any]) -> bool:
    """A light's: it has a colour mode beyond on and off."""
    return bool(set(attrs.get("supported_color_modes") or []) - {"onoff"})


def _has(attrs: dict[str, Any], bits: int, row: Row) -> bool:
    if row.bits and not bits & row.bits:
        return False
    if row.needs == DIMMABLE:
        return dimmable(attrs)
    return row.needs is None or attrs.get(row.needs) is not None


def _resolve(v: Any, attrs: dict[str, Any], bits: int, temp_unit: str) -> Any:
    if isinstance(v, Attr):
        return attrs.get(v.name, v.default)
    if v == TEMP_UNIT:
        return temp_unit
    if v == ARM_MODES:
        return ["disarm", *(name for bit, name, _ in _ARM if bits & bit)]
    return v


def rows(domain: str) -> tuple[Row, ...]:
    """Every part a domain can offer: its state, its toggle, its run service, then OFFERS'."""
    out = [Row(VALUE, "state", detail={"unit": Attr("unit_of_measurement"), "device_class": Attr("device_class")})]
    if domain in TOGGLE_DOMAINS:
        _lit, on, off = TOGGLE_DOMAINS[domain]
        out.append(
            Row(ONOFF, "state", f"{domain}.{on}", bits=ONOFF_BITS.get(domain, 0), detail={"off": f"{domain}.{off}"})
        )
    if domain in BUTTON_DOMAINS:
        out.append(Row(RUN, "run", f"{domain}.{BUTTON_DOMAINS[domain]}"))
    return (*out, *OFFERS.get(domain, ()))


def offers(entity: Entity, temp_unit: str = "°C", script: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """What `entity` offers now: each typed part with its service and details. `script` is a script's own
    service ({service, fields}, script_service()): a script with fields runs by it, with them."""
    attrs = entity.attributes
    bits = int(attrs.get("supported_features") or 0)
    out = []
    for row in rows(entity.domain):
        if not _has(attrs, bits, row):
            continue
        offer: dict[str, Any] = {"type": row.type, "part": row.part}
        offer |= {k: v for k in ("service", "field", "attribute") if (v := getattr(row, k)) is not None}
        offer |= {k: r for k, v in row.detail.items() if (r := _resolve(v, attrs, bits, temp_unit)) is not None}
        if row.type == RUN and row.part == "run" and script and script.get("fields"):
            offer |= script
        out.append(offer)
    return out


def types_of(entity: Entity) -> set[str]:
    return {o["type"] for o in offers(entity)}


def domains_of(kind: str) -> tuple[str, ...]:
    """The domains a kind is for: those that own it (tiles.OWN_KIND); () for a kind any domain may take."""
    return tuple(d for d, k in OWN_KIND.items() if k == kind)


def drawn(inp: Input, size: str, features: list[str] | None = None) -> bool:
    """Whether a tile of `size` showing `features` (None: all it has) draws `inp`."""
    if inp.size and _AREA.get(size, 1) < _AREA[inp.size]:
        return False
    return features is None or inp.size is None or inp.name in features


def unmet(
    kind: str, entity: Entity, size: str | None = None, features: list[str] | None = None, found: list | None = None
) -> list[tuple[Input, str]]:
    """The inputs a `kind` tile of `size` (its default when None) draws that `entity` does not offer, with why."""
    inputs = [i for i in KIND_INPUTS[kind] if drawn(i, size or default_size(kind, entity), features)]
    owners = domains_of(kind)
    if owners and entity.domain not in owners:
        return [(i, f"a {kind} tile is for {' or '.join(owners)}") for i in inputs]
    have = offers(entity) if found is None else found
    return [
        (i, f"{entity.entity_id} offers no {i.part or i.type} ({i.type})")
        for i in inputs
        if not any(o["type"] == i.type and i.part in (None, o["part"]) for o in have)
    ]


def fits(kind: str, entity: Entity, size: str | None = None) -> bool:
    return not unmet(kind, entity, size)


def kind_for(entity: Entity) -> str:
    """The tile an entity gets: its domain's own (tiles.default_kind) when it offers what that draws, else a
    toggle, a button, or a sensor (which fits anything)."""
    found = offers(entity)
    for kind in (default_kind(entity.domain), "toggle", "button"):
        if not unmet(kind, entity, None, None, found):
            return kind
    return "sensor"


def inputs_table() -> dict[str, list[dict[str, Any]]]:
    """KIND_INPUTS as the editor reads it: {kind: [{name, type, part, size, domains}]}."""
    return {
        kind: [
            {"name": i.name, "type": i.type, "part": i.part, "size": i.size, "domains": list(domains_of(kind))}
            for i in inputs
        ]
        for kind, inputs in KIND_INPUTS.items()
    }


def offers_table() -> dict[str, Any]:
    """What `offers` and `kind_for` read, as the editor's own chooser reads them (scripts/browser_compiler.py writes
    it to data.json): each domain's rows as [type, part, bits, needs] (a domain not listed: its state only), and
    KIND_INPUTS. The setup and the palette choose a tile by these, so they never choose one `check` flags."""
    domains = sorted({*TOGGLE_DOMAINS, *BUTTON_DOMAINS, *OFFERS})
    return {
        "ROWS": {d: [[r.type, r.part, r.bits, r.needs] for r in rows(d)] for d in domains},
        "DEFAULT": [[r.type, r.part, r.bits, r.needs] for r in rows("")],
        "DIMMABLE": DIMMABLE,
        "INPUTS": inputs_table(),
    }


# --- automatic wiring -------------------------------------------------------------------------


class WireError(ValueError):
    """A pick that cannot become a tile: nothing on it to show, or no such thing."""


def as_tile(entity: Entity, kind: str) -> dict[str, Any]:
    """A spec tile of `kind` for `entity`: the kind stays implied where it is the domain's default."""
    return {"entity": entity.entity_id} | ({} if kind == default_kind(entity.domain) else {"tile": kind})


def unfilled(fields: dict[str, Any], data: dict[str, Any]) -> list[str]:
    """The required fields of a service `data` gives no value."""
    return [k for k, f in fields.items() if isinstance(f, dict) and f.get("required") and k not in data]


def _script_data(offer: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """A script with fields: each field's default as the tile's `data`; the required fields with none."""
    fields = offer.get("fields") or {}
    data = {k: f["default"] for k, f in fields.items() if isinstance(f, dict) and "default" in f}
    return data, unfilled(fields, data)


def script_problems(tile: dict[str, Any], script: dict[str, Any]) -> list[tuple[str, str]]:
    """A script tile's `field` and `data` against the script's fields: [(status, message)]."""  # @req HA-25
    eid, fields = tile["entity"], script.get("fields") or {}
    name, data = tile.get("field"), tile.get("data") or {}
    out = [(MISSING, f"{eid} has no field {k}") for k in [*([name] if name else []), *data] if k not in fields]
    if name in fields and field_control(fields[name]) is None:
        out.append((MISMATCH, f"{eid}'s field {name} takes nothing a control sends: the tile is a button"))
    if need := unfilled(fields, {**data, **({name: 0} if name else {})}):
        out.append((MISMATCH, f"{eid} runs without {', '.join(need)}"))
    return out


def wire_entity(entity: Entity, temp_unit: str = "°C", script: dict[str, Any] | None = None) -> dict[str, Any]:
    """An entity as a tile, every part wired: `tile` (the spec's), `kind`, `size`, and `parts`, each drawn input
    with the offer that fills it ({input, type, part, service?, attribute?, ...})."""
    found = offers(entity, temp_unit, script)
    kind = kind_for(entity)
    size = default_size(kind, entity)
    tile = as_tile(entity, kind)
    parts, missing = [], []
    for inp in KIND_INPUTS[kind]:
        offer = next((o for o in found if o["type"] == inp.type and inp.part in (None, o["part"])), None)
        if offer is None or not drawn(inp, size):
            continue
        if inp.type == RUN:
            data, missing = _script_data(offer)
            if data:
                tile["data"] = data
        parts.append({"input": inp.name, **offer})
    return _wired(tile, kind, size, parts, missing)


def wire_service(
    service: str, entity: Entity | None, data: dict[str, Any], fields: dict[str, Any] | None
) -> dict[str, Any]:
    """A service call as a button showing the entity it acts on: `fields` are the service's (None: no such
    service); the required ones `data` leaves out are listed as `unfilled`."""
    if fields is None:
        raise WireError(f"no service {service}")
    if entity is None:
        raise WireError(f"{service} needs an entity to act on: its tile shows that entity")
    step: dict[str, Any] = {"action": service, "target": {"entity_id": entity.entity_id}}
    if data:
        step["data"] = data
    tile = {"entity": entity.entity_id, "tile": "button", "tap": [step]}
    part = {"input": "run", "type": RUN, "part": "run", "service": service, "fields": fields}
    return _wired(tile, "button", "1x1", [part], unfilled(fields, data))


def _wired(tile: dict[str, Any], kind: str, size: str, parts: list, missing: list[str]) -> dict[str, Any]:
    return {"tile": tile, "kind": kind, "size": size, "parts": parts} | ({"unfilled": missing} if missing else {})


# --- the type checker -------------------------------------------------------------------------

# A binding's status. A mismatch is only made through an explicit override (a tile's `override: true`), which is
# then reported as one: badged, and still checked for what can be (the service exists, the value is a number).
OK, OVERRIDE = "ok", "override"  # and calls.MISMATCH, calls.MISSING
UNAVAILABLE = "unavailable"  # the entity is there, but HA has no value for it now (display-fleet HA-11)


@dataclass
class World:
    """What the checker reads from HA: entities as they are now, a service's fields (None: no such service), a
    script's own service ({service, fields}), and how many pages the design has."""

    entity: Callable[[str], Entity | None]
    fields: Callable[[str], dict[str, Any] | None]
    script: Callable[[str], dict[str, Any] | None] = lambda _e: None
    pages: int = 1


def _templated(v: Any) -> bool:
    return isinstance(v, str) and ("{{" in v or "{%" in v)


def _number(v: Any) -> bool:
    try:
        float(v)
    except (TypeError, ValueError):
        return False
    return True


def _steps(v: Any) -> list[dict[str, Any]]:
    """Every service call in an action sequence, however deep (`if`/`then`, `choose`, `parallel`, ...)."""
    if isinstance(v, list):
        return [s for x in v for s in _steps(x)]
    if not isinstance(v, dict):
        return []
    here = [v] if isinstance(v.get("action") or v.get("service"), str) else []
    return here + [s for k, x in v.items() if k not in ("data", "target") for s in _steps(x)]


def _actions(binding: str, seq: Any, world: World) -> list[dict[str, Any]]:
    """A tap's, hold's or verb's own actions: each service exists, its target exists and its required fields
    have a value; a templated service can't be checked."""
    out = []
    for step in _steps(seq):
        service = step.get("action") or step["service"]
        res = {"binding": binding, "type": RUN, "service": service}
        target = (step.get("target") or {}).get("entity_id")
        if _templated(service):
            out.append(res | {"status": OVERRIDE, "message": f"{binding}: a templated action is not checked"})
        elif (fields := world.fields(service)) is None:
            out.append(res | {"status": MISSING, "message": f"{binding}: there is no action {service}"})
        elif isinstance(target, str) and not _templated(target) and world.entity(target) is None:
            out.append(res | {"status": MISSING, "entity": target, "message": f"{binding}: {target} does not exist"})
        elif need := unfilled(fields, step.get("data") or {}):
            out.append(res | {"status": MISMATCH, "message": f"{binding}: {service} needs {', '.join(need)}"})
        else:
            out.append(res | {"status": OK})
    return out


def _lumilang(tile: dict[str, Any], world: World) -> list[dict[str, Any]]:
    """A raw LumiLang tile's bindings: it is an expert's by choice, so a template is an override; an entity, its
    attribute and a number's value are still checked."""
    out = []
    for key, spec in (tile.get("bindings") or {}).items():
        if isinstance(spec, str):
            head, _, attr = spec.partition(".")[2].partition(".")
            spec = {"template": spec} if _templated(spec) else {"entity_id": f"{spec.split('.')[0]}.{head}"}
            spec |= {"attribute": attr} if attr and "template" not in spec else {}
        res = {"binding": key, "type": VALUE}
        eid = next((spec[k] for k in ("entity_id", "camera", "forecast", "history", *SOURCES) if k in spec), None)
        if eid is None:
            out.append(res | {"status": OVERRIDE, "message": f"{key}: a template is not checked"})
            continue
        entity, attr = world.entity(eid), spec.get("attribute")
        value = None if entity is None else entity.attributes.get(attr) if attr else entity.state
        res["entity"] = eid
        if entity is None:
            out.append(res | {"status": MISSING, "message": f"{key}: {eid} does not exist"})
        elif attr and attr not in entity.attributes:
            out.append(res | {"status": MISSING, "attribute": attr, "message": f"{key}: {eid} has no attribute {attr}"})
        elif spec.get("as") == "number" and value is not None and not _number(value):
            out.append(res | {"status": MISMATCH, "message": f"{key}: {eid}'s {attr or 'state'} is not a number"})
        else:
            out.append(res | {"status": OK})
    actions = tile.get("actions") or {}
    try:
        expanded = as_sequences(actions)
    except vol.Invalid as err:
        return [*out, {"binding": "actions", "type": RUN, "status": MISMATCH, "message": str(err)}]
    for verb, seq in expanded.items():
        out += _actions(verb, seq, world)
    found = problems(actions, world.fields, tile.get("node"), services=False)  # _actions says what is missing
    return out + [{"binding": m.split(":", 1)[0], "type": RUN, "status": s, "message": m} for s, m in found]


def _page(binding: str, n: Any, world: World) -> dict[str, Any]:
    ok = isinstance(n, int) and 1 <= n <= world.pages
    return {"binding": binding, "type": PAGE, "status": OK if ok else MISSING} | (
        {} if ok else {"message": f"{binding}: page {n} does not exist"}
    )


def _still(inp: Input, entity: Entity) -> list[str]:
    """What an override is still checked for: a number's value is a number."""
    if inp.type == NUMBER and entity.state is not None and not _number(entity.state):
        return [f"{entity.entity_id} is {entity.state!r}, not a number"]
    return []


def check_tile(tile: Any, world: World) -> list[dict[str, Any]]:
    """Each binding of one tile: {binding, type, status, entity?, service?, message?, fix?}."""  # @req HA-5
    tile = {"entity": tile} if isinstance(tile, str) else tile
    kind = ALIASES.get(tile.get("tile"), tile.get("tile"))
    if kind == "lumilang":
        return _lumilang(tile, world)
    if kind == "clock":
        return [{"binding": "time", "type": TIME, "status": OK}, {"binding": "date", "type": DATE, "status": OK}]
    if kind == "page":
        return [_page("page", tile.get("page"), world)]
    if kind in ("energy", "energy_today"):
        return []
    eid = tile["entity"]
    entity = world.entity(eid)
    kind = kind or default_kind(eid.split(".", 1)[0])
    custom = isinstance(tile.get("tap"), list)  # its own actions are its run
    out: list[dict[str, Any]] = []
    if entity is None:
        first = KIND_INPUTS[kind][0]
        out.append({"binding": first.name, "type": first.type, "entity": eid, "status": MISSING, "gone": True})
    elif entity.state == UNAVAILABLE:  # what it offers is unknown until it is back: not checked till then
        first = KIND_INPUTS[kind][0]
        out.append({"binding": first.name, "type": first.type, "entity": eid, "status": UNAVAILABLE})
    else:
        size, features = tile.get("size") or default_size(kind, entity), tile.get("features")
        bad = dict((i.name, why) for i, why in unmet(kind, entity, size, features))
        for inp in KIND_INPUTS[kind]:
            if not drawn(inp, size, features) or (custom and inp.type == RUN):
                continue
            res = {"binding": inp.name, "type": inp.type, "entity": eid}
            if inp.name not in bad:
                script = world.script(eid) if inp.type == RUN else None
                found = script_problems(tile, script) if script else []
                out += [res | {"status": s, "message": m} for s, m in found] or [{"status": OK} | res]
            elif tile.get("override"):
                still = _still(inp, entity)
                why = "; ".join([f"overridden: {bad[inp.name]}", *still])
                out.append(res | {"status": OVERRIDE, "message": why})
            else:
                out.append(res | {"status": MISMATCH, "message": bad[inp.name], "fix": kind_for(entity)})
    if custom:
        out += _actions("tap", tile["tap"], world)
    hold = tile.get("hold")
    if isinstance(hold, list):
        out += _actions("hold", hold, world)
    elif isinstance(hold, dict):
        out.append(_page("hold", hold.get("page"), world))
    return out


def check(pages: list[dict[str, Any]], world: World) -> list[dict[str, Any]]:
    """Every binding of a design, by the tile's flat index and page: see check_tile. Never raises for a binding:
    these are warnings (display-fleet HA-13), and never stop a render, a save or a deploy."""
    out = []
    tiles = [(p, t) for p, page in enumerate(pages) for t in page.get("tiles") or []]
    for index, (page, tile) in enumerate(tiles):
        out += [{"index": index, "page": page, **r} for r in check_tile(tile, world)]
    return out


def findings(checked: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The editor's findings from check(): every binding not ok, as a warning. A tile's entity that is gone is
    left out: layout()'s missing_entity says so already."""
    return [
        {"severity": "warning", "code": f"binding_{r['status']}", **{k: v for k, v in r.items() if k != "status"}}
        | {"message": r.get("message") or f"{r['binding']}: {r['status']}"}
        for r in checked
        if r["status"] != OK and not r.get("gone")
    ]
