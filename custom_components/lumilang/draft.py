"""A screen from a sentence (HA-117): the person's own AI, asked over Home Assistant's AI Task, draws it.

Nothing leaves before the person asks, and then only what Assist may see already goes to the AI they chose. The AI is
given no tools and what it answers is not trusted: it names entities it was sent and actions from the table below, and
this module writes every binding and every action itself. The answer is a draft; a dashboard saved with it keeps it.
"""  # @req HA-117

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
from datetime import timedelta
import json
import logging
import math
from pathlib import Path
import re
import secrets
import time
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import Event, HomeAssistant, State, callback, split_entity_id
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import assistant_document, icons, pictures
from .const import DOMAIN
from .designs import DESIGNS, renamed
from .lumilang import LumiLangError, count_nodes, emit_verbs, state_keys
from .spec import SPEC_SCHEMA

_LOGGER = logging.getLogger(__name__)

AI_TASK = "ai_task"
ASSISTANT = "conversation"
FULL, MOST = 60, 400  # entities sent with their attributes, and by name only
STEPS_BACK = 20
KEPT_DAYS = 7  # a draft no dashboard names
NODES = 300
DEEP = 40  # objects and lists in each other; a drawing needs about 12
ANSWER_S = 240
NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
FIELD = re.compile(r"[A-Za-z_][\w-]{0,40}(\.[A-Za-z_][\w-]{0,40}){0,3}")
WORD = re.compile(r"\w{3,}")
SIZES = {"small": 2, "medium": 4, "large": 6}
UNKNOWN = "–"
SLIDER_PX, CORNER_PX = 42, 12  # Home Assistant's own feature row
LOOK = re.compile(r"color|font|opacity|letter-spacing|(background|border|gradient|shadow|fill|stroke|arc)-[a-z-]+")
GLYPHS = str.maketrans({"\u2212": "\u2013", "\u2026": "...", "\u202f": " ", "\u00a0": " "})  # what the faces lack
FILLS = ("accent", "light", "heat", "cool", "water", "shade", "ok", "warn", "danger")
# Percentages an entity reports in another scale.
PERCENT = {
    (
        "light",
        "brightness_pct",
    ): "{{% if is_state('{e}', 'on') %}}{{{{ ((state_attr('{e}', 'brightness') or 255) / 2.55) "
    "| round | int }}}}{{% else %}}0{{% endif %}}",
    ("media_player", "volume_pct"): "{{{{ ((state_attr('{e}', 'volume_level') or 0) * 100) | round | int }}}}",
}
SWITCHED = ("light", "switch", "fan", "input_boolean", "media_player", "humidifier")


class Do:
    """One action an answer may name: for which domains, by which service, with which value."""

    def __init__(
        self,
        domains: tuple[str, ...],
        service: str,
        field: str | None = None,
        now: str | None = None,
        bounds: tuple[Any, Any] = (0, 100),
        scale: int = 1,
        choices: str | None = None,
        needs: dict[str, int] | None = None,
    ) -> None:
        self.domains, self.service, self.field, self.now = domains, service, field, now
        self.bounds, self.scale, self.choices, self.needs = bounds, scale, choices, needs or {}


_BRIGHT = "((state_attr('{e}', 'brightness') or 0) / 2.55)"
DO: dict[str, Do] = {
    "toggle": Do(SWITCHED, "toggle"),
    "turn_on": Do(SWITCHED, "turn_on"),
    "turn_off": Do(SWITCHED, "turn_off"),
    "set_brightness": Do(("light",), "turn_on", "brightness_pct", _BRIGHT),
    "open": Do(("cover", "valve"), "open_{d}", needs={"cover": 1, "valve": 1}),
    "close": Do(("cover", "valve"), "close_{d}", needs={"cover": 2, "valve": 2}),
    "stop": Do(("cover", "valve"), "stop_{d}", needs={"cover": 8, "valve": 8}),
    "set_position": Do(
        ("cover",), "set_cover_position", "position", "state_attr('{e}', 'current_position')", needs={"cover": 4}
    ),
    "set_temperature": Do(
        ("climate", "water_heater"),
        "set_temperature",
        "temperature",
        "state_attr('{e}', 'temperature')",
        bounds=("min_temp", "max_temp"),
        needs={"climate": 1, "water_heater": 1},
    ),
    "set_mode": Do(("climate",), "set_hvac_mode", "hvac_mode", choices="hvac_modes"),
    "play_pause": Do(("media_player",), "media_play_pause"),
    "next": Do(("media_player",), "media_next_track", needs={"media_player": 32}),
    "previous": Do(("media_player",), "media_previous_track", needs={"media_player": 16}),
    "set_volume": Do(
        ("media_player",),
        "volume_set",
        "volume_level",
        "((state_attr('{e}', 'volume_level') or 0) * 100)",
        scale=100,
        needs={"media_player": 4},
    ),
    "select": Do(("select", "input_select"), "select_option", "option", choices="options"),
    "set_number": Do(("number", "input_number"), "set_value", "value", "states('{e}')", bounds=("min", "max")),
    "press": Do(("button", "input_button"), "press"),
    "run": Do(("script", "scene"), "turn_on"),
    "start": Do(("vacuum",), "start"),
    "pause": Do(("vacuum",), "pause"),
    "dock": Do(("vacuum",), "return_to_base"),
    "lock": Do(("lock",), "lock"),
    "unlock": Do(("lock",), "unlock"),
}

DRAFTS: HassKey[Drafts] = HassKey(f"{DOMAIN}_drafts")
# What the page found in a drawing: a sentence, and the drawn texts its [0], [1] stand for (`told`).
FAULT = {
    vol.Required("say"): vol.All(str, vol.Length(max=300)),
    vol.Optional("texts", default=list): vol.All([vol.All(str, vol.Length(max=400))], vol.Length(max=2)),
}
WISH = vol.All(str, vol.Strip, vol.Length(min=2, max=1000))


class Failed(Exception):
    """The person is told `key` (a text of the card's editor) and gets no screen."""

    def __init__(self, key: str, **placeholders: Any) -> None:
        super().__init__(key)
        self.key, self.placeholders = key, placeholders


class Faults(Exception):
    """What is wrong with an answer, said to the AI once."""

    def __init__(self, faults: list[str]) -> None:
        super().__init__("; ".join(faults))
        self.faults = faults


# --- what the AI is sent ------------------------------------------------------------------


def shared(hass: HomeAssistant) -> list[State]:
    """What Assist may see: the only entities an AI is told of or a drawn card may use."""
    return [s for s in hass.states.async_all() if async_should_expose(hass, ASSISTANT, s.entity_id)]


def _room(hass: HomeAssistant, entity_id: str) -> str | None:
    entry = er.async_get(hass).async_get(entity_id)
    device = dr.async_get(hass).async_get(entry.device_id) if entry and entry.device_id else None
    area_id = (entry and entry.area_id) or (device and device.area_id)
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    return area.name if area else None


def _short(value: Any, depth: int = 0) -> Any:
    """An attribute as an example of its shape: a list by its first two elements, a text cut short."""
    if isinstance(value, str):
        return value[:80]
    if isinstance(value, dict):
        return {str(k)[:40]: _short(v, depth + 1) for k, v in list(value.items())[:12]} if depth < 3 else "…"
    if isinstance(value, (list, tuple)):
        plain = all(isinstance(v, (str, int, float)) for v in value)
        return [_short(v, depth + 1) for v in value[: 16 if plain else 2]] if depth < 3 else "…"
    return value if isinstance(value, (int, float, bool)) or value is None else str(value)[:80]


def home(hass: HomeAssistant, wish: str, used: set[str]) -> dict[str, Any]:
    """The house as the AI reads it: the entities nearest to the wish in full, the others by name."""
    words = {w.lower() for w in WORD.findall(wish)}
    rows = []
    for s in shared(hass):
        room = _room(hass, s.entity_id)
        named = " ".join((s.name, room or "", s.entity_id, str(s.attributes.get("device_class", "")))).lower()
        rows.append((s.entity_id not in used, -sum(w in named for w in words), s.entity_id, s, room))
    rows.sort(key=lambda r: r[:3])
    full, brief = [], []
    for *_order, s, room in rows[:MOST]:
        item: dict[str, Any] = {"entity": s.entity_id, "name": s.name, "room": room, "state": s.state[:80]}
        if len(full) >= FULL:
            brief.append(pictures.without({k: item[k] for k in ("entity", "name", "room")}, s.domain))
            continue
        attributes = {
            k: _short(v) for k, v in s.attributes.items() if k not in ("friendly_name", "icon", "attribution")
        }
        extra = [name for domain, name in PERCENT if domain == s.domain]
        item["can"] = [do for do in DO if _can(s, do)]
        item["attributes"] = attributes | dict.fromkeys(extra, "0-100")
        full.append(pictures.without(item, s.domain))
    return {"entities": full, "more_by_name_only": brief}


def _data(tag: str, value: Any) -> str:
    """`value` as a marked block; nothing in it can close the block."""
    return f"<{tag}>\n{json.dumps(value, ensure_ascii=False, default=str).replace('<', chr(92) + 'u003c')}\n</{tag}>"


def prompt(
    guide: str,
    hass: HomeAssistant,
    wish: str,
    width: int,
    language: str,
    card: dict[str, Any] | None = None,
    faults: list[str] | None = None,
    ready: dict[str, Any] | None = None,
) -> str:
    used = _entities(card) if card else set(ready["entities"]) if ready else set()
    parts = [guide, f"# This request\nThe card is {width} px wide. Words on it are in the language `{language}`."]
    parts.append(_data("home", home(hass, wish, used)))
    if card:
        parts.append(_data("card", card))
    elif ready:
        may = {s.entity_id for s in shared(hass)}
        parts.append(_data("ready", {**ready, "entities": [e for e in ready["entities"] if e in may]}))
    if faults:
        parts.append(_data("faults", faults))
        parts.append("The card above was your answer and has these faults. Answer with the whole object, mended.")
    parts.append(f"The person's wish: {json.dumps(wish, ensure_ascii=False)}")
    return "\n\n".join(parts)


# --- what it answers ----------------------------------------------------------------------


def answer_of(text: Any) -> dict[str, Any]:
    """The one JSON object in an AI's answer."""
    if isinstance(text, dict):
        return text
    text = str(text)
    decoder, at = json.JSONDecoder(), text.find("{")
    while at >= 0:
        try:
            found, _end = decoder.raw_decode(text, at)
        except ValueError:
            at = text.find("{", at + 1)
            continue
        except RecursionError:
            break
        if isinstance(found, dict) and ("root" in found or "cannot" in found):
            return found
        at = text.find("{", at + 1)
    raise Faults(["the answer is not one whole JSON object with `root`"])


def _listed(value: Any) -> list[Any]:
    return value if isinstance(value, list) else [value]


def whole(answer: dict[str, Any]) -> dict[str, Any]:
    """`answer` where every part has the shape the rest of this module reads; Faults that say which has not."""
    faults, open_ = [], [(answer, 0)]
    while open_:
        node, deep = open_.pop()
        if deep > DEEP:
            raise Faults([f"root: at most {DEEP} nodes inside each other"])
        if isinstance(node, float) and not math.isfinite(node):
            raise Faults(["a number in the answer is no number"])
        kids = node.values() if isinstance(node, dict) else node if isinstance(node, list) else ()
        open_ += [(kid, deep + 1) for kid in kids]
    for what in ("inputs", "controls", "state"):
        given = answer.get(what)
        if given is not None and not isinstance(given, dict):
            faults.append(f"{what}: an object of names")
        elif what != "state":
            for name, value in (given or {}).items():
                parts = _listed(value) if what == "controls" else [value]
                if not parts or not all(isinstance(p, dict) and _names_entities(p.get("entity")) for p in parts):
                    form = 'write {"entity": …' + (
                        f', "do": …}}; `do` is one of {", ".join(DO)}' if what == "controls" else "}"
                    )
                    faults.append(f"{what}.{str(name)[:40]}: {form}")
    if not isinstance(answer.get("size", ""), str):
        faults.append("size: small, medium or large")
    if faults:
        raise Faults(faults[:12])
    return answer


def _names_entities(value: Any) -> bool:
    return bool(value) and all(isinstance(e, str) for e in _listed(value))


def _entities(answer: dict[str, Any]) -> set[str]:
    controls = [c for v in (answer.get("controls") or {}).values() for c in _listed(v)]
    named = [e for x in [*(answer.get("inputs") or {}).values(), *controls] for e in _listed(x.get("entity"))]
    return {e for e in named if isinstance(e, str)}


def _can(state: State, do: str) -> bool:
    """Whether this action exists for this entity, with what it supports."""
    d = DO[do]
    if state.domain not in d.domains:
        return False
    need = d.needs.get(state.domain, 0)
    if need and not int(state.attributes.get("supported_features") or 0) & need:
        return False
    if do == "set_brightness":
        return bool(set(state.attributes.get("supported_color_modes") or []) - {"onoff", "unknown"})
    return not d.choices or bool(state.attributes.get(d.choices))


def _input(hass: HomeAssistant, name: str, spec: Any, allowed: set[str]) -> dict[str, Any]:
    """The binding of one input, written here from what the answer names."""
    if not isinstance(spec, dict) or not isinstance(spec.get("entity"), str):
        raise Faults([f'inputs.{name}: write {{"entity": …}}'])
    e, attribute = spec["entity"], spec.get("attribute")
    if e not in allowed or (state := hass.states.get(e)) is None:
        raise Faults([f"inputs.{name}: there is no entity {str(e)[:80]} in the data"])
    if attribute is None or attribute == "state":
        return {"entity_id": e, "default": UNKNOWN}
    if not isinstance(attribute, str):
        raise Faults([f"inputs.{name}: `attribute` is one name"])
    if template := PERCENT.get((state.domain, attribute)):
        return {"template": template.format(e=e)}
    if not FIELD.fullmatch(attribute) or attribute not in state.attributes:
        raise Faults([f"inputs.{name}: {e} has no attribute {str(attribute)[:60]}"])
    if attribute in ("entity_picture", "access_token"):
        raise Faults([f"inputs.{name}: {attribute} cannot be shown"])
    if not isinstance(state.attributes[attribute], (list, tuple)):
        return {"entity_id": e, "attribute": attribute, "default": UNKNOWN}
    count, field = spec.get("count", 8), spec.get("field")
    if not isinstance(count, int) or not 1 <= count <= 32:
        raise Faults([f"inputs.{name}: count is 1 to 32"])
    if field is not None and (not isinstance(field, str) or not FIELD.fullmatch(field)):
        raise Faults([f"inputs.{name}: field is a name such as line or route.name"])
    picked = f" | map(attribute='{field}')" if field else ""
    rows = f"(state_attr('{e}', '{attribute}') or [])[:{count}]{picked}"
    return {"template": f"{{{{ {rows} | map('default', '{UNKNOWN}', true) | list }}}}"}


def _control(hass: HomeAssistant, verb: str, spec: Any, allowed: set[str]) -> dict[str, Any]:
    """The action of one control, written here: the answer names an entity and a word of the table, never a service."""
    where = f"controls.{verb}"
    if not isinstance(spec, dict) or not isinstance(do := spec.get("do"), str) or do not in DO:
        raise Faults([f"{where}: `do` is one of {', '.join(DO)}"])
    ids = _listed(spec.get("entity"))
    if not 1 <= len(ids) <= 12 or not all(isinstance(e, str) for e in ids):
        raise Faults([f"{where}: `entity` is one entity or a list of up to 12"])
    d, states = DO[do], []
    for e in ids:
        if e not in allowed or (state := hass.states.get(e)) is None:
            raise Faults([f"{where}: there is no entity {str(e)[:80]} in the data"])
        if not _can(state, do):
            raise Faults(
                [f"{where}: {e} cannot {do}; it can {', '.join(x for x in DO if _can(state, x)) or 'nothing'}"]
            )
        states.append(state)
    if len({s.domain for s in states}) > 1:
        raise Faults([f"{where}: entities of one kind only; give the verb a list of controls for several kinds"])
    first = states[0]
    step: dict[str, Any] = {
        "action": f"{first.domain}.{d.service.format(d=first.domain)}",
        "target": {"entity_id": ids},
    }
    if d.field is None:
        return step
    to, by = spec.get("to"), spec.get("by")
    if d.choices:
        if to not in first.attributes[d.choices]:
            raise Faults([f"{where}: `to` is one of {', '.join(map(str, first.attributes[d.choices]))}"])
        if "{" in str(to):  # Home Assistant would run it as a template
            raise Faults([f"{where}: this option cannot be chosen from a card"])
        return {**step, "data": {d.field: to}}
    for given in (to, by):
        if given is not None and (isinstance(given, bool) or not isinstance(given, (int, float))):
            raise Faults([f"{where}: `to` and `by` are numbers"])
    lo, hi = (
        first.attributes.get(b, 0 if i == 0 else 100) if isinstance(b, str) else b for i, b in enumerate(d.bounds)
    )
    now = f"({(d.now or '0').format(e=first.entity_id)}) | float({float(lo)})"
    value = (
        str(float(to)) if to is not None else f"({now}) + ({float(by)})" if by is not None else f"value | float({now})"
    )
    value = f"[[({value}), {float(lo)}] | max, {float(hi)}] | min"
    return {**step, "data": {d.field: f"{{{{ ({value}){f' / {d.scale}' if d.scale != 1 else ''} }}}}"}}


def _plain(value: Any) -> bool:
    return isinstance(value, (str, int, float)) and len(str(value)) <= 200


def _pressed(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        if isinstance(node.get("on"), dict):
            yield node
        for v in node.values():
            yield from _pressed(v)
    elif isinstance(node, list):
        for v in node:
            yield from _pressed(v)


def _bound(node: dict[str, Any]) -> tuple[str, float, float, float]:
    """The input a slider or an arc shows, and its range and step."""
    bind = node.get("bind") or (node.get("value") if node["type"] == "arc" else None)  # an arc as `_arc` leaves it
    if not isinstance(bind, dict) or not isinstance(key := bind.get("$"), str) or not NAME.fullmatch(key):
        raise Faults([f'the {node["type"]} needs "bind": {{"$": an input, "min": …, "max": …}}'])
    lo, hi, step = bind.get("min", 0), bind.get("max", 100), bind.get("step", 1)
    if not all(isinstance(v, (int, float)) for v in (lo, hi, step)) or lo >= hi:
        raise Faults([f"the {node['type']} of {key}: `min` and `max` are numbers, `min` the smaller"])
    return key, lo, hi, step


POSITIONS = ("current_position", "position")
GRIP = {"type": "box", "width": 5, "height": 22, "border-radius": 2, "background-color": "surface-1"}


def _slider(node: dict[str, Any], shut: frozenset[str]) -> dict[str, Any]:
    """A slider as Home Assistant draws one and the ready cards do: a wide track, filled from the left up to its grip.
    A blind's position (`shut`) is filled as far as the blind covers the window.

    The language's own slider wears the engine's accent colour, which is not the page's."""
    key, lo, hi, step = _bound(node)
    on = node.get("on") if isinstance(node.get("on"), dict) else {}
    closes = key in shut
    share = f"({hi} - {key})" if closes else f"({key} - ({lo}))"
    least = f"{{{key} >= {hi}}}" if closes else f"{{{key} <= {lo}}}"
    track = {k: node[k] for k in ("id", "width", "at", "anchor", "hidden") if k in node}
    return {
        "type": "box",
        "id": f"{key}_slider",
        "width": "fill",
        **track,
        "height": SLIDER_PX,
        "border-radius": CORNER_PX,
        "background-color": "surface-2",
        "drag": {"x": {"set": key, "min": lo, "max": hi, "step": step, **({"direction": "to-left"} if closes else {})}},
        **({"on": {"drag-end": on["change"]}} if isinstance(on.get("change"), str) else {}),
        "children": [
            {
                "type": "row",
                "height": "fill",
                "width": f"{{(clamp({share} * 100 / {hi - lo}, 0, 100) * 0.92 + 8) * 1%}}",
                "justify": "end",
                "align": "center",
                "gap": 7,
                "border-radius": CORNER_PX,
                "background-color": node["color"] if node.get("color") in FILLS else "accent",
                "while": [{"state": least, "background-opacity": 0}],
                "children": [
                    {**GRIP, "while": [{"state": least, "background-color": "muted"}]},
                    {"type": "box"},
                ],
            }
        ],
    }


def _unknown_symbol(node: Any) -> bool:
    """A symbol the engine does not hold: left out, its word says it, and no address is asked for it."""
    src = node.get("src") if isinstance(node, dict) and node.get("type") == "image" else None
    if not isinstance(src, str) or not src.startswith("mdi:"):
        return False
    return src[4:] not in icons.MDI_SUBSET and src[4:] not in icons.MDI_NEAR


def _rows_there_are(node: Any, lists: set[str]) -> None:
    """A row drawn for an element a list does not have is hidden, not drawn with nothing in it."""
    if isinstance(node, list):
        for v in node:
            _rows_there_are(v, lists)
    elif isinstance(node, dict):
        read = (
            [v.get("$") for v in (node.get("binding") or {}).values() if isinstance(v, dict)]
            if isinstance(node.get("binding"), dict)
            else []
        )
        if node.get("type") == "repeat" and (mine := [n for n in read if n in lists]):
            index = node["as"] if isinstance(node.get("as"), str) else "i"
            for kid in node.get("children") or []:
                if isinstance(kid, dict):
                    kid.setdefault("hidden", f"{{{index} >= {mine[0]}_count}}")
        _rows_there_are(node.get("children"), lists)


def _readable_when_chosen(node: dict[str, Any], out: dict[str, Any]) -> None:
    """The label of a key that turns the accent's colour turns the colour that is read on it."""
    looks = node.get("while") if isinstance(node.get("while"), list) else []
    chosen = [
        w["state"][1:-1]
        for w in looks
        if isinstance(w, dict) and w.get("background-color") == "accent" and str(w.get("state")).startswith("{")
    ]
    if len(chosen) != 1:
        return
    for kid in out.get("children") or []:
        if isinstance(kid, dict) and kid.get("type") == "label" and kid.get("style", {}).get("color", "fg") == "fg":
            kid["style"] = {**kid.get("style", {}), "color": f"{{({chosen[0]}) ? 'on-accent' : 'fg'}}"}


def _arc(node: dict[str, Any]) -> dict[str, Any]:
    """A share of a whole as an open ring, its track in the keys' colour: the engine's own look is another."""
    key, low, high, _step = _bound(node)
    fill = node.get("color") if node.get("color") in FILLS else "accent"
    size = node.get("width")
    size = size if isinstance(size, int) and 48 <= size <= 200 else 120
    return {
        "type": "arc",
        **{k: node[k] for k in ("id", "at", "anchor", "hidden") if k in node},
        "width": size,
        "height": size,
        "value": {"$": key, "min": low, "max": high},
        "style": {
            "arc-width": 10, "arc-color": fill, "track-color": "surface-2", "arc-knob": False, "from": 135, "to": 45
        },
    }  # fmt: skip


def _drawn(node: Any, shut: frozenset[str] = frozenset()) -> Any:
    """The answer's nodes with each slider in the house's form, and each look where a document holds it (`style`)."""
    if isinstance(node, list):
        return [_drawn(v, shut) for v in node]
    if not isinstance(node, dict):
        return node
    if isinstance(node.get("children"), list):
        node = {**node, "children": [k for k in node["children"] if not _unknown_symbol(k)]}
    if node.get("type") == "slider":
        node = _slider(node, shut)
    elif node.get("type") == "image" and isinstance(node.get("src"), str) and node["src"].startswith("mdi:"):
        name = node["src"][4:]
        node = {**node, "src": f"mdi:{name if name in icons.MDI_SUBSET else icons.MDI_NEAR[name]}"}
    elif node.get("type") == "arc":
        return _arc(node)
    if not isinstance(node.get("type"), str):
        return {k: _drawn(v, shut) for k, v in node.items()}
    given = node.get("style") if isinstance(node.get("style"), dict) else {}
    style = {**given, **{k: v for k, v in node.items() if LOOK.fullmatch(k)}}
    out = {k: _drawn(v, shut) for k, v in node.items() if k != "style" and not LOOK.fullmatch(k)}
    if "lines" in out:
        out["max-lines"] = out.pop("lines")
    if node["type"] == "col":
        out.setdefault("align", "start")  # texts under each other share their left edge
    elif node["type"] == "label":
        out["text"] = str(out.get("text", "")).translate(GLYPHS)
        if style.get("font") in ("numeral", "display"):  # engraved faces, strangers beside Home Assistant's
            style["font"] = "title"
    _readable_when_chosen(node, out)
    return out | ({"style": style} if style else {})


def build(hass: HomeAssistant, answer: dict[str, Any], allowed: set[str]) -> dict[str, Any]:
    """The spec an answer draws; Faults with everything wrong in it at once."""
    whole(answer)
    faults: list[str] = []
    bindings: dict[str, Any] = {}
    actions: dict[str, Any] = {}

    def each(what: str, make: Callable[[str, Any], None]) -> None:
        given = answer.get(what) or {}
        if not isinstance(given, dict) or len(given) > 80:
            faults.append(f"{what}: an object of at most 80 names")
            return
        for name, value in given.items():
            if not isinstance(name, str) or not NAME.fullmatch(name):
                faults.append(f"{what}.{str(name)[:40]}: a name is a-z, 0-9 and _, from a letter")
                continue
            try:
                make(name, value)
            except Faults as err:
                faults.extend(err.faults)

    def remembered(name: str, value: Any) -> None:
        if name in bindings:
            return  # an input's value is the house's, whatever the answer writes for it
        if not (_plain(value) or (isinstance(value, list) and len(value) <= 32 and all(map(_plain, value)))):
            raise Faults([f"state.{name}: a number, a short text or a list of them"])
        bindings[name] = {"template": f"{{{{ {json.dumps(value)} }}}}"}

    each("inputs", lambda n, v: bindings.__setitem__(n, _input(hass, n, v, allowed)))
    each("controls", lambda n, v: actions.__setitem__(n, [_control(hass, n, c, allowed) for c in _listed(v)[:8]]))
    each("state", remembered)
    root = answer.get("root")
    if not isinstance(root, dict) or not isinstance(root.get("type"), str):
        raise Faults([*faults, "root: a node of type col, row or box"])
    try:
        inputs = (answer.get("inputs") or {}).items()
        shut = frozenset(
            n for n, i in inputs if str(i["entity"]).startswith("cover.") and i.get("attribute") in POSITIONS
        )
        root = _drawn({**root, "width": "fill", "height": "fill"}, shut)
        for kid in root.get("children") or [] if root["type"] == "row" else []:
            if isinstance(kid, dict) and kid.get("type") == "col":
                kid.setdefault("justify", "center")  # beside a symbol, not above it
        if root["type"] == "col":
            root["justify"] = "center"  # the card becomes as high as its content, so nothing is spread over it
    except Faults as err:
        raise Faults([*faults, *err.faults]) from err
    lists = {
        n for n, b in bindings.items() if n in (answer.get("inputs") or {}) and "| list }}" in b.get("template", "")
    }
    _rows_there_are(root, lists)
    for name in lists:
        bindings[f"{name}_count"] = {"template": bindings[name]["template"].replace("| list }}", "| list | count }}")}
    document = {"lumilang": 1, "id": "card", "root": root}
    try:
        if count_nodes(root, {}) > NODES:
            faults.append(f"root: at most {NODES} nodes")
        if missing := sorted(state_keys(document) - set(bindings)):
            faults.append(f"read but neither in inputs nor in state: {', '.join(missing)[:200]}")
        if missing := sorted(emit_verbs(document) - set(actions)):
            faults.append(f"emitted but not in controls: {', '.join(missing)[:200]}")
        if unused := sorted(set(actions) - emit_verbs(document)):
            faults.append(f"in controls but no node emits it: {', '.join(unused)[:200]}")
        if why := assistant_document.refusal(document, {"bindings": bindings, "actions": actions}):
            faults.append(why)
    except (LumiLangError, RecursionError, TypeError, ValueError, AttributeError) as err:
        faults.append(str(err)[:300])
    if faults:
        raise Faults(faults[:12])
    tile = {"tile": "lumilang", "node": root, "bindings": bindings, "actions": actions}
    spec = {"header": "none", "theme": "ha", "pages": [{"layout": "focus", "tiles": [tile]}]}
    try:
        return SPEC_SCHEMA(spec)
    except vol.Invalid as err:
        raise Faults([str(err)[:300]]) from err


# --- the drafts ---------------------------------------------------------------------------


class Drafts:
    """Screens drawn from a sentence and not kept yet, by the id each will have as a screen."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.drafts")
        self._drafts: dict[str, dict[str, Any]] = {}
        self._loaded = asyncio.Lock()
        self._ready = False
        self._keeping = asyncio.Lock()

    async def _load(self) -> None:
        async with self._loaded:
            if not self._ready:
                self._drafts = await self._store.async_load() or {}
                self._ready = True

    async def async_get(self, draft_id: str) -> dict[str, Any] | None:
        await self._load()
        draft = self._drafts.get(draft_id)
        # One that was kept is its screen's: once that is deleted, it is too.
        return None if draft and draft.get("kept") and draft_id not in self.hass.data[DESIGNS] else draft

    async def async_put(self, draft_id: str | None, wish: str, answer: dict[str, Any], again: bool = False) -> str:
        """The answer as the draft's newest state; `again`: it mends the last one instead of following it."""
        await self._load()
        old = self._drafts.get(draft_id or "", {}).get("steps", [])
        draft_id = self._new()
        steps = [*(old[:-1] if again else old), {"wish": wish, "answer": answer}][-STEPS_BACK - 1 :]
        self._save(draft_id, steps)
        return draft_id

    def _new(self) -> str:
        """An id for a draft's next step: a dashboard names the step it was saved with, so Cancel leaves that one shown
        and a kept screen stays as it is wherever else it is shown."""
        return f"d{secrets.token_hex(8)}"

    async def async_back(self, draft_id: str) -> str:
        """The draft one step earlier, by its id now."""
        await self._load()
        steps = self._drafts.get(draft_id, {}).get("steps", [])
        if len(steps) < 2:
            return draft_id
        draft_id = self._new()
        self._save(draft_id, steps[:-1])
        return draft_id

    def _save(self, draft_id: str, steps: list[dict[str, Any]]) -> None:
        self._drafts[draft_id] = {"steps": steps, "at": dt_util.utcnow().isoformat()}
        self._store.async_delay_save(lambda: self._drafts, 1)

    def spec(self, draft: dict[str, Any]) -> dict[str, Any]:
        """Drawn anew from the answer: what is no longer shared or cannot do it any more is a fault now."""
        answer = draft["steps"][-1]["answer"]
        return build(self.hass, answer, {s.entity_id for s in shared(self.hass)} | set(answer.get("by_hand", [])))

    def as_it_is(self, draft_id: str) -> dict[str, Any]:
        """The draft's answer with what the person drew differently in the editor since they kept it."""
        answer = self._drafts[draft_id]["steps"][-1]["answer"]
        if (design := self.hass.data[DESIGNS].get(draft_id)) is None:
            return answer
        try:
            built = self.spec(self._drafts[draft_id])["pages"][0]["tiles"][0]
        except Faults:  # a device is gone or no longer shared: the AI is told so when it answers
            return answer
        pages = design["spec"].get("pages") or [{"tiles": design["spec"].get("tiles") or []}]
        tiles = [t for p in pages for t in p.get("tiles") or []]
        if len(tiles) != 1 or any(tiles[0].get(k) != built.get(k) for k in ("tile", "bindings", "actions")):
            raise Failed("ai_edited")
        return answer if tiles[0]["node"] == built["node"] else {**answer, "root": tiles[0]["node"]}

    async def async_keep(self, _event: Any = None) -> None:
        async with self._keeping:
            await self._async_keep()

    async def _async_keep(self) -> None:
        """A saved dashboard names a draft: it is a screen from now on, and its steps stay for the next change. A draft
        no dashboard names goes after a week."""
        await self._load()
        if not self._drafts:
            return
        named = await self._named()
        designs = self.hass.data[DESIGNS]
        for draft_id in [d for d, v in self._drafts.items() if d in named and d not in designs and not v.get("kept")]:
            answer = self._drafts[draft_id]["steps"][-1]["answer"]
            try:
                spec = self.spec(self._drafts[draft_id])
            except Faults as err:
                _LOGGER.warning("the screen %s cannot be kept: %s", draft_id, err)
                continue
            await designs.async_create({"name": title_of(answer), "spec": spec}, draft_id)
            self._drafts[draft_id]["kept"] = True
        old = (dt_util.utcnow() - timedelta(days=KEPT_DAYS)).isoformat()
        self._drafts = {d: v for d, v in self._drafts.items() if d in designs or (v["at"] > old and not v.get("kept"))}
        self._store.async_delay_save(lambda: self._drafts, 1)

    async def _named(self) -> set[str]:
        """The screens the home's dashboards name."""
        found: set[str] = set()

        def look(node: Any) -> None:
            if isinstance(node, dict):
                if node.get("type") == "custom:lumilang-card" and isinstance(node.get("screen"), str):
                    found.add(node["screen"])
                for v in node.values():
                    look(v)
            elif isinstance(node, list):
                for v in node:
                    look(v)

        for dashboard in list(getattr(self.hass.data.get("lovelace"), "dashboards", {}).values()):
            try:
                look(await dashboard.async_load(False))
            except HomeAssistantError:  # a dashboard Home Assistant makes itself has no config
                continue
        return found


def title_of(answer: dict[str, Any]) -> str:
    return " ".join(str(answer.get("title") or "").split())[:60] or "Screen"


def uses(hass: HomeAssistant, answer: dict[str, Any]) -> list[dict[str, Any]]:
    """Every device the screen reads or acts on, and what it does: shown before anything is kept."""
    does: dict[str, list[str]] = {e: [] for e in sorted(_entities(answer))}
    for control in (c for v in (answer.get("controls") or {}).values() for c in _listed(v)):
        for e in _listed(control["entity"]):
            if control["do"] not in does[e]:
                does[e].append(control["do"])
    return [{"entity": e, "name": s.name if (s := hass.states.get(e)) else e, "does": d} for e, d in does.items()]


def unshared(hass: HomeAssistant, wish: str) -> list[str]:
    """Devices the wish names that Assist may not see: the person is told, the AI is not."""
    low = wish.lower()

    def named(name: str) -> bool:
        # One word is a name only as it is written: "volume" is not the device "Volume".
        return name.lower() in low if " " in name else len(name) > 3 and name[0].isupper() and name in wish

    return sorted(
        s.name
        for s in hass.states.async_all()
        if named(s.name) and not async_should_expose(hass, ASSISTANT, s.entity_id)
    )[:5]


# --- a device in another's place, and what the AI is not told ---------------------------------

SAID = ("text", "alt", "title", "note")  # where an answer writes words
QUOTED = "a text with a live value"


def _name(hass: HomeAssistant, entity_id: str) -> str:
    """A device's name as a drawing can hold it: nothing in it opens or ends an expression."""
    return re.sub(r"[{}'\"\\\\]", "", s.name) if (s := hass.states.get(entity_id)) else entity_id


def reworded(answer: Any, old: str, new: str, others: tuple[str, ...] = ()) -> Any:
    """`answer` with the name `old` as `new` in its words; a longer name in `others` that holds `old` is left alone."""
    names = sorted({old, *(o for o in others if old in o)}, key=len, reverse=True)
    find = re.compile(rf"(?<!\w)(?:{'|'.join(map(re.escape, names))})(?!\w)")

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(v) for v in node]
        if not isinstance(node, dict):
            return node
        return {
            k: find.sub(lambda m: new if m[0] == old else m[0], v) if k in SAID and isinstance(v, str) else walk(v)
            for k, v in node.items()
        }

    return walk(answer) if old else answer


def _words(node: Any, keys: tuple[str, ...]) -> Iterator[str]:
    if isinstance(node, dict):
        for k, v in node.items():
            if k in keys and isinstance(v, str):
                yield v
            else:
                yield from _words(v, keys)
    elif isinstance(node, list):
        for v in node:
            yield from _words(v, keys)


def told(faults: list[dict[str, Any]], answer: dict[str, Any] | None) -> list[str]:
    """What the page found, for the AI: a drawn text is named as the answer wrote it, never by the value it showed,
    which may be that of a device the person does not share."""
    root = (answer or {}).get("root")
    texts, names = list(_words(root, ("text",))), {*_words(root, ("id", "emit", "tap", "change"))}

    def source(drawn: str) -> str:
        if (name := drawn.rpartition(".")[2]) in names:
            return f'"{name}"'
        fits = [t for t in texts if re.fullmatch(".*".join(map(re.escape, re.split(r"\{[^}]*\}", t))), drawn, re.S)]
        best = max(fits, key=lambda t: len(re.sub(r"\{[^}]*\}", "", t)), default=None)
        return QUOTED if best is None else json.dumps(best[:120], ensure_ascii=False)

    out = []
    for fault in faults:
        said = fault["say"]
        for i, drawn in enumerate(fault["texts"]):
            said = said.replace(f"[{i}]", source(drawn))
        out.append(said)
    return out


def _untold(faults: list[str], answer: dict[str, Any] | None, secret: list[str]) -> list[str]:
    """Faults of a part that names a device the AI does not know say only that it does not fit: no option of it."""

    def hides(fault: str) -> bool:
        found = re.match(r"(inputs|controls)\.(\w+):", fault)
        parts = _listed(((answer or {}).get(found[1]) or {}).get(found[2])) if found else []
        return any(e in secret for p in parts if isinstance(p, dict) for e in _listed(p.get("entity")))

    return [f"{f.partition(':')[0]}: this does not fit its device" if hides(f) else f for f in faults]


# --- the AI -------------------------------------------------------------------------------


def agents(hass: HomeAssistant) -> dict[str, Any]:
    """The AIs Home Assistant can ask for data, and the one the home prefers."""
    try:
        from homeassistant.components.ai_task import DATA_COMPONENT, DATA_PREFERENCES, AITaskEntityFeature
    except ImportError:
        return {"agents": [], "preferred": None}
    if (component := hass.data.get(DATA_COMPONENT)) is None:
        return {"agents": [], "preferred": None}
    able = [e for e in component.entities if AITaskEntityFeature.GENERATE_DATA in (e.supported_features or 0)]
    found = [{"id": e.entity_id, "name": s.name if (s := hass.states.get(e.entity_id)) else e.entity_id} for e in able]
    preferred = prefs.gen_data_entity_id if (prefs := hass.data.get(DATA_PREFERENCES)) else None
    ids = [a["id"] for a in found]
    return {"agents": found, "preferred": preferred if preferred in ids else next(iter(ids), None)}


async def _ask(hass: HomeAssistant, agent: str, instructions: str, context: Any) -> dict[str, Any]:
    from homeassistant.components.ai_task import async_generate_data

    try:
        async with asyncio.timeout(ANSWER_S):
            result = await async_generate_data(
                hass, task_name="LumiLang screen", entity_id=agent, instructions=instructions, context=context
            )
    except TimeoutError as err:
        raise Failed("ai_slow") from err
    except HomeAssistantError as err:
        raise Failed("ai_failed", reason=str(err)[:200]) from err
    return answer_of(result.data)


async def async_make(hass: HomeAssistant, msg: dict[str, Any], context: Any, said: Callable[[dict], None]) -> None:
    """One wish to one draft: ask, check, and once more with what was wrong."""
    drafts = hass.data[DRAFTS]
    guide = await hass.async_add_executor_job(Path(__file__).with_name("draft_guide.md").read_text, "utf-8")
    guide = guide.replace("SYMBOLS", " ".join(sorted(icons.MDI_SUBSET)))
    known = agents(hass)
    agent = msg.get("agent") or known["preferred"]
    if agent not in [a["id"] for a in known["agents"]]:
        raise Failed("ai_none")
    began, again = time.monotonic(), bool(msg.get("faults"))
    draft = await drafts.async_get(msg["draft"]) if "draft" in msg else None
    card = drafts.as_it_is(msg["draft"]) if draft else None
    faults = told(msg["faults"], card) if again else None
    ready = {"shows": msg["ready"], "entities": msg["entities"]} if "ready" in msg and not card else None
    wish, language = msg["wish"], msg["language"]
    # A device the person connected by hand and does not share with the AI goes to it under another id and name.
    mine = list((card or {}).get("by_hand", []))
    secret = [e for e in mine if not async_should_expose(hass, ASSISTANT, e)]
    alias = {e: (f"{split_entity_id(e)[0]}.own_device_{i + 1}", f"Own device {i + 1}") for i, e in enumerate(secret)}

    def hidden(value: Any) -> Any:
        for e, (other, name) in alias.items():
            value = reworded(renamed(value, e, other), _name(hass, e), name)
        return value

    def shown(value: Any) -> Any:
        for e, (other, name) in alias.items():
            value = reworded(renamed(value, other, e), name, _name(hass, e))
        return value

    for turn in ("drawing", "correcting"):
        said({"step": "correcting" if faults else turn})
        # What is shared is read at each turn: it is what the AI is sent, and the only thing it may use.
        allowed = {s.entity_id for s in shared(hass)}
        answer: dict[str, Any] | None = None
        try:
            sent = hidden({k: v for k, v in card.items() if k != "by_hand"}) if card else None
            wrong = [hidden({"text": f})["text"] for f in faults] if faults else None
            asked = prompt(guide, hass, wish, msg["width"], language, sent, wrong, ready)
            answer = await _ask(hass, agent, asked, context)
            if "cannot" in answer:
                raise Failed("ai_cannot", said=str(answer["cannot"])[:300])
            answer = shown({k: v for k, v in whole(answer).items() if k != "by_hand"})
            answer |= {"by_hand": mine} if mine else {}
            said({"step": "checking"})
            build(hass, answer, allowed | set(mine))
            break
        except Faults as err:
            _LOGGER.debug("a drawn screen has faults: %s", err)
            if faults:
                raise Failed("ai_poor") from err
            # An answer that is no whole object is not sent back: only what is wrong with it.
            faults, card = _untold(err.faults, answer, secret), answer if _whole(answer) else card
    draft_id = await drafts.async_put(msg.get("draft"), wish, answer, again)
    said(
        {
            "made": made(hass, draft_id, answer, wish)
            | {"seconds": round(time.monotonic() - began), "mended": bool(faults)}
        }
    )


def _whole(answer: dict[str, Any] | None) -> bool:
    try:
        return bool(answer) and bool(whole(answer))
    except Faults:
        return False


def made(hass: HomeAssistant, draft_id: str, answer: dict[str, Any], wish: str) -> dict[str, Any]:
    return {
        "screen": draft_id,
        "title": title_of(answer),
        "note": str(answer.get("note") or "")[:300],
        "rows": SIZES.get(answer.get("size"), SIZES["medium"]),
        "uses": uses(hass, answer),
        "unshared": unshared(hass, wish),
    }


# --- the commands -------------------------------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/draft/agents"})
@websocket_api.require_admin
@callback
def ws_agents(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], agents(hass))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/draft/make",
        vol.Required("wish"): WISH,
        vol.Required("width"): vol.All(int, vol.Range(min=200, max=2400)),
        vol.Optional("language", default="en"): vol.Match(r"^[A-Za-z-]{2,12}$"),
        vol.Optional("agent"): str,
        vol.Exclusive("draft", "from"): vol.Match(r"^d[0-9a-f]{16}$"),
        vol.Exclusive("ready", "from"): vol.All(str, vol.Length(max=20)),
        vol.Optional("entities", default=list): vol.All([str], vol.Length(max=12)),
        vol.Optional("faults"): vol.All([FAULT], vol.Length(min=1, max=12)),
    }
)
@websocket_api.require_admin
@callback
def ws_make(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Draw a wish: events `{step}`, then `{made}` or `{failed}`. Unsubscribing stops it."""

    @callback
    def said(event: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], event))

    async def run() -> None:
        try:
            await async_make(hass, msg, connection.context(msg), said)
        except Failed as err:
            said({"failed": err.key, "with": err.placeholders})
        except Exception:
            _LOGGER.exception("a screen could not be drawn")
            said({"failed": "ai_poor", "with": {}})

    connection.send_result(msg["id"])
    task = hass.async_create_background_task(run(), "lumilang draft")
    connection.subscriptions[msg["id"]] = task.cancel


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/draft/get", vol.Required("draft"): str, vol.Optional("back", default=False): bool}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_get(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A drawn screen as the editor shows it, after one step back if asked; null for a screen made otherwise."""
    drafts, draft_id = hass.data[DRAFTS], msg["draft"]
    if msg["back"]:
        draft_id = await drafts.async_back(draft_id)
    draft = await drafts.async_get(draft_id)
    if draft is None:
        connection.send_result(msg["id"], None)
        return
    step = draft["steps"][-1]
    shown = made(hass, draft_id, step["answer"], step["wish"]) | {"back": len(draft["steps"]) > 1}
    connection.send_result(msg["id"], shown)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/draft/connect",
        vol.Required("draft"): str,
        vol.Required("old"): str,
        vol.Required("new"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_connect(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Another device in one's place: the person's own choice, so it need not be shared with the AI."""
    drafts, old, new = hass.data[DRAFTS], msg["old"], msg["new"]
    draft = await drafts.async_get(msg["draft"])
    if draft is None or hass.states.get(new) is None or split_entity_id(new)[0] != split_entity_id(old)[0]:
        connection.send_result(msg["id"], {"unfit": True})
        return
    step = draft["steps"][-1]
    parts = {k: renamed(step["answer"].get(k) or {}, old, new) for k in ("inputs", "controls")}
    was, name = _name(hass, old), _name(hass, new)
    others = tuple(_name(hass, e) for e in _entities(step["answer"]) - {old})
    before = {**step["answer"], **parts}
    answer = reworded(before, was, name, others)
    mine = [e for e in answer.get("by_hand", []) if e != old]
    try:
        build(hass, answer, {s.entity_id for s in shared(hass)} | {*mine, new})
    except Faults:
        connection.send_result(msg["id"], {"unfit": True})
        return
    answer["by_hand"] = [*mine, new]
    draft_id = await drafts.async_put(msg["draft"], step["wish"], answer)
    # Words that do not name the device are not found: the person is asked to read them.
    unnamed = was if answer["root"] == before["root"] and was != name else None
    connection.send_result(msg["id"], made(hass, draft_id, answer, step["wish"]) | {"back": True, "words_for": unnamed})


@callback
def async_setup(hass: HomeAssistant) -> None:
    drafts = hass.data[DRAFTS] = Drafts(hass)
    for command in (ws_agents, ws_make, ws_get, ws_connect):
        websocket_api.async_register_command(hass, command)

    @callback
    def saved(event: Event) -> None:
        hass.async_create_task(drafts.async_keep())

    hass.bus.async_listen("lovelace_updated", saved)
    async_track_time_interval(hass, drafts.async_keep, timedelta(days=1), cancel_on_shutdown=True)
