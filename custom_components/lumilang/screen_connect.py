"""A screen made anywhere, connected to this home's devices in Home Assistant (R77). @req HA-145

The screen file names only its needs (`_needs`, store_ports' ports format; a document without one falls back to the
state keys it reads and the verbs it emits). Which entity fills a need is kept here only, in the screen file's sidecar:
values as `bindings` (with a scale, step or unit, bindings.Shape), the buttons the person allowed under `connect`, each
with the device it was allowed with. Locks, alarms and the like are never picked by Home Assistant itself; a button
that names one still asks on the panel at every use (HA-103). A button the person did not allow runs nothing.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
import re
from typing import Any
import unicodedata

from homeassistant.components import websocket_api
from homeassistant.const import ATTR_DEVICE_CLASS
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import dump
import voluptuous as vol

from . import (
    asking,
    connect_hints,
    connect_match,
    connect_notes,
    controls,
    messages,
    picture_sources,
    screen_edit,
    screen_samples,
)
from .bindings import (
    ON_OFF,
    TWO_STATE,
    BindingSet,
    async_values,
    numeric_keys,
    parse_bindings,
    shape_of,
    unit_converted,
    unit_of,
)
from .const import DOMAIN
from .files import FILE_BROKEN, FILES, SIDECAR, SIDECAR_SCHEMA
from .lumilang import LumiLangError, emit_verbs, parse_document, state_keys
from .spec import SpecError
from .store_browse import panel_area
from .store_install import NAME, InstallError, async_allowed, slug
from .store_ports import (
    AWAY,
    MAX_CANDIDATES,
    Places,
    PortsError,
    candidates,
    is_safety_port,
    legacy_ports,
    parse_bindings_file,
)
from .websocket import _loaded, async_panels_changed
from .write_out import async_readable

_LOGGER = logging.getLogger(__name__)
NEEDS = "_needs"
MAX_TEXT = 256 * 1024  # a design, counted without its white space
MAX_PASTE = 2 * 1024 * 1024  # what is read at all: more could freeze the page and the server
VALUE_FIELDS = frozenset({"entity_id", "attribute", "scale", "step", "unit"})
CONTROL_FIELDS = frozenset({"control", "scale", "step", "unit"})


_REASON = {"no_panel": "panel", "name_taken": "name"}


class ConnectError(Exception):
    """Why nothing was saved: bad_document (with where), bad_needs, no_panel, name_taken, bad_mapping (with why)."""

    def __init__(self, code: str, detail: str = "", key: str | None = None, **numbers: Any) -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail
        # The words come from strings.json `exceptions.<key>` in the person's language: a key of its own for what a
        # person can hit (with its numbers), else the code's frame around the detail.
        self.key = key or f"connect_{code}"
        self.numbers = numbers or {_REASON.get(code, "reason"): detail}


def read(
    text: str, state: dict[str, Any] | None = None, connected: frozenset[str] = frozenset()
) -> tuple[dict[str, Any], list[dict[str, Any]], str]:
    """(the document, its needs, where they came from: `needs` or `document`); ConnectError for one that does not
    parse, naming why and where."""
    if len(text) > MAX_PASTE:
        raise ConnectError(
            "bad_document",
            f"{len(text) // 1024} KB pasted, the most read is {MAX_PASTE // 1024} KB",
            "connect_pasted_big",
            kb=len(text) // 1024,
            limit=MAX_PASTE // 1024,
        )
    raw: Any = None
    size = len(text.encode())
    if not text.lstrip().startswith("<"):
        try:
            raw = json.loads(text)
        except json.JSONDecodeError as err:
            raise ConnectError(
                "bad_document", f"not JSON: {err}", "connect_not_json", line=err.lineno, col=err.colno
            ) from err
        except ValueError as err:
            raise ConnectError("bad_document", f"not JSON: {err}", "connect_not_json", line=1, col=1) from err
        size = len(json.dumps(raw, separators=(",", ":"), ensure_ascii=False).encode())  # the design, not its indents
    if size > MAX_TEXT:
        raise ConnectError(
            "bad_document",
            f"{size // 1024} KB without white space, the limit is {MAX_TEXT // 1024} KB",
            "connect_too_big",
            kb=size // 1024,
            limit=MAX_TEXT // 1024,
        )
    try:
        document = parse_document(text)
    except LumiLangError as err:
        raise ConnectError("bad_document", str(err)) from err
    if isinstance(raw, dict) and NEEDS in raw:
        try:
            ports = parse_bindings_file(raw[NEEDS])
            return document, _told([*ports, *_named(document, ports)], text), "needs"
        except PortsError as err:
            raise ConnectError("bad_needs", f"/{NEEDS}{err.path}" if err.path else err.code) from err
    ports = legacy_ports(document, state or {})
    keys, verb_hints = connect_hints.read(document)
    cameras = connect_hints.pictures(document)
    # Why there is no picture is written by the feed itself (camera_feed.py): nothing to connect.
    ports = [p for p in ports if p["key"].removesuffix("_since") not in cameras or p["key"] in cameras]
    for port in ports:
        if port["key"] in cameras:
            port |= {"domain": "camera", "attribute": "entity_picture"}
        hint = keys.get(port["key"], {})
        port |= {k: hint[k] for k in ("unit", "range") if k in hint}
    taken = {p["key"] for p in ports}
    verbs = [v for v in emit_verbs(document) if v not in taken and not controls.is_name(v)]
    # `connected`: the buttons that have a control already; the limit leaves none of them out.
    verbs = sorted(sorted(verbs, key=lambda v: (v not in connected, v))[: max(MAX_BUTTONS, len(connected))])
    for v in verbs:
        span = verb_hints.get(v, {}).get("range")
        ports.append(
            {"key": v, "direction": "out", "domain": "*", "required": False, **({"range": span} if span else {})}
        )
    return document, _told([*ports, *_named(document, ports)], text), "document"


def _told(ports: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    """The ports with the names, descriptions and groups the design's file gives them."""
    said = connect_notes.parts(text)
    return [{**said.get(p["key"], {}), **p} for p in ports]


# What "take all suggestions" may fill in, and the words that keep a button out of it.
EVERYDAY = ("button", "climate", "fan", "humidifier", "input_boolean", "input_button", "input_number", "input_select",
            "light", "media_player", "number", "scene", "select", "switch")  # fmt: skip
HARM = re.compile(
    r"(?<!\w)(?:stopp?|abort|cancel|abbrechen|abbruch|beenden|halt|emergency|notaus|not aus|kill|delete|erase|remove"
    r"|clear|format|l(?:ö|oe)sch\w*|entfernen|reset|zur(?:ü|ue)cksetzen|factory|werkseinstellung\w*|reboot|restart"
    r"|neustart\w*|neu starten|nothalt|anhalten|shut[ -]?down|herunterfahren|power off|(?:aus|ab)schalten"
    r"|firmware|update|unlock|entsperren|aufschlie\w*"
    r"|open|opener|(?:ö|oe)ffnen|disarm|unscharf|gates?|locks?|valves?|\w*garagen?\w*|\w*ventile?|\w*alarm\w*"
    r"|\w*siren\w*|\w*schl(?:o|ö|oe)(?:ss|ß)\w*|(?:hof|einfahrts?|roll|schiebe|garten)?tor(?:e|(?:ö|oe)ffner)?"
    r"|\w*(?<!out)(?<!in)doors?|\w*t(?:ü|ue)r(?:en|(?:ö|oe)ffner|schloss)?)(?!\w)",
    re.IGNORECASE,
)


def _named(document: dict[str, Any], ports: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The buttons that name the control they are for (`button.printer_pause.press`): each waits for the person like any
    other; what it names is a suggestion (`_named_control`)."""  # @req HA-144
    taken = {p["key"] for p in ports}
    verbs = sorted(v for v in emit_verbs(document) if controls.is_name(v) and v not in taken)
    return [{"key": v, "direction": "out", "domain": "*", "required": False} for v in verbs]


def _outs(ports: list[dict[str, Any]]) -> set[str]:
    return {p["key"] for p in ports if p["direction"] == "out"}


def _named_control(hass: HomeAssistant, verb: str) -> str | None:
    """The control a button's own name is, by the device's id; None where this home has no such device or control."""
    if not controls.is_name(verb):
        return None
    try:
        found = controls.find(hass, verb)
    except controls.NoControl:
        return None
    return f"{found.state.entity_id}.{verb.split('.', 2)[2]}"


def _careful(hass: HomeAssistant, control: str, *said: str) -> bool:
    """Whether a suggestion is taken only one by one: anything but a device used every day, what reaches a lock, an
    alarm or an opener, and a button whose words say that it ends or resets something."""  # @req HA-144
    entity_id = _entity_of(control) or ""
    state = hass.states.get(entity_id)
    names = " ".join((control, state.name if state else ""))  # the device's own say, whatever the design calls it
    words = unicodedata.normalize("NFC", " ".join((names, *said))).replace("_", " ").replace(".", " ")
    return (
        entity_id.partition(".")[0] not in EVERYDAY
        or (state is not None and state.attributes.get(ATTR_DEVICE_CLASS) in ("restart", "update"))
        or bool(asking.touched(hass, entity_id))
        or HARM.search(words) is not None
        or connect_hints.risky(unicodedata.normalize("NFC", names), {})
    )


def _button_candidates(
    offers: list[tuple[State, Any]], port: dict[str, Any], picked: set[str], hint: dict[str, Any], sends: set[bool]
) -> tuple[list[dict], str | None]:
    """The controls a button could run, `<entity>.<control>`: every entity that offers the wanted control now (any of
    its controls when the need names none), best fit first and none left out, for the person searches the whole list.
    `offers`: every entity with the controls it has now. A button that sends no value (`sends` {False}) is offered no
    control that needs one. Offered as the one meant, and never filled in: a single non-safety entity, or the one a
    value of the screen already reads; none that locks, opens or ends something, nor one of an entity's words (a mode,
    a source, an option)."""
    domain, wanted = port["domain"], port.get("control")
    out = []
    for st, has in offers:
        if domain not in ("*", st.domain) or (wanted and wanted not in has):
            continue
        safety = controls.safety_of(st.entity_id, st.attributes.get("device_class")) is not None
        names = _runnable(st, [wanted] if wanted else has, sends)
        if not names:
            continue
        run = [f"{st.entity_id}.{c}" for c in names]
        out.append(
            {
                "entity_id": st.entity_id,
                "name": st.name,
                "state": st.state[:64],
                "safety": safety,
                "controls": run,
                "score": connect_hints.button_score(port["key"], hint, st.entity_id, st.name, run),
            }
        )
    # What the screen already reads comes first, unless another is called what the button says.
    out.sort(key=lambda c: (-c["score"] - 4 * (c["entity_id"] in picked), c["name"].lower(), c["entity_id"]))
    safe = [c for c in out if not c["safety"]]
    near = [c for c in safe if c["entity_id"] in picked]
    one = near if len(near) == 1 else safe if len(safe) == 1 and domain != "*" else []
    # "Stop", "Gate": what ends or opens something is the person's own find.
    if connect_hints.risky(port["key"], {**hint, "name_hint": port.get("name_hint")}) or any(
        connect_hints.guarded(c["entity_id"], c["name"]) for c in one
    ):
        one = []
    chooses = bool(one) and wanted in controls._choices(one[0]["entity_id"].partition(".")[0])
    auto = one[0]["controls"][0] if one and wanted and not chooses else None
    return out, auto


def _runnable(st: State, names: list[str], sends: set[bool]) -> list[str]:
    """`names` as a button can run them: a choice with each of its words, and no ranged control for a button that only
    presses; a slider's ranged ones first."""
    ranged, choices = controls._ranges(st.domain), controls._choices(st.domain)
    out: list[str] = []
    for name in names:
        if (row := choices.get(name)) is not None:
            out += [f"{name}.{word}" for word in list(controls._words(st, row))[::-1][: controls.WORDS]]
        elif name not in ranged or sends != {False}:
            out.append(name)
    return sorted(out, key=lambda n: n not in ranged) if sends == {True} else out


def _temperatures(
    hass: HomeAssistant, port: dict[str, Any], found: list[dict], area: str | None, places: Places
) -> list:
    """Suggestions for a value the screen shows in degrees: only what reports a temperature. A need for some other
    domain with none keeps what it had."""
    keep = []
    for c in found:
        st = hass.states.get(c["entity_id"])
        states = st and st.domain in ("climate", "water_heater", "weather")  # their unit is Home Assistant's
        if st and (states or st.attributes.get("unit_of_measurement") in connect_hints.TEMPERATURE):
            keep.append(c)
    if keep or port["domain"] not in ("*", "sensor"):
        return keep or found
    sensors = {**port, "domain": "sensor", "device_class": "temperature"}
    return candidates(hass, sensors, area, places)[0]


def _span(hass: HomeAssistant, entity_id: str, attribute: str | None) -> list[float] | None:
    """The range an entity's value has, where a control states it: a light's brightness 0..255."""
    st = hass.states.get(entity_id)
    if st is None:
        return None
    for name in controls.offered(st):
        r = controls._ranges(st.domain).get(name)
        if r is not None and r.key == attribute:
            return controls._span(st, name)
    return None


def proposed(hass: HomeAssistant, port: dict[str, Any], entity_id: str) -> dict[str, Any] | str:
    """How a value need reads the entity: the plain id, or a spec with the unit or the scale that makes the entity's
    number the screen's (R77). A unit HA converts wins over a scale."""
    attribute = port.get("attribute")
    spec: dict[str, Any] = {"entity_id": entity_id, **({"attribute": attribute} if attribute else {})}
    st = hass.states.get(entity_id)
    have = unit_of(hass, st, attribute) if st else None
    want = port.get("unit")
    if want and have and have != want and unit_converted(1.0, have, want) is not None:
        return spec | {"unit": want}
    if have == "%" and want in connect_hints.AMOUNTS and (full := port.get("range")):  # a share of the full amount
        return spec | {"scale": [0.0, 100.0, *full], "step": 1}
    span = _span(hass, entity_id, attribute)
    if port.get("range") and span and span[:2] != port["range"]:
        lo, hi = port["range"]
        return spec | {"scale": [span[0], span[1], lo, hi], **({"step": 1} if abs(hi - lo) >= 10 else {})}
    return entity_id if not attribute else f"{entity_id}.{attribute}"


def _control_shape(hass: HomeAssistant, port: dict[str, Any], name: str) -> dict[str, Any] | str:
    """A button's control, with the scale that runs the screen's range onto the control's."""
    try:
        found = controls.find(hass, name)
    except controls.NoControl:
        return name
    span = controls._span(found.state, found.control) if found.wants_value else None
    if port.get("range") and span and span[:2] != port["range"]:
        return {"control": name, "scale": [span[0], span[1], *port["range"]]}
    return name


def _unshaped(spec: Any) -> bool:
    """A pick the sheet sent that has no unit or scale yet: an entity id, or one with the attribute the person chose.
    `{"entity_id"}` alone is the person's choice of the state itself."""
    if isinstance(spec, str):
        return spec.count(".") in (1, 2)
    return (
        isinstance(spec, dict)
        and set(spec) == {"entity_id", "attribute"}
        and all(isinstance(v, str) for v in spec.values())
    )


def _fitted(hass: HomeAssistant, port: dict[str, Any], spec: Any, numeric: bool) -> dict[str, Any] | str:
    """A pick as the screen reads it: the attribute meant (a light's brightness for a level), its unit and scale."""
    if isinstance(spec, dict):
        entity_id, attribute = spec["entity_id"], spec["attribute"]
    else:
        domain, _, rest = spec.partition(".")
        entity, _, attribute = rest.partition(".")
        entity_id = f"{domain}.{entity}"
    if not attribute and (st := hass.states.get(entity_id)) is not None:
        attribute = connect_hints.attribute_for(port, st, numeric) or ""
    return proposed(hass, {**port, "attribute": attribute} if attribute else port, entity_id)


def _shape_picks(
    hass: HomeAssistant,
    document: dict[str, Any],
    ports: list[dict[str, Any]],
    values: dict[str, Any],
    buttons: dict[str, Any],
) -> None:
    """Give each pick that has none yet the attribute, unit or scale the screen asks for. The sheet's answer and the
    save both do: a press may come before the sheet has had its answer."""
    numeric = numeric_keys(document)
    for port in ports:
        key = port["key"]
        if port["direction"] == "in":
            if _unshaped(values.get(key)):
                values[key] = _fitted(hass, port, values[key], key in numeric)
        elif isinstance(buttons.get(key), str):
            buttons[key] = _control_shape(hass, port, buttons[key])


def _entity_of(spec: Any) -> str | None:
    if isinstance(spec, dict):
        spec = spec.get("entity_id") or spec.get("control")
    return ".".join(spec.split(".")[:2]) if isinstance(spec, str) else None


MAX_DEVICES = 6  # offered for "which one?"
MAX_BUTTONS = 100  # listed for one design; the sheet says how many more there are
# Where a home mostly has one, and nothing opens or locks: the only one fills a value whose design asks for the kind.
ONLY_ONE = ("light", "climate", "weather", "media_player")


def _first(hass: HomeAssistant, rated: list[str], found: list[dict[str, Any]], places: Places) -> list[dict[str, Any]]:
    """What the words and the unit say fits, before what only shares the unit."""
    had = {c["entity_id"]: c for c in found}
    out = []
    for entity_id in rated[:MAX_CANDIDATES]:
        if (st := hass.states.get(entity_id)) is None:
            continue
        unit = st.attributes.get("unit_of_measurement")
        row = {"entity_id": entity_id, "name": st.name, "area": places.name(places.area_of(entity_id))}
        row |= {"state": st.state[:64], "unit": unit if isinstance(unit, str) else None, "score": 0}
        out.append(had.pop(entity_id, None) or {**row, "why": ["name"]})
    return [*out, *had.values()][:MAX_CANDIDATES]


def check(
    hass: HomeAssistant,
    document: dict[str, Any],
    ports: list[dict[str, Any]],
    mapping: dict[str, Any],
    panel_id: str | None,
    propose_buttons: bool = True,
    propose: bool = True,
    device: str | None = None,
    asked: bool = False,
    start: dict[str, Any] | None = None,
    leave: frozenset[str] = frozenset(),
    earlier: dict[str, Any] | None = None,
    sources: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The sheet: each need with what could fill it and what is filled now, each button with its controls, what the
    screen shows with the mapping as it is (live values, shaped), and what is wrong. A button is only ever offered one,
    and in a screen connected before only what its own words name (`propose_buttons`); no value is filled once the
    person has changed the sheet (`propose` false), so a need they left out stays out. A device the person picked
    gets the unit or scale the screen asks for. `device`: the one the person says most values come from;
    `asked`: the needs are the author's own list; `start`: what the design itself starts with, shown before
    anything made up; `leave`: the values the person disconnected, which are not filled again; `earlier`:
    the mapping it was last connected with; `sources`: the bindings of its own that no device stands for: kept until
    the person picks a device, never filled."""
    sources = sources or {}
    area, places = panel_area(hass, panel_id), Places(hass)
    key_hints, verb_hints = connect_hints.read(document)
    numeric = numeric_keys(document)
    sends: dict[str, set[bool]] = {}
    for e in controls.emits(document):
        sends.setdefault(e.verb, set()).add(e.valued)
    values, buttons = dict(mapping.get("values") or {}), dict(mapping.get("controls") or {})
    _shape_picks(hass, document, ports, values, buttons)
    needs, found_buttons = [], []
    # What the design keeps itself (its own taps write it) is nothing a device fills; an author's `_needs`
    # may ask anyway.
    own = {} if asked else connect_hints.own_state(document)
    reads = [p for p in ports if p["direction"] == "in" and p["key"] not in own]
    begins = start or {}
    known = connect_match.entities(hass)  # once for the whole sheet
    guessed: list[str] = []
    fit = connect_match.suggest(
        hass,
        [
            {**p, "near": key_hints.get(p["key"], {}).get("near"), "numeric": p["key"] in numeric}
            | ({"sample": begins[p["key"]]} if p["key"] in begins else {})
            for p in reads
        ],
        device,
        str(document.get("title") or document.get("id") or ""),
        known,
    )
    used = {*fit.values.values(), *(e for e in map(_entity_of, values.values()) if e)}
    for port in reads:
        found, auto = candidates(hass, port, area, places)
        if port.get("unit") in connect_hints.TEMPERATURE:
            found = _temperatures(hass, port, found, area, places)
        key = port["key"]
        found = _first(hass, fit.rated.get(key, []), found, places)
        only = (
            port["domain"] in ONLY_ONE
            and fit.open.get(key) == "no_match"
            and auto
            and auto not in used
            and not fit.by_hand(key, auto)
            and not fit.unlike(key, auto)
        )
        auto = fit.values.get(key) or (auto if only else None)
        for c in found:
            if fit.unlike(key, c["entity_id"]):
                c["unlike"] = True  # to be picked by hand, never offered
            if fit.by_hand(key, c["entity_id"]):
                c["by_hand"] = True  # offered by itself, never filled in with others
        if key not in values and key not in leave and key not in sources and auto and (propose or device):
            values[key] = _fitted(hass, port, auto, key in numeric)
            guessed.append(key)
            used.add(auto)
        hint = key_hints.get(key, {})
        words = {k: hint[k] for k in ("control", "degrees") if hint.get(k)}
        needs.append(
            {
                **port,
                **words,
                "safety": is_safety_port(port),
                "candidates": found,
                "picked": key in values,
                **({"own_source": True} if key in sources and key not in values else {}),
                "near": hint.get("near", ""),
                **({"open": fit.open[key]} if key in fit.open and key not in values else {}),
                **fit.lacks(key, [c for c in found if c["state"] not in AWAY and not c.get("unlike")]),
            }
        )
    picked = {e for e in map(_entity_of, values.values()) if e}
    ents = er.async_get(hass)
    near = {ent.device_id for e in picked if (ent := ents.async_get(e)) and ent.device_id}  # what fills the screen
    offers = [(st, has) for st in hass.states.async_all() if (has := controls.offered(st))]
    named = {e.state.entity_id: e for e in known}
    for port in (p for p in ports if p["direction"] == "out"):
        hint = verb_hints.get(port["key"], {})
        found, auto = _button_candidates(offers, port, picked, hint, sends.get(port["key"], set()))
        if len(near) == 1:  # one device fills it: its own controls come first
            found.sort(key=lambda c: (e := ents.async_get(c["entity_id"])) is None or e.device_id not in near)
        words = {k: hint[k] for k in ("type", "text", "near") if hint.get(k)}
        if port["key"] not in buttons:
            text = str(port.get("name_hint") or hint.get("text") or "")
            # Offered, never filled in: "Allow and show" allows what the person has put there.
            offer = _named_control(hass, port["key"]) or connect_match.suggest_press(named, text, found, near)
            if offer := offer or (auto if propose_buttons else None):
                risky = connect_hints.risky(port["key"], {**hint, "name_hint": port.get("name_hint")})
                words |= {"suggested": offer, "careful": risky or _careful(hass, offer, port["key"], text)}
        found_buttons.append({**port, "candidates": found, **words})
    before = earlier or {}
    was = before.get("values") or {}
    for key, verb in own.items():  # a lamp's switch follows the lamp its button was given
        name = _entity_of(buttons.get(verb)) if verb else None
        if name and name.partition(".")[0] in TWO_STATE:
            values[key] = name
        elif verb:
            values.pop(key, None)
            if key in was and verb not in (before.get("controls") or {}):
                values[key] = was[key]  # linked without its button: that link is not the button's to end
        if (gone := _entity_of(values.get(key))) and hass.states.get(gone) is None:
            values.pop(key)  # no row shows it, so the person could not take it out: said below as ended
    listed = {p["key"] for p in ports if p["direction"] == "out"}
    more = 0 if asked else sum(1 for v in emit_verbs(document) if v not in listed and not controls.is_name(v))
    findings = [
        {"code": "not_a_button", "level": "warning", "detail": f"{verb}: not a button of this screen, left out"}
        for verb in sorted(set(buttons) - listed)
    ]
    out_mapping = {"values": values, "controls": {k: v for k, v in buttons.items() if k in listed}}
    findings += _findings(hass, document, ports, out_mapping, frozenset(sources))
    for key in own:  # no row of the sheet shows it, so a link that ends or goes elsewhere is said
        old, now = _entity_of(was.get(key)), _entity_of(values.get(key))
        if old and old != now:
            names = {"was": _called(hass, old), "now": _called(hass, now) if now else ""}
            findings.append(
                {"code": "link_changed" if now else "link_ended", "level": "warning", "detail": key, **names}
            )
    shown = live_values(hass, document, ports, values, sources)
    made_up = screen_samples.samples(document, "–") | (start or {})
    wanted = {p["key"] for p in ports if p["direction"] == "in"} - set(values) - set(sources)  # its own state too
    return {
        "needs": needs,
        "devices": fit.devices[:MAX_DEVICES],
        "ask_device": fit.ask,
        "guessed": guessed,
        "more_buttons": more if len(listed) >= MAX_BUTTONS else 0,
        "buttons": found_buttons,
        "mapping": out_mapping,
        "values": shown,
        "samples": {k: v for k, v in made_up.items() if k in wanted},
        "findings": findings,
    }


def _called(hass: HomeAssistant, entity_id: str) -> str:
    st = hass.states.get(entity_id)
    return st.name if st else entity_id


def live_values(
    hass: HomeAssistant,
    document: dict[str, Any],
    ports: list[dict[str, Any]],
    values: dict[str, Any],
    sources: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """What the screen shows for the values as they are connected now; nothing is matched for it."""
    read = {p["key"] for p in ports if p["direction"] == "in"}
    own = {k: b for k, b in (sources or {}).items() if k in read and k not in values}
    try:
        return async_values(hass, parse_bindings(hass, own | _bindings(hass, document, ports, values)))
    except (vol.Invalid, ConnectError):
        return {}


def _findings(
    hass: HomeAssistant,
    document: dict[str, Any],
    ports: list[dict[str, Any]],
    mapping: dict[str, Any],
    sourced: frozenset[str] = frozenset(),
) -> list[dict[str, str]]:
    out = []
    try:
        _bindings(hass, document, ports, mapping["values"])
    except ConnectError as err:
        out.append({"code": err.code, "level": "error", "detail": err.detail})
    for verb, spec in mapping["controls"].items():
        try:
            _control(hass, document, verb, spec)
        except ConnectError as err:
            out.append({"code": err.code, "level": "error", "detail": err.detail})
    for port in ports:
        if port["direction"] == "in" and port["required"] and port["key"] not in {*mapping["values"], *sourced}:
            out.append({"code": "missing_required", "level": "error", "detail": port["key"]})
    return out


def _bindings(
    hass: HomeAssistant, document: dict[str, Any], ports: list[dict[str, Any]], values: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    """The values as a sidecar's bindings; ConnectError(bad_mapping) for a key no need names or an entity not here."""
    keys = {p["key"] for p in ports if p["direction"] == "in"} | state_keys(document)
    numeric = numeric_keys(document)
    pictured = {p["key"] for p in ports if p.get("attribute") == "entity_picture"}
    out = {}
    for key, spec in values.items():
        if key not in keys:
            raise ConnectError("bad_mapping", f"{key}: the screen has no such need")
        if isinstance(spec, str):
            entity, _, attribute = spec.partition(".")[2].partition(".")
            spec = {
                "entity_id": f"{spec.partition('.')[0]}.{entity}",
                **({"attribute": attribute} if attribute else {}),
            }
        if not isinstance(spec, dict) or set(spec) - VALUE_FIELDS or not isinstance(spec.get("entity_id"), str):
            raise ConnectError("bad_mapping", f"{key}: an entity id, entity.attribute, or one with scale, step, unit")
        st = hass.states.get(spec["entity_id"])
        if st is None:
            raise ConnectError("bad_mapping", f"{key}: {spec['entity_id']} is not in this home")
        if key in pictured:  # whatever was picked is shown as a picture, never as its state
            out[key] = {"entity_id": spec["entity_id"], "attribute": "entity_picture"}
            continue
        # a light that is off may report no brightness at all: what a control of its kind shows is its own all the same
        shows = {r.key for r in controls._ranges(st.domain).values()}
        if spec.get("attribute") and spec["attribute"] not in st.attributes and spec["attribute"] not in shows:
            raise ConnectError("bad_mapping", f"{key}: {spec['entity_id']} has no {spec['attribute']}")
        plain = not spec.get("attribute") and len(spec) == 1
        if plain and st.domain in TWO_STATE and key in numeric:  # 1 or 0 where the screen reads it as a number
            spec = {**spec, "map": dict(ON_OFF)}
        out[key] = spec
    return out


def _control(hass: HomeAssistant, document: dict[str, Any], verb: str, spec: Any) -> dict[str, Any]:
    """One allowed button as the sidecar keeps it, with its device now; ConnectError(bad_mapping) otherwise."""
    if verb not in emit_verbs(document):
        raise ConnectError("bad_mapping", f"{verb}: the screen has no such button")
    spec = {"control": spec} if isinstance(spec, str) else spec
    if not isinstance(spec, dict) or set(spec) - CONTROL_FIELDS or not isinstance(spec.get("control"), str):
        raise ConnectError("bad_mapping", f"{verb}: a control name, or one with scale, step, unit")
    try:
        found = controls.find(hass, spec["control"])
        shape_of(spec)
    except controls.NoControl as err:
        raise ConnectError("bad_mapping", f"{verb}: {err}") from err
    except vol.Invalid as err:
        raise ConnectError("bad_mapping", f"{verb}: {err}") from err
    return {**spec, "device": controls.identity(hass, found.state.entity_id)}


THERMOSTATS = ("climate", "water_heater")


def _setpoint_attribute(hass: HomeAssistant, entity_id: str) -> str | None:
    """What a thermostat's number is: the temperature it is set to (a heat-and-cool one has a low and a high; the low is
    the heat's), else the one it measures; never its state, which is its mode."""
    st = hass.states.get(entity_id)
    return next(
        (
            a
            for a in ("temperature", "target_temp_low", "current_temperature")
            if st and st.attributes.get(a) is not None
        ),
        None,
    )


def thermostat_choice(
    hass: HomeAssistant, text: str, sample: dict[str, Any], mapping: dict[str, str]
) -> tuple[dict[str, Any], dict[str, Any] | None] | None:
    """A design that names no ports, put on a thermostat (HA-240): its dial reads the entity's state,
    "heat_cool", and its buttons call nothing. The reading becomes the entity's temperature attribute and each button
    that sends a number sets it, as the Connect sheet would propose; (bindings, the sidecar's `connect` or None),
    None where nothing applies."""
    try:
        document, ports, _ = read(text, sample)
    except ConnectError:
        return None
    numeric = numeric_keys(document)
    values = {}
    for key, entity_id in mapping.items():
        if (
            key in numeric
            and entity_id.partition(".")[0] in THERMOSTATS
            and (a := _setpoint_attribute(hass, entity_id))
        ):
            values[key] = f"{entity_id}.{a}"
    if not values:
        return None
    picked = next(iter(values.values())).rsplit(".", 1)[0]
    sends = {e.verb for e in controls.emits(document) if e.valued}
    wanted = {p["key"]: f"{picked}.temperature" for p in ports if p["direction"] == "out" and p["key"] in sends}
    try:
        bindings = _bindings(hass, document, ports, values)
    except ConnectError:
        return None
    allowed = {}
    for verb, spec in wanted.items():
        try:  # a thermostat that holds a range (heat and cool) has no one setpoint to set: the reading stays, no button
            allowed[verb] = _control(hass, document, verb, spec)
        except ConnectError:
            continue
    inputs = sorted(p["key"] for p in ports if p["direction"] == "in")
    return bindings, ({"at": dt_util.utcnow().isoformat(), "inputs": inputs, "controls": allowed} if allowed else None)


def _folder(hass: HomeAssistant) -> Path:
    return hass.data[FILES].folder


def _write(folder: Path, stem: str, suffix: str, text: str | None, sidecar: str, own: bool) -> str:
    """The screen file pair, the sidecar first; `text` None keeps the document. A stem another screen holds is
    refused unless `own`, the file being connected again."""
    folder.mkdir(parents=True, exist_ok=True)
    doc = folder / f"{stem}{suffix}"
    if not own and any((folder / f"{stem}{s}").exists() for s in (".lumi.json", ".lumi.xml", SIDECAR, ".yaml")):
        raise ConnectError("name_taken", stem)
    screen_edit.keep(folder, doc.name)  # connecting again can be put back from the screen's editor
    parts = [(folder / f"{stem}{SIDECAR}", sidecar)] + ([(doc, text)] if text is not None else [])
    try:
        for final, data in parts:
            final.with_name(f".{final.name}.tmp").write_text(data, encoding="utf-8")
        for final, _ in parts:
            final.with_name(f".{final.name}.tmp").replace(final)
    finally:
        for final, _ in parts:
            final.with_name(f".{final.name}.tmp").unlink(missing_ok=True)
    return doc.name


def _agreed(hass: HomeAssistant, side: dict[str, Any], document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The buttons that run since the screen was kept (HA-82), as the sheet shows an allowed one."""
    agreed = (side.get("claim") or {}).get("controls")
    if not isinstance(agreed, dict):
        return {}
    out = {}
    for verb, name in controls.names_in(document, side.get("state")).items():
        control = _named_control(hass, name) if name in agreed else None
        if control and controls.identity(hass, _entity_of(control) or "") == agreed[name]:  # still the same device
            out[verb] = {"control": control}
    return out


async def async_source(
    hass: HomeAssistant, document: str | None, file: str | None, panel_id: str | None
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """(the screen's text, the sidecar it has, the mapping it was shown with) from pasted text, a screen file, or
    what a panel shows now (a studio screen, with the devices the studio bound it to)."""
    if document is not None:
        return document, {}, {}
    if file is not None:
        if not NAME.match(file.removesuffix(".lumi.json").removesuffix(".lumi.xml")) or "/" in file:
            raise ConnectError("bad_document", file)
        screen = hass.data[FILES].screens.get(file)
        if screen is None or screen.document is None:
            raise ConnectError("bad_document", f"{file}: no valid screen file")
        text = await hass.async_add_executor_job((_folder(hass) / file).read_text, "utf-8")
        side = screen.sidecar or {}
        values = {k: _value_of(b) for k, b in (side.get("bindings") or {}).items() if _value_of(b) is not None}
        allowed = _agreed(hass, side, screen.document) | ((side.get("connect") or {}).get("controls") or {})
        buttons = {v: {k: c[k] for k in CONTROL_FIELDS if k in c} for v, c in allowed.items()}
        return (
            text,
            side,
            {"values": values, "controls": {v: b if len(b) > 1 else b["control"] for v, b in buttons.items()}},
        )
    panel = _panel(hass, panel_id)
    screen = panel.screen or {}
    if screen.get("file"):
        return await async_source(hass, None, screen["file"], None)
    doc = screen.get("source") or screen.get("document")
    if not isinstance(doc, dict):
        raise ConnectError("bad_document", "the panel shows no design that can be connected", "connect_no_design")
    studio = screen.get("studio_mapping") or {}
    text = json.dumps({**doc, **({NEEDS: studio["needs"]} if studio.get("needs") else {})})
    return text, {"state": screen.get("state") or {}}, {k: studio.get(k) or {} for k in ("values", "controls")}


def _connected(side: dict[str, Any], chosen: dict[str, Any]) -> frozenset[str]:
    """The buttons that have a control: as the design was connected last, and as many as the sheet can have chosen."""
    return frozenset((side.get("connect") or {}).get("controls") or {}) | frozenset(sorted(chosen)[:MAX_BUTTONS])


def _value_of(binding: Any) -> Any:
    """A kept binding as the sheet's value: an entity, its attribute, its shape; None for a template or a source."""
    if isinstance(binding, str):
        return None if "{" in binding else binding
    if not isinstance(binding, dict) or not isinstance(binding.get("entity_id"), str):
        return None
    return {k: binding[k] for k in VALUE_FIELDS if k in binding}


def _own_sources(side: dict[str, Any], values: dict[str, Any]) -> dict[str, Any]:
    """The bindings no device of the sheet stands for (a template, a forecast), but for those the person has now given
    a device."""
    held = side.get("bindings") or {}
    return {k: b for k, b in held.items() if k not in values and _value_of(b) is None}


def _panel(hass: HomeAssistant, panel_id: str | None) -> Any:
    panel = next((p for p in _loaded(hass) if p.panel_id == panel_id), None) if panel_id else None
    if panel is None:
        raise ConnectError("no_panel", panel_id or "")
    return panel


async def async_connect(
    hass: HomeAssistant,
    text: str,
    side: dict[str, Any],
    file: str | None,
    name: str,
    panel_id: str,
    mapping: dict[str, Any],
    allow: list[str],
    state: dict[str, Any] | None,
    pictures: bool | None = None,
) -> dict[str, Any]:
    """Write the screen file pair with the person's mapping and the buttons they allowed, then show it."""
    panel = _panel(hass, panel_id)
    if "store" in side:  # a store design is mapped again on its own sheet, against its pinned version
        raise ConnectError("bad_document", "a store design: use its Re-map devices", "connect_store_design")
    controls_asked = dict(mapping.get("controls") or {})
    document, ports, _ = read(text, state or side.get("state"), _connected(side, controls_asked))
    if set(allow) != set(controls_asked):  # the person is shown each button, and allows exactly those
        raise ConnectError("bad_mapping", "allow lists exactly the buttons of the mapping")
    if unlisted := sorted(set(controls_asked) - {p["key"] for p in ports if p["direction"] == "out"}):
        raise ConnectError("bad_mapping", f"{', '.join(unlisted)}: not a button the sheet lists")
    values = dict(mapping.get("values") or {})
    _shape_picks(hass, document, ports, values, controls_asked)
    held = side.get("bindings") or {}
    own = _own_sources(side, values)
    # A value left as it was keeps what the sheet does not know of its binding (a default, a map).
    more = {
        k: {f: v for f, v in b.items() if f not in VALUE_FIELDS}
        for k, b in held.items()
        if k in values and isinstance(b, dict) and _value_of(b) == values[k]
    }
    bindings = own | {k: b | more.get(k, {}) for k, b in _bindings(hass, document, ports, values).items()}
    allowed = {verb: _control(hass, document, verb, spec) for verb, spec in controls_asked.items()}
    missing = [p["key"] for p in ports if p["direction"] == "in" and p["required"] and p["key"] not in bindings]
    if missing:
        raise ConnectError("bad_mapping", f"{', '.join(missing)}: needed")
    sidecar = {k: v for k, v in side.items() if k not in ("bindings", "connect", "store")}
    sidecar["state"] = _own_start(document, connect_notes.start(text)) | (
        state if state is not None else side.get("state") or {}
    )
    ported = {p["key"] for p in ports}  # a binding the sheet does not show stays
    bindings = {**{k: b for k, b in held.items() if k not in ported}, **bindings}
    if bindings:
        sidecar["bindings"] = bindings
    inputs = sorted(p["key"] for p in ports if p["direction"] == "in")
    if isinstance((claim := side.get("claim") or {}).get("controls"), dict):
        # The sheet lists what was agreed to when the screen was kept: a button left out there runs no longer.
        shown = {n for v, n in controls.names_in(document, side.get("state")).items() if v in _outs(ports)}
        sidecar["claim"] = {**claim, "controls": {n: d for n, d in claim["controls"].items() if n not in shown}}
    sidecar["connect"] = {"at": dt_util.utcnow().isoformat(), "inputs": inputs, "controls": allowed}
    readable = await async_readable(hass, document)
    try:
        approved = await async_allowed(hass, readable, sidecar, side.get("pictures") or [], pictures)
    except InstallError as err:
        raise ConnectError(picture_sources.ASK, "\n".join(f["address"] for f in err.findings)) from err
    sidecar.pop("pictures", None)
    if approved:
        sidecar["pictures"] = approved
    try:
        SIDECAR_SCHEMA(sidecar)
        parse_bindings(hass, bindings)
    except vol.Invalid as err:
        raise ConnectError("bad_mapping", str(err)) from err
    if file is not None:
        stem, suffix = file.rsplit(".", 2)[0], "." + ".".join(file.rsplit(".", 2)[1:])
    else:
        stem, suffix = slug(name, "screen"), ".lumi.xml" if text.lstrip().startswith("<") else ".lumi.json"
    written = await hass.async_add_executor_job(
        _write, _folder(hass), stem, suffix, None if file else text, dump(sidecar), file is not None
    )
    files = hass.data[FILES]
    await files.async_poll()
    problem = None
    try:
        await panel.async_show_file(written)
    except (SpecError, LumiLangError, vol.Invalid, HomeAssistantError) as err:
        issue = ir.async_get(hass).async_get_issue(DOMAIN, f"{FILE_BROKEN}.{written}")
        problem = str((issue and (issue.translation_placeholders or {}).get("error")) or err)
    async_panels_changed(hass)
    return {
        "file": written,
        "shown": problem is None,
        "online": panel.data.online is True,
        "problem": problem,
        "buttons": sorted(allowed),
        "unmapped": sorted(p["key"] for p in ports if p["direction"] == "in" and p["key"] not in bindings),
    }


_MAPPING = vol.Schema({vol.Optional("values", default={}): dict, vol.Optional("controls", default={}): dict})
_SOURCE = {
    vol.Exclusive("document", "source"): str,  # `read` refuses a long one in words; a schema message would echo it
    vol.Exclusive("file", "source"): vol.All(str, vol.Length(max=80)),
    vol.Optional("panel_id"): str,
    vol.Optional("state"): dict,
}


def _send(connection: websocket_api.ActiveConnection, msg_id: int, err: ConnectError) -> None:
    if err.code == picture_sources.ASK:  # not a fault: the addresses, for the person to say yes or no to
        connection.send_error(msg_id, err.code, err.detail)
        return
    messages.send_error(connection, msg_id, err.code, err.key, **err.numbers)


def _own_start(document: dict[str, Any], noted: dict[str, Any]) -> dict[str, Any]:
    """What the design keeps itself (its page, an open question) as its file starts it, else at 0; never a value of the
    home, which a panel gets only from the person's devices."""
    own = connect_hints.own_state(document)
    return connect_hints.own_start(document) | {k: v for k, v in noted.items() if k in own}


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/screens/connect_check",
        **_SOURCE,
        vol.Optional("mapping"): _MAPPING,
        vol.Optional("propose", default=True): bool,
        vol.Optional("device"): vol.All(str, vol.Length(max=64)),  # "Which printer?"
        vol.Optional("leave", default=list): vol.All([str], vol.Length(max=1000)),  # disconnected by hand
        vol.Optional("live", default=False): bool,  # only what the connected devices say now
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_connect_check(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The Connect sheet's rows for a screen: pasted, a file, or what a panel shows."""
    try:
        text, side, kept = await async_source(hass, msg.get("document"), msg.get("file"), msg.get("panel_id"))
        mapping = msg.get("mapping") or kept
        connected = _connected(side, mapping.get("controls") or {})
        document, ports, source = read(text, msg.get("state", side.get("state")), connected)
        if msg["live"]:
            values = mapping.get("values") or {}
            values = live_values(hass, document, ports, values, _own_sources(side, values))
            connection.send_result(msg["id"], {"values": values})
            return
        fresh, device = "connect" not in side, msg.get("device")
        # What was left empty when it was connected stays so, until the person says which device it is all about.
        left = [] if device else (side.get("connect") or {}).get("inputs") or []
        empty = {k for k in left if k not in (side.get("bindings") or {})}
        noted = connect_notes.start(text)
        answer = check(
            hass,
            document,
            ports,
            mapping,
            msg.get("panel_id"),
            fresh,
            msg["propose"],
            device,
            source == "needs",
            noted,
            frozenset(msg["leave"]) | empty,
            kept,
            _own_sources(side, mapping.get("values") or {}),
        )
        answer["kept"] = "connect" in side
        drawn = await async_readable(hass, document)  # as a panel is sent it, for the preview
        start = _own_start(document, noted)
        connection.send_result(
            msg["id"],
            answer | {"document": drawn, "source": source, "state": start | (side.get("state") or {}), "text": text},
        )
    except ConnectError as err:
        _send(connection, msg["id"], err)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/screens/connect_pictures",
        vol.Required("document"): str,
        vol.Required("cameras"): vol.All({str: str}, vol.Length(max=8)),
        vol.Required("size"): vol.All([vol.All(int, vol.Range(min=1, max=4096))], vol.Length(min=2, max=2)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_connect_pictures(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Events `{values}`: the links of the pictures of the cameras picked for a screen, now and at each rotation, for
    the preview of the Connect sheet; they end with the subscription. Only for what the screen shows a camera in, and
    only cameras: no other entity's picture has a link here."""  # @req HA-145
    try:
        document, ports, _ = read(msg["document"], None)
        shown = {p["key"] for p in ports if p.get("attribute") == "entity_picture"}
        for key, entity_id in msg["cameras"].items():
            if key not in shown or entity_id.partition(".")[0] != "camera":
                raise ConnectError("bad_mapping", f"{key}: no camera")
        bound = _bindings(hass, document, ports, {k: f"{e}.entity_picture" for k, e in msg["cameras"].items()})
    except ConnectError as err:
        _send(connection, msg["id"], err)
        return

    @callback
    def send(values: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {"values": values}))

    bindings = BindingSet(hass, parse_bindings(hass, bound), send, (msg["size"][0], msg["size"][1]), None, document)
    connection.subscriptions[msg["id"]] = bindings.async_stop
    connection.send_result(msg["id"])
    if bound:
        send(bindings.async_start())


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/screens/connect",
        **_SOURCE,
        vol.Required("panel_id"): str,
        vol.Optional("name", default="screen"): vol.All(str, vol.Length(max=80)),
        vol.Required("mapping"): _MAPPING,
        vol.Required("allow"): [str],
        vol.Optional("pictures"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_connect(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Save the screen with the person's devices and the buttons they allowed, and show it."""
    try:
        text, side, _ = await async_source(hass, msg.get("document"), msg.get("file"), msg.get("panel_id"))
        file = msg.get("file") or (None if msg.get("document") is not None else _shown_file(hass, msg["panel_id"]))
        result = await async_connect(
            hass,
            text,
            side,
            file,
            msg["name"],
            msg["panel_id"],
            msg["mapping"],
            msg["allow"],
            msg.get("state"),
            msg.get("pictures"),
        )
        connection.send_result(msg["id"], result)
    except ConnectError as err:
        _send(connection, msg["id"], err)
    except OSError as err:
        _LOGGER.warning("connect a screen: %s", type(err).__name__)
        connection.send_error(msg["id"], "write_failed", "write_failed")


def _shown_file(hass: HomeAssistant, panel_id: str) -> str | None:
    return (_panel(hass, panel_id).screen or {}).get("file")


@callback
def async_setup(hass: HomeAssistant) -> None:
    for command in (ws_connect_check, ws_connect, ws_connect_pictures):
        websocket_api.async_register_command(hass, command)
