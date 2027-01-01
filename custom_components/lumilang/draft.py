"""A screen from a sentence (HA-117): the person's own AI, asked over Home Assistant's AI Task, draws it.

Nothing leaves before the person asks, and then only what Assist may see already goes to the AI they chose. The AI is
given no tools and what it answers is not trusted: it names entities it was sent and actions from the table below, and
this module writes every binding and every action itself. The answer is a draft; a dashboard saved with it keeps it.
"""  # @req HA-117

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterator
import contextlib
from contextvars import ContextVar
from datetime import timedelta
import inspect
import json
import logging
import math
from pathlib import Path
import re
import secrets
import time
from typing import Any, NamedTuple

from homeassistant.components import websocket_api
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import Event, HomeAssistant, State, callback, split_entity_id
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.helpers.translation import async_translate_state
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import (
    ai_limits,
    assistant_document,
    draft_camera,
    draft_icons,
    draft_look,
    draft_missing,
    draft_read,
    draft_refused,
    photos,
    pictures,
    vector_icons,
)
from .ai import SETTINGS
from .const import CONF_AI_ALL, DOMAIN
from .designs import DESIGNS, pages_of, renamed
from .display import Display
from .instructions import request_of, without_stamp
from .lumilang import NODE_TYPES, LumiLangError, count_nodes, emit_verbs, state_keys
from .outlines import async_outlines
from .spec import HEADERS, PICKED, SPEC_SCHEMA, Grid, SpecError, _ink, _shown, drawn_size
from .talks import TALKS
from .theme import TINT_OPACITY

_LOGGER = logging.getLogger(__name__)

AI_TASK = "ai_task"
ASSISTANT = "conversation"
FULL, MOST = 60, 400  # entities sent with their attributes, and by name only
OFFERED = 300  # devices the editor's AI is told of, the nearest to the wish first
STEPS_BACK = 20
KEPT_DAYS = 7  # a draft no dashboard names
NODES = 300
TEXT_MOST, ANSWER_MOST = 2_000, 200_000  # characters in one text, and in a whole answer
TITLE_MOST = 32  # characters of a screen's name in a list: 2 to 4 words
ROWS_MOST = 12  # of Home Assistant's, for a card of whole devices
DEEP = 40  # objects and lists in each other; a drawing needs about 12
ANSWER_S = 240  # seconds a card waits for the AI; docs/ai.md names it  @req HA-232
NAME = re.compile(r"[a-z][a-z0-9_]{0,31}")
FIELD = re.compile(r"[A-Za-z_][\w-]{0,40}(\.[A-Za-z_][\w-]{0,40}){0,3}")
WORD = re.compile(r"\w{3,}")
SIZES = {"small": 2, "medium": 4, "large": 6}
UNKNOWN = "–"
SLIDER_PX, CORNER_PX = 42, 12  # Home Assistant's own feature row
# The glass a page is drawn for: the panel's own size, and what the editor sends of it.  @req HA-257
GLASS = {
    vol.Required("w"): vol.All(int, vol.Range(min=120, max=2400)),
    vol.Required("h"): vol.All(int, vol.Range(min=120, max=2400)),
    vol.Required("dpi"): vol.All(int, vol.Range(min=60, max=500)),
    vol.Optional("shape", default="rect"): vol.In(("rect", "round")),
    vol.Optional("header"): vol.In(HEADERS),  # the design's header takes room from every page of it
}
# A drawing that moves a machine while it works wrecks the work: a key that presses such a device is drawn locked.
TOUCH_MM = 6.5  # a pressed thing's floor on every panel: UI-1 / TOUCH.md rule 1 and the checker's min_target_mm
WORKING = frozenset({"printing", "running", "cleaning", "returning", "opening", "closing", "moving", "homing"})
STATUS = re.compile(r"status|state|stage|phase|job", re.I)
STAYS_LIVE = re.compile(r"stop|pause|resume|continue|cancel|abort|emergency|light|lamp|speed|fan", re.I)
PERCENT_OF = re.compile(r"\{([^{}]+)\}\s*%")  # a share written with its % outside the braces
PAIR_FN = re.compile(r"\b(max|min)\s*\(")  # the language's max and min take two values
PIPE = re.compile(r"(?<!\|)\|(?!\|)")  # a filter; `||` is the language's own or
RAW_TEXT = re.compile(r"""\{\{|\{%|\bstates\s*\(\s*['"]""")  # a states('x') call; "United states (US)" is a text
LOOK = re.compile(r"color|font|opacity|letter-spacing|(background|border|gradient|shadow|fill|stroke|arc)-[a-z-]+")
GLYPHS = str.maketrans({"\u2212": "\u2013", "\u2026": "...", "\u202f": " ", "\u00a0": " "})  # what the faces lack
FILLS = ("accent", "light", "heat", "cool", "water", "shade", "ok", "warn", "danger")
PAINTS = frozenset({*FILLS, "fg", "muted", "outline", "grass", "surface-1", "surface-2", "surface-3", "bg"})
PAINTS |= {"on-accent", "accent-container", "on-accent-container"}
MILLIMETRES = re.compile(r"(\d{1,3}(?:\.\d+)?)mm")
HEX = re.compile(r"#[0-9a-fA-F]{6}")
# Percentages an entity reports in another scale.
PERCENT = {
    (
        "light",
        "brightness_pct",
    ): "{{% if is_state('{e}', 'on') %}}{{{{ ((state_attr('{e}', 'brightness') or 255) / 2.55) "
    "| round | int }}}}{{% else %}}0{{% endif %}}",
    ("media_player", "volume_pct"): "{{{{ ((state_attr('{e}', 'volume_level') or 0) * 100) | round | int }}}}",
}
# A whole device as the ready cards show it, in a drawing that came from one: per size its tile's and what that can do.
_ON_OFF = {"half": ("1x1", ("toggle",)), "main": ("2x1", ("toggle",))}
_READS = {"half": ("1x1", ()), "main": ("2x1", ())}
_SHUTTER, _PLAYER = ("open", "close", "stop"), ("play_pause", "next", "previous")
_WARM = ("set_temperature", "set_temperature_low", "set_temperature_high")
DEVICE: dict[str, dict[str, tuple[str, tuple[str, ...]]]] = {
    "light": {"half": ("1x1", ("toggle",)), "main": ("2x1", ("toggle", "set_brightness"))},
    "cover": {"main": ("2x1", _SHUTTER), "full": ("2x2", (*_SHUTTER, "set_position"))},
    "climate": {"main": ("2x1", _WARM), "full": ("2x2", (*_WARM, "set_mode"))},
    "media_player": {"main": ("2x1", _PLAYER), "full": ("2x2", (*_PLAYER, "set_volume"))},
    **dict.fromkeys(("switch", "input_boolean"), _ON_OFF),
    **dict.fromkeys(("sensor", "binary_sensor"), _READS),
}
DEVICE_SIZES = ("half", "main", "full")
DEVICE_GUIDE = """# Whole devices in this card
A node {"type":"device","entity":"light.x","size":"main"} is a device as the person sees it now: its symbol, its name \
(a tap on it opens the details), its state and its ordinary controls, all drawn and bound for you. `size` "half" is \
half as wide with the name and a switch, two beside each other (lights, switches, sensors); "main" has the ordinary \
controls; "full" adds a blind's position, a thermostat's modes, a player's volume. For light, cover, climate, \
media_player, switch, input_boolean, sensor and binary_sensor.
Keep every device node the wish does not speak of exactly as it is, in its place; add, leave out, move or resize \
whole nodes for the rest ("with the bedroom lamp" is one more device node). A device node stands directly in the \
root's `children`, the root is a "col". What the wish adds beside them (a key that turns all off, a line of \
text) is drawn with the ordinary nodes, directly in the root too, before, between or after them. Draw one of \
these devices yourself only if the wish asks for a control or a look its node does not have, and then only that \
one. Leave out `size` of the card. If the wish asks for a card about something else altogether, draw that one \
without device nodes."""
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
        within: tuple[str | None, str | None] = (None, None),
        beside: dict[str, str] | None = None,
    ) -> None:
        self.domains, self.service, self.field, self.now = domains, service, field, now
        self.bounds, self.scale, self.choices, self.needs = bounds, scale, choices, needs or {}
        # The bounds as they are at the press, where a reading moves them, and what the service wants sent as well.
        self.within, self.beside = within, beside or {}


_BRIGHT = "((state_attr('{e}', 'brightness') or 0) / 2.55)"
_LOW, _HIGH = "state_attr('{e}', 'target_temp_low')", "state_attr('{e}', 'target_temp_high')"
DO: dict[str, Do] = {
    "toggle": Do(SWITCHED, "toggle"),
    "turn_on": Do(SWITCHED, "turn_on"),
    "turn_off": Do(SWITCHED, "turn_off"),
    "set_brightness": Do(("light",), "turn_on", "brightness_pct", _BRIGHT),
    # What opens the home, unlocks or disarms asks at every use, whatever draws it (asking.py, HA-103, HA-174).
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
    # A thermostat that keeps a range: Home Assistant takes both ends in one call.
    "set_temperature_low": Do(
        ("climate",),
        "set_temperature",
        "target_temp_low",
        _LOW,
        bounds=("min_temp", "max_temp"),
        needs={"climate": 2},
        within=(None, _HIGH),
        beside={"target_temp_high": _HIGH},
    ),
    "set_temperature_high": Do(
        ("climate",),
        "set_temperature",
        "target_temp_high",
        _HIGH,
        bounds=("min_temp", "max_temp"),
        needs={"climate": 2},
        within=(_LOW, None),
        beside={"target_temp_low": _LOW},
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
    "unlatch": Do(("lock",), "open", needs={"lock": 1}),
    "disarm": Do(("alarm_control_panel",), "alarm_disarm"),
    "arm_home": Do(("alarm_control_panel",), "alarm_arm_home", needs={"alarm_control_panel": 1}),
    "arm_away": Do(("alarm_control_panel",), "alarm_arm_away", needs={"alarm_control_panel": 2}),
    "arm_night": Do(("alarm_control_panel",), "alarm_arm_night", needs={"alarm_control_panel": 4}),
}

DRAFTS: HassKey[Drafts] = HassKey(f"{DOMAIN}_drafts")
# What the page found in a drawing: a sentence, and the drawn texts its [0], [1] stand for (`told`).
FAULT = {
    vol.Required("say"): vol.All(str, vol.Length(max=300)),
    vol.Optional("texts", default=list): vol.All([vol.All(str, vol.Length(max=400))], vol.Length(max=2)),
}
WISH = vol.All(str, vol.Strip, vol.Length(min=2, max=1000))
DRAFT_ID = vol.Match(r"^d[0-9a-f]{16}$")  # what Drafts._new makes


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


class NoDesign(Faults):
    """The answer is empty or plain words: nothing in it could be mended."""


# --- what the AI is sent ------------------------------------------------------------------


def shared(hass: HomeAssistant) -> list[State]:
    """What Assist may see: the only entities an AI is told of or a drawn card may use."""
    return [s for s in hass.states.async_all() if async_should_expose(hass, ASSISTANT, s.entity_id)]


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


def _nearest(hass: HomeAssistant, wish: str, used: set[str]) -> list[tuple[State, str | None]]:
    """What is shared, the entities nearest to the wish first (those a card already uses before the rest)."""
    words = {w.lower() for w in WORD.findall(wish)}
    rows = []
    for s in shared(hass):
        room = draft_missing.room_of(hass, s.entity_id)
        named = " ".join((s.name, room or "", s.entity_id, str(s.attributes.get("device_class", "")))).lower()
        rows.append((s.entity_id not in used, -sum(w in named for w in words), s.entity_id, s, room))
    rows.sort(key=lambda r: r[:3])
    return [(s, room) for *_order, s, room in rows]


def offered(hass: HomeAssistant, wish: str) -> list[dict[str, Any]]:
    """The devices the person shares with the assistant, as the editor's AI reads them (id, name, room, state, unit).

    @req HA-210
    """
    out = []
    for s, room in _nearest(hass, wish, set())[:OFFERED]:
        row: dict[str, Any] = {"entity": s.entity_id, "name": s.name[:80], "state": s.state[:40]}
        if room:
            row["room"] = room[:60]
        if unit := s.attributes.get("unit_of_measurement"):
            row["unit"] = str(unit)[:12]
        out.append(row)
    return out


def home(hass: HomeAssistant, wish: str, used: set[str]) -> dict[str, Any]:
    """The house as the AI reads it: the entities nearest to the wish in full, the others by name."""
    full, brief = [], []
    for s, room in _nearest(hass, wish, used)[:MOST]:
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


def glass_room(glass: dict[str, Any]) -> dict[str, Any]:
    """What a page's drawing has of the glass: the area inside the panel's own edge and dots band, in px and mm, and
    what 6.5, 9, 10 mm are in px there. The same Grid as the panel lays its screens out with."""
    display = Display(glass["w"], glass["h"], glass["dpi"], glass.get("shape", "rect"))
    grid = Grid.for_display(display, glass.get("header") or HEADERS[0]).focused()
    mm_w, mm_h = grid.width(grid.columns), grid.room_mm
    px = lambda mm: math.ceil(mm * glass["dpi"] / 25.4 - 1e-6)  # noqa: E731  a touch size is never a pixel short
    area = lambda mm: math.floor(mm * glass["dpi"] / 25.4 + 1e-6)  # noqa: E731  the room never a pixel over
    return {
        "w": area(mm_w), "h": area(mm_h), "mm_w": round(mm_w, 1), "mm_h": round(mm_h, 1), "dpi": glass["dpi"],
        "round": glass.get("shape") == "round", "touch": {mm: px(mm) for mm in (TOUCH_MM, 9, 10)},
    }  # fmt: skip


def overflow(root: Any, glass: dict[str, Any]) -> int:
    """The px by which a page's drawing is taller than its glass (the sizes it fixes, its gaps and its text lines); 0
    where it fits. A page that is taller scrolls, and a drawing is made to be seen whole.  @req HA-257"""
    if not isinstance(root, dict):
        return 0
    return max(0, math.ceil(drawn_size(root, glass["dpi"])[1] - glass_room(glass)["h"]))


def spec_overflow(spec: dict[str, Any], glass: dict[str, Any]) -> int:
    """`overflow` of the one drawing a built page holds."""
    try:
        return overflow(spec["pages"][0]["tiles"][0]["node"], glass)
    except (KeyError, IndexError, TypeError):
        return 0


def tightened(answer: dict[str, Any], over: int) -> dict[str, Any] | None:
    """`answer` with the few px it is too tall taken from its column's own gaps and edge, at most a quarter of each: a
    drawing a pixel too tall is not worth a second request, and not a page that scrolls. None where that is not
    enough.  @req HA-257"""
    root = answer.get("root")
    if not isinstance(root, dict) or root.get("type") != "col":
        return None
    root = draft_read.sized(root)
    gap, pad = (int(_px(root, k)) for k in ("gap", "padding"))
    between = max(0, len(_shown(root)) - 1)
    for cut in range(1, max(gap, pad) // 4 + 1):
        less = {"gap": min(cut, gap // 4), "padding": min(cut, pad // 4)}
        if less["gap"] * between + less["padding"] * 2 >= over:
            return {**answer, "root": {**root, **{k: int(root[k]) - v for k, v in less.items() if v}}}
    return None


def less_high(answer: dict[str, Any], over: int, glass: dict[str, Any]) -> dict[str, Any] | None:
    """`answer` with its highest picture less high by what the drawing is too tall, as long as most of it stays; no
    second request is needed for that. None where that is not enough.  @req HA-257"""
    root = draft_read.smaller_picture(answer.get("root"), over, glass_room(glass)["dpi"])
    return None if root is None else {**answer, "root": root}


def fit_fault(over: int, glass: dict[str, Any]) -> str:
    """What the AI is told of a drawing that is too tall, in the form of its other faults."""
    return (
        f"root: the drawing is {over} px taller than the glass ({glass_room(glass)['h']} px high); nothing scrolls. "
        "Make it fit: fewer parts, smaller heights and gaps, shorter words"
    )


def _glass_text(glass: dict[str, Any], language: str) -> str:
    room = glass_room(glass)
    t = room["touch"]
    shape = (
        " The glass is round: this is the square inside the circle, so nothing is cut at its corners."
        if room["round"]
        else ""
    )
    return (
        f"The drawing area is {room['w']} x {room['h']} px ({room['mm_w']} x {room['mm_h']} mm) at {room['dpi']} dpi "
        f"(1 mm = {room['dpi'] / 25.4:.1f} px). `root` is that area: x runs 0 to {room['w'] - 1}, y 0 to "
        f"{room['h'] - 1}, and the drawing fills it.{shape} Touch: {TOUCH_MM} mm = {t[TOUCH_MM]} px, 9 mm = {t[9]} px, "
        f"10 mm = {t[10]} px. Words on it are in the language `{language}`."
    )


def prompt(
    guide: str,
    hass: HomeAssistant,
    wish: str,
    width: int,
    language: str,
    card: dict[str, Any] | None = None,
    faults: list[str] | None = None,
    glass: dict[str, Any] | None = None,
    start: str = "",
    shots: int = 0,
) -> str:
    used = _entities(card) if card else set()
    size = (
        _glass_text(glass, language)
        if glass
        else f"The card is {width} px wide. Words on it are in the language `{language}`."
    )
    parts = [guide, draft_missing.RULE, f"# This request\n{size}"]
    if any(s.domain == "camera" for s in shared(hass)):
        parts.append(draft_camera.RULE)
    parts.append(_data("home", home(hass, wish, used)))
    if card:
        if devices(card):
            parts.append(DEVICE_GUIDE)
        parts.append(_data("card", card))
    if faults:
        parts.append(_data("faults", faults))
        whose = "The card above was your answer and has" if card else "Your answer had"
        parts.append(f"{whose} these faults. Answer with the whole object, mended.")
    if shots:
        parts.append(photos.rule(shots, language))
    parts.append(f"The person's wish: {json.dumps(wish, ensure_ascii=False)}")
    if start and not card and not faults:  # a new page; a change or a mending keeps the design there is
        parts.append(start)
    return "\n\n".join(parts)


# --- what it answers ----------------------------------------------------------------------


def answer_of(text: Any, wants: tuple[str, ...] = ("root", "cannot")) -> dict[str, Any]:
    """The one JSON object in an AI's answer that has one of the keys `wants`: a screen, or what a look answers."""
    if isinstance(text, dict):
        return text
    text = str(text)
    if len(text) > ANSWER_MOST:
        raise Faults([f"the answer is longer than {ANSWER_MOST} characters"])
    at, broken = text.find("{"), None
    while at >= 0:
        try:
            found, _end = draft_read.object_at(text, at)
        except json.JSONDecodeError as err:
            broken = broken or err  # the outermost object's: where its JSON goes wrong
            at = text.find("{", at + 1)
            continue
        except RecursionError:
            break
        if isinstance(found, dict) and any(k in found for k in wants):
            return found
        at = text.find("{", at + 1)
    if "{" not in text:
        raise NoDesign([f"the answer is not one whole JSON object with `{wants[0]}`"])
    where = f": {broken.msg} after {broken.doc[max(0, broken.pos - 40) : broken.pos]!r}" if broken else ""
    raise Faults([f"the answer is not one whole JSON object with `{wants[0]}`{where}"])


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
        if isinstance(node, str) and len(node) > TEXT_MOST:
            raise Faults([f"a text in the answer is longer than {TEXT_MOST} characters"])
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
    faults += [
        f'a device: write {{"type": "device", "entity": …, "size": one of {", ".join(DEVICE_SIZES)}}}'
        for d in devices(answer)
        if not isinstance(d.get("entity"), str) or d.get("size") not in DEVICE_SIZES
    ][:1]
    if not isinstance(answer.get("size", ""), str):
        faults.append("size: small, medium or large")
    if "root" in answer:
        faults += _unknown_nodes(answer["root"], "root")[:1]
    if faults:
        raise Faults(faults[:12])
    return answer


def _unknown_nodes(node: Any, path: str) -> list[str]:
    """Where the tree holds something that is no object of a known `type`, or `children` that is no list: the renderer
    refuses such a document, so the check does, for a first drawing and for a patch alike.  @req HA-257"""
    if not isinstance(node, dict) or node.get("type") not in (*NODE_TYPES, "device"):
        return [f"{path}: a node is an object whose `type` is one of {', '.join(sorted(NODE_TYPES))}, device"]
    kids = node.get("children")
    if node.get("type") == "shapes" or kids is None:  # a shape's children are the renderer's to judge
        return []
    if not isinstance(kids, list):
        return [f"{path}/children: a list of nodes"]
    for n, kid in enumerate(kids):
        if found := _unknown_nodes(kid, f"{path}/children/{n}"):
            return found
    return []


def _names_entities(value: Any) -> bool:
    return bool(value) and all(isinstance(e, str) for e in _listed(value))


def devices(answer: dict[str, Any]) -> list[dict[str, Any]]:
    """The whole devices of a drawing: they stand directly in its root, where the grid gives each its rows."""
    root = answer.get("root")
    kids = root.get("children") if isinstance(root, dict) else None
    return [k for k in kids if isinstance(k, dict) and k.get("type") == "device"] if isinstance(kids, list) else []


def _entities(answer: dict[str, Any]) -> set[str]:
    controls = [c for v in (answer.get("controls") or {}).values() for c in _listed(v)]
    parts = [*(answer.get("inputs") or {}).values(), *controls, *devices(answer)]
    named = [e for x in parts for e in _listed(x.get("entity"))]
    return {e for e in named if isinstance(e, str)}


DRAWN: ContextVar[frozenset[str]] = ContextVar("lumilang_drawn", default=frozenset())  # _async_symbols


def acts(answer: dict[str, Any]) -> set[tuple[str, str]]:
    """What a drawing acts on: (entity, verb) of its controls, and (entity, "device") of its whole devices."""
    controls = [c for v in (answer.get("controls") or {}).values() for c in _listed(v) if isinstance(c, dict)]
    does = {(e, str(c.get("do"))) for c in controls for e in _listed(c.get("entity")) if isinstance(e, str)}
    return does | {(e, "device") for d in devices(answer) for e in _listed(d.get("entity")) if isinstance(e, str)}


def _wants_code(state: State, do: str) -> bool:
    """Whether this alarm wants a code for it. No drawing holds or asks for one: the alarm's own tile has the keypad."""
    if state.domain != "alarm_control_panel" or state.attributes.get("code_format") is None:
        return False
    return do == "disarm" or bool(state.attributes.get("code_arm_required", True))


def _can(state: State, do: str) -> bool:
    """Whether this action exists for this entity, with what it supports."""
    d = DO[do]
    if state.domain not in d.domains or _wants_code(state, do):
        return False
    need = d.needs.get(state.domain, 0)
    if need and not int(state.attributes.get("supported_features") or 0) & need:
        return False
    if do == "set_brightness":
        return bool(set(state.attributes.get("supported_color_modes") or []) - {"onoff", "unknown"})
    return not d.choices or bool(state.attributes.get(d.choices))


MOMENT = re.compile(r"\d{4}-\d\d-\d\d([T ]\d\d:\d\d.*)?")
CLOCK = re.compile(r"\d\d:\d\d:\d\d")
LASTS = re.compile(r"duration|time_to_|remaining|elapsed|left|runtime|uptime|countdown|position", re.I)
# "cook_time", "total_time": how long; "end_time", "wake_up_time": when. A time of day cut from a length would be false.
A_TIME = re.compile(r"_time(_|$)", re.I)
WHEN = re.compile(
    r"(^|[._])(start|end|begin|finish|next|last|wake|up|alarm|due|arrival|departure|open|opening|close|closing"
    r"|sunrise|sunset|set|rise|bed|local|current|now)(ed|s)?_time"
    r"|(^|[._])(next|last|scheduled|planned|pickup|delivery|reminder)_(\w+_)?time",
    re.I,
)
END = re.compile(r"(?<![a-z])end(?=s?(?![a-z]))")
WORDS = "state_words"  # the state as Home Assistant says it, in the home's language: "Partly cloudy"


def _lasts(state: State, attribute: str | None) -> bool:
    """Whether a value written hh:mm:ss is how long something takes and not a time of day: its seconds count."""
    long = lambda name: bool(LASTS.search(name) or (A_TIME.search(name) and not WHEN.search(name)))  # noqa: E731
    if attribute:
        return long(attribute)
    if state.domain in ("input_datetime", "time"):
        return False
    held = state.attributes
    return (
        state.domain == "timer"
        or held.get("device_class") == "duration"
        or bool(held.get("unit_of_measurement"))  # a time of day has none
        or long(state.entity_id)
    )


def _start_of(state: State, attribute: str, inputs: Any) -> str | None:
    """The attribute that holds the start of what ends at `attribute`, where the drawing reads that start too."""
    start = END.sub("start", attribute, count=1)
    if start == attribute or start not in state.attributes:
        return None
    read = inputs.values() if isinstance(inputs, dict) else ()
    mine = {"entity": state.entity_id, "attribute": start}
    return start if any(isinstance(i, dict) and mine.items() <= i.items() for i in read) else None


def _moment(
    hass: HomeAssistant, value: str, now: Any, timed: bool = False, lasts: bool = False, start: str | None = None
) -> dict[str, Any] | None:
    """The binding of a value that is a moment (`now`), as a person says it: "13:30", with the day before it when it is
    not today ("30 Dec 13:30") nor the day of its `start`, which has said it; a whole day without a time; None for any
    other value, and for one that `lasts`.  @req HA-270"""
    if CLOCK.fullmatch(str(now)):
        if lasts:
            return None
        return {"template": f"{{% set v = {value} | string %}}{{{{ v[:5] if v[2:3] == ':' else '{UNKNOWN}' }}}}"}
    if not timed and not MOMENT.fullmatch(str(now)):
        return None
    day = "t.day ~ ' ' ~ t.strftime('%b')" if hass.config.language.startswith("en") else "t.day ~ '.' ~ t.month ~ '.'"
    said = "t.date() == now().date()"
    begun = ""
    if start:
        begun = f"{{% set s = as_datetime({start} | string, none) %}}"
        said += " or (s is not none and as_local(s).date() == t.date())"
    today = f"'' if {said} else {day} ~ ' '"
    return {
        "template": f"{{% set v = {value} | string %}}{{% set t = as_datetime(v, none) %}}{begun}"
        f"{{% if t is none %}}{UNKNOWN}{{% elif v | length < 11 %}}{{{{ {day} }}}}"
        f"{{% else %}}{{% set t = as_local(t) %}}{{{{ ({today}) ~ t.strftime('%H:%M') }}}}{{% endif %}}"
    }


def _input(
    hass: HomeAssistant, name: str, spec: Any, allowed: set[str], inputs: Any = None, is_image: bool = False
) -> dict[str, Any]:
    """The binding of one input, written here from what the answer names; `inputs` are those its drawing shows,
    `is_image`: an image shows this one."""
    if not isinstance(spec, dict) or not isinstance(spec.get("entity"), str):
        raise Faults([f'inputs.{name}: write {{"entity": …}}'])
    e, attribute = spec["entity"], spec.get("attribute")
    if e not in allowed or (state := hass.states.get(e)) is None:
        raise Faults([f"inputs.{name}: there is no entity {str(e)[:80]} in the data"])
    if camera := draft_camera.binding(state, attribute, is_image):
        return camera
    if attribute is None or attribute == "state":
        timed = state.attributes.get("device_class") == "timestamp"
        moment = _moment(hass, f"states('{e}')", state.state, timed, _lasts(state, None))
        return moment or {"entity_id": e, "default": UNKNOWN}
    if attribute == WORDS and WORDS not in state.attributes:
        return {"template": f"{{{{ state_translated('{e}') if has_value('{e}') else '{UNKNOWN}' }}}}"}
    if not isinstance(attribute, str):
        raise Faults([f"inputs.{name}: `attribute` is one name"])
    if template := PERCENT.get((state.domain, attribute)):
        return {"template": template.format(e=e)}
    if attribute == "icon" and attribute not in state.attributes:
        return {"entity_id": e, "attribute": attribute, "default": ""}  # it wears Home Assistant's: draft_icons.py
    if not FIELD.fullmatch(attribute) or attribute not in state.attributes:
        raise Faults([f"inputs.{name}: {e} has no attribute {str(attribute)[:60]}"])
    if attribute in ("entity_picture", "access_token"):
        raise Faults([f"inputs.{name}: {attribute} cannot be shown"])
    if not isinstance(now := state.attributes[attribute], (list, tuple)):
        start = _start_of(state, attribute, inputs)
        begun = f"state_attr('{e}', '{start}')" if start else None
        if moment := _moment(
            hass, f"state_attr('{e}', '{attribute}')", now, lasts=_lasts(state, attribute), start=begun
        ):
            return moment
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
        if state.domain in d.domains and _wants_code(state, do):
            raise Faults(
                [f"{where}: {e} wants a code and a drawn screen has none: show its state only, say so in `note`"]
            )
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
    e = first.entity_id
    now = f"({(d.now or '0').format(e=e)}) | float({float(lo)})"
    value = (
        str(float(to)) if to is not None else f"({now}) + ({float(by)})" if by is not None else f"value | float({now})"
    )
    least, most = (
        f"(({way.format(e=e)}) | float({float(end)}))" if way else str(float(end))
        for way, end in zip(d.within, (lo, hi), strict=True)
    )
    value = f"[[({value}), {least}] | max, {most}] | min"
    data = {d.field: f"{{{{ ({value}){f' / {d.scale}' if d.scale != 1 else ''} }}}}"}
    data |= {
        name: f"{{{{ ({way.format(e=e)}) | float({float(hi if way == _HIGH else lo)}) }}}}"
        for name, way in d.beside.items()
    }
    step = {**step, "data": data}
    if not d.beside and (by is None or not d.now or "state_attr" not in d.now or "or 0" in d.now):
        return step
    # A step from a value the device does not have now would be a step from a made-up one.
    return {
        "if": [{"condition": "template", "value_template": f"{{{{ ({d.now.format(e=e)}) is not none }}}}"}],
        "then": [step],
    }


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


class Reads(NamedTuple):
    """What the nodes of a drawing have to know of its sliders' inputs."""

    shut: frozenset[str]  # a blind's position: filled as it closes
    steps: dict[str, float]  # an input a slider moves, and by what: a finger leaves it between two steps
    slider: int = SLIDER_PX  # a slider's height: TOUCH_MM of the glass a page is drawn for
    mm: float = 0  # px, on a page's glass
    faces: bool = False  # a page keeps the large faces, which the panel draws; a card turns them into the title's


def _steps(node: Any) -> dict[str, float]:
    out: dict[str, float] = {}
    for part in _pressed(node):
        if part.get("type") == "slider":
            key, _lo, _hi, step = _bound(part)
            out[key] = step
    return out


def _whole_steps(text: str, steps: dict[str, float]) -> str:
    """A text that shows a slider's value shows it in the slider's steps, also while a finger moves it. A value not
    known stays a dash, which is no number to round; a text near the engine's limit of choices is left as it is."""
    for key, step in steps.items():
        if text.count("?") > 3 or len(re.findall(r"[=!<>]=|[<>]", text)) > 6:
            return text
        near = f"round({key})" if float(step).is_integer() else f"fixed({key}, 1)"
        said = f"({key}=='{UNKNOWN}'?'{UNKNOWN}':{near})"
        text = re.sub(rf"(?<=[{{?:])(\s*){key}(?=\s*[}}:])", lambda m, said=said: m[1] + said, text)
    return text


SIDE_PX = 7  # a tile's own edge: what is drawn between devices lines up with their controls
GRIP = {"type": "box", "width": 5, "height": 22, "border-radius": 2, "background-color": "surface-1"}


def _paint(value: Any) -> str | None:
    """The colour an answer names for a filling or its track: a token, a hex, or an expression that picks among those;
    None where it names none the panel paints."""
    good = lambda c: c in PAINTS or bool(HEX.fullmatch(c))  # noqa: E731
    if not isinstance(value, str):
        return None
    if value.startswith("{"):
        picked = [c for compared, c in PICKED.findall(value) if not compared]
        return value if picked and all(map(good, picked)) else None
    return value if good(value) else None


def _slider(node: dict[str, Any], reads: Reads) -> dict[str, Any]:
    """A slider as Home Assistant draws one and the ready cards do: a wide track, filled from the left up to its grip.
    A blind's position (`shut`) is filled as far as the blind covers the window.

    It wears the colour the answer names for it, a hex too, and the theme's accent only where it names none: the
    language's own slider wears the engine's accent colour, which is not the page's.  @req HA-270"""
    key, lo, hi, step = _bound(node)
    on = node.get("on") if isinstance(node.get("on"), dict) else {}
    closes = key in reads.shut
    given = {**(node["style"] if isinstance(node.get("style"), dict) else {}), **node}
    colour = _paint(given.get("color")) or "accent"
    own = colour not in FILLS
    grip = {**GRIP, "background-color": (own and _ink({"background-color": colour})) or GRIP["background-color"]}
    # The track is the filling's colour, pale, not a key's grey: beside one it would look like another key.
    rail: dict[str, Any] = (
        {"background-color": colour, "background-opacity": TINT_OPACITY}
        if own
        else {"background-color": f"{colour}_tint"}
    )
    if under := _paint(given.get("background-color")):
        rail = {"background-color": under}
    share = f"({hi} - {key})" if closes else f"({key} - ({lo}))"
    least = f"{{{key} >= {hi}}}" if closes else f"{{{key} <= {lo}}}"
    track = {k: node[k] for k in ("id", "width", "at", "anchor", "hidden") if k in node}
    return {
        "type": "box",
        "id": f"{key}_slider",
        "width": "fill",
        **track,
        "height": reads.slider,
        "border-radius": CORNER_PX,
        **rail,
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
                "background-color": colour,
                "while": [{"state": least, "background-opacity": 0}],
                "children": [
                    {**grip, "while": [{"state": least, "background-color": "muted"}]},
                    {"type": "box"},
                ],
            }
        ],
    }


def _unknown_symbol(node: Any) -> bool:
    """A symbol Material Design has none of: left out, its word says it, and no address is asked for it."""
    src = node.get("src") if isinstance(node, dict) and node.get("type") == "image" else None
    if not isinstance(src, str) or not src.startswith("mdi:"):
        return False
    return not _symbol(src[4:])


def _symbol(name: str) -> bool:
    return (name := name.lower()) in DRAWN.get() or vector_icons.nearest(name) is not None


def _symbols(kid: Any) -> list[Any]:
    """A child as a list of one, a name that does not exist taken out of its picture; none where nothing is left."""
    src = kid.get("src") if isinstance(kid, dict) and kid.get("type") == "image" else None
    if _unknown_symbol(kid) or not isinstance(src, str) or "{" not in src:
        return [] if _unknown_symbol(kid) else [kid]
    left = draft_read.there_are(src, _symbol)
    return [] if left is None else [{**kid, "src": left}]


async def _async_symbols(hass: HomeAssistant, answer: dict[str, Any], allowed: set[str] | None = None) -> None:
    """Look up the symbols an answer names before it is built, which leaves out those Material Design has none of."""
    allowed = {s.entity_id for s in shared(hass)} if allowed is None else allowed
    await draft_icons.async_own_icons(hass, answer, allowed)
    names = vector_icons.names_in(draft_icons.candidates(hass, answer, allowed))
    DRAWN.set(DRAWN.get() | frozenset(await async_outlines(hass, names)))


def _hidden_too(rule: Any, when: str) -> Any:
    """What hides a part, and `when` beside it: the answer's own rule stays, alone where both are more than a value of
    the panel holds. The same again for a rule that has `when` already."""
    kept = rule
    if isinstance(rule, dict):
        rule = rule.get("expr", rule.get("$"))
    if rule is True or rule == "true":
        return True
    if not isinstance(rule, str) or rule in ("", "false"):
        return f"{{{when}}}"
    inner = rule.strip()
    inner = inner[1:-1] if inner.startswith("{") and inner.endswith("}") else inner
    if inner == when or inner.startswith(f"{when} || "):
        return kept
    both = f"{{{when} || ({inner})}}"
    return kept if re.search(r"[{}]", re.sub(r"'[^']*'", "", inner)) or draft_read.too_long({"hidden": both}) else both


def _rows_there_are(node: Any, lists: dict[str, tuple[str, Any]]) -> None:
    """A row drawn for an element a list does not have is hidden, not drawn with nothing in it; of several lists, where
    none has one. A rule of the answer cannot do it: such an element is no text, not even UNKNOWN, so no comparison with
    one is true. `lists`: how long each is, as the panel reads it, and what it is read from.  @req HA-112"""
    if isinstance(node, list):
        for v in node:
            _rows_there_are(v, lists)
    elif isinstance(node, dict):
        read = (
            [
                v["$"]
                for v in (node.get("binding") or {}).values()
                if isinstance(v, dict) and isinstance(v.get("$"), str)
            ]
            if isinstance(node.get("binding"), dict)
            else []
        )
        if node.get("type") == "repeat" and (mine := [n for n in read if n in lists]):
            index = node["as"] if isinstance(node.get("as"), str) else "i"
            long = {}  # two fields of one list are as long as each other
            for name in mine:
                long.setdefault(lists[name][1], lists[name][0])
            for kid in node.get("children") or []:
                if isinstance(kid, dict):
                    kid["hidden"] = _hidden_too(
                        kid.get("hidden"), " && ".join(f"{index} >= {n}" for n in long.values())
                    )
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


def _long(size: Any, mm: float) -> Any:
    """A length in whole px, "30mm" on this glass too; any other as it is."""
    if isinstance(size, str) and (m := MILLIMETRES.fullmatch(size)):
        return int(float(m[1]) * mm + 0.5)
    return draft_read.pixels(size)


def _arc(node: dict[str, Any], page: bool = False, mm: float = 0) -> dict[str, Any]:
    """A share of a whole as an open ring, its track in the keys' colour: the engine's own look is another. It has the
    colours the answer names; on a page of a panel, where it may be what the screen is about, its size and its course
    too.  @req HA-270"""
    key, low, high, _step = _bound(node)
    given = {**(node["style"] if isinstance(node.get("style"), dict) else {}), **node}
    fill = _paint(given.get("arc-color")) or _paint(given.get("color")) or "accent"
    track = _paint(given.get("track-color")) or "surface-2"
    size = _long(node.get("width"), mm)
    size = size if type(size) is int and 48 <= size <= (2400 if page else 200) else 120

    def number(key: str, most: int, default: int) -> int:
        v = _long(given.get(key), mm)
        return v if page and type(v) is int and 0 <= v <= most else default

    return {
        "type": "arc",
        **{k: node[k] for k in ("id", "at", "anchor", "hidden") if k in node},
        "width": size,
        "height": size,
        "value": {"$": key, "min": low, "max": high},
        "style": {
            "arc-width": number("arc-width", size // 2, 10), "arc-color": fill, "track-color": track,
            "arc-knob": False, "from": number("from", 360, 135), "to": number("to", 360, 45),
        },
    }  # fmt: skip


def _fold(expr: str) -> str:
    """`max(a, b, c)` as `max(max(a, b), c)`, likewise `min`: the language's two-value functions are called with three
    by models, and a bar whose width reads `max(solar, house, 1)` draws empty, with no word of why.  @req HA-257"""
    out, at = [], 0
    while found := PAIR_FN.search(expr, at):
        out.append(expr[at : found.start()])
        depth, end, args, begin = 1, found.end(), [], found.end()
        while end < len(expr) and depth:
            depth += (expr[end] in "([") - (expr[end] in ")]")
            if expr[end] == "," and depth == 1:
                args.append(expr[begin:end])
                begin = end + 1
            end += 1
        if depth:  # not closed: left as it is
            out.append(expr[found.start() :])
            return "".join(out)
        args = [_fold(a) for a in [*args, expr[begin : end - 1]]]
        if len(args) > 2:
            args = [a.strip() for a in args]
            folded = args[0]
            for a in args[1:]:
                folded = f"{found[1]}({folded}, {a})"
            out.append(folded)
        else:
            out.append(f"{found[1]}({','.join(args)})")
        at = end
    return "".join(out) + expr[at:]


def _folded(value: Any) -> Any:
    if isinstance(value, str):
        return re.sub(r"\{([^{}]*)\}", lambda m: "{" + _fold(m[1]) + "}", value) if PAIR_FN.search(value) else value
    if isinstance(value, dict):
        return {k: _folded(v) for k, v in value.items()}
    return [_folded(v) for v in value] if isinstance(value, list) else value


def _drawn(node: Any, reads: Reads) -> Any:
    """The answer's nodes with each slider in the house's form, and each look where a document holds it (`style`)."""
    if isinstance(node, list):
        return [_drawn(v, reads) for v in node]
    if not isinstance(node, dict):
        return node
    if isinstance(node.get("children"), list):
        node = {**node, "children": [one for k in node["children"] for one in _symbols(k)]}
    if node.get("type") == "slider":
        node = _slider(node, reads)
    elif node.get("type") == "arc":
        return _arc(node, reads.faces, reads.mm)
    if not isinstance(node.get("type"), str):
        return {k: _drawn(v, reads) for k, v in node.items()}
    given = node.get("style") if isinstance(node.get("style"), dict) else {}
    style = {**given, **{k: v for k, v in node.items() if LOOK.fullmatch(k)}}
    out = {k: _drawn(v, reads) for k, v in node.items() if k != "style" and not LOOK.fullmatch(k)}
    out, style = _folded(out), _folded(style)
    for side in (
        "width",
        "height",
    ):  # a bar that fills: "{share}%" is what a model writes for "{share*1%}", and draws nothing
        if isinstance(out.get(side), str) and (found := PERCENT_OF.fullmatch(out[side])):
            out[side] = f"{{({found[1]})*1%}}"
    if "lines" in out:
        out["max-lines"] = out.pop("lines")
    if node["type"] == "col":
        out.setdefault("align", "start")  # texts under each other share their left edge
    elif node["type"] == "label":
        text = str(out.get("text", ""))
        if RAW_TEXT.search(text) or any(PIPE.search(v) for v in re.findall(r"\{[^{}]*\}", text)):
            raise Faults(
                [f"a text of {text[:50]!r} holds a template: write a value as {{name}} of an input, nothing else"]
            )
        out["text"] = _whole_steps(text.translate(GLYPHS), reads.steps)
        if style.get("font") in ("numeral", "display") and not reads.faces:  # strangers beside Home Assistant's
            style["font"] = "title"
    _readable_when_chosen(node, out)
    return out | ({"style": style} if style else {})


def _is_device(node: Any) -> bool:
    return isinstance(node, dict) and node.get("type") == "device"


def _tiles(hass: HomeAssistant, root: dict[str, Any], allowed: set[str]) -> list[dict[str, Any] | None]:
    """A tile for each whole device in the root, None for each other node; [] for a drawing without devices."""
    kids = root.get("children") if isinstance(root.get("children"), list) else []
    if any(_is_device(n) for kid in kids for n in _nodes(kid) if n is not kid):
        raise Faults(["root: a device stands directly in the root, not inside another node"])
    if not any(map(_is_device, kids)):
        return []
    if root["type"] != "col":
        raise Faults(['root: a card with devices is a "col"'])
    out: list[dict[str, Any] | None] = []
    for kid in kids:
        if not _is_device(kid):
            if isinstance(kid, dict) and _symbols(kid):
                out.append(None)
            continue
        e = kid["entity"]
        if e not in allowed or hass.states.get(e) is None:
            raise Faults([f"root: there is no entity {e[:80]} in the data"])
        if (domain := split_entity_id(e)[0]) not in DEVICE:
            raise Faults([f"root: no device node for {domain}; draw it with the ordinary nodes"])
        out.append({"entity": e, "size": DEVICE[domain][_device_size(domain, kid["size"])][0]})
    return out


def _device_size(domain: str, size: str) -> str:
    """The size asked for, or the nearest one this kind of device is shown in."""
    has, want = DEVICE[domain], DEVICE_SIZES.index(size)
    return min(has, key=lambda s: abs(DEVICE_SIZES.index(s) - want))


def _nodes(node: Any) -> Iterator[dict[str, Any]]:
    if isinstance(node, dict):
        yield node
    for v in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
        yield from _nodes(v)


LINE = {"caption": 18, "label": 20, "body": 24, "title": 32}  # px one line takes


def _px(node: dict[str, Any], key: str, default: float = 0, most: float = 2400) -> float:
    """A number the answer gives, where it is one and within reason; it may be any JSON."""
    v = node.get(key)
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and 0 <= v <= most else default


def _high(node: Any) -> float:
    """About how high a drawn node is, in px: what Home Assistant's rows are counted from; the page measures it."""
    if not isinstance(node, dict):
        return 0
    if own := _px(node, "height"):
        return own
    kids = [k for k in node.get("children") or [] if isinstance(k, dict)]
    gap, pad, column = _px(node, "gap"), _px(node, "padding"), node.get("type") == "col"
    if node.get("type") == "label":
        style = node.get("style") if isinstance(node.get("style"), dict) else {}
        return LINE.get(str(style.get("font")), 20)
    highs = [_high(k) * (_px(k, "count", 1, NODES) if column and k.get("type") == "repeat" else 1) for k in kids]
    if column:
        return sum(highs) + gap * max(0, len(highs) - 1) + 2 * pad
    return max(highs, default=0) + 2 * pad


def _between(
    tiles: list[dict[str, Any] | None], drawn: list[dict[str, Any]], gap: int, tile: dict[str, Any]
) -> list[dict[str, Any]]:
    """The devices' tiles with what is drawn between them, each run of it one tile across the card."""
    out: list[dict[str, Any]] = []
    rest, run = iter(drawn), []
    # The document's, with every run: a later one may stand on a page of its own.
    reads = {"bindings": tile["bindings"], "actions": tile["actions"]}

    def close() -> None:
        nonlocal run
        if run:
            node = {"type": "col", "width": "fill", "height": "fill", "justify": "center", "align": "start"}
            node |= {"gap": gap, "children": run}
            rows = math.ceil((_high({**node, "height": None}) + 8) / 64)
            side = {"type": "box", "width": SIDE_PX, "height": 1}
            node = {"type": "row", "width": "fill", "height": "fill", "gap": 0, "children": [side, node, side]}
            out.append({"tile": "lumilang", "size": "2x1", "rows": max(1, min(ROWS_MOST, rows)), "node": node, **reads})
            run = []

    for one in tiles:
        if one is None:
            run.append(next(rest))
        else:
            close()
            out.append(one)
    close()
    return out


async def async_rows(hass: HomeAssistant, spec: dict[str, Any]) -> int | None:
    """How many of Home Assistant's rows a card of whole devices takes; None for a drawing, which the page measures."""
    if spec["pages"][0].get("layout") == "focus":
        return None
    from .card import DPI, FULL_CAPS
    from .websocket import async_compile

    try:
        screen = await async_compile(hass, spec, {"w": 460, "h": 2400, "dpi": DPI}, caps=FULL_CAPS, card="one")
    except (SpecError, LumiLangError, vol.Invalid) as err:
        raise Faults([str(err)[:300]]) from err
    rows = screen["filled"][0]
    if screen["pages"] > 1 or rows > ROWS_MOST:
        raise Faults([f"root: the card is {rows} rows high; at most {ROWS_MOST}. Use fewer or smaller device nodes"])
    return rows


def _working(hass: HomeAssistant, entity: str, allowed: set[str]) -> str | None:
    """The condition (a Jinja test) that says the machine `entity` is part of works now: what its device's other
    entities, which the person shares, report. None where the device says nothing of the kind."""
    registry = er.async_get(hass)
    if (entry := registry.async_get(entity)) is None or entry.device_id is None:
        return None
    tests = []
    for other in er.async_entries_for_device(registry, entry.device_id):
        e, state = other.entity_id, hass.states.get(other.entity_id)
        if e == entity or e not in allowed or state is None:
            continue
        options = [str(o).lower() for o in state.attributes.get("options") or ()]
        # "running" is a machine's work only where it also rests (a state besides the working ones): a server or a
        # pump whose normal state is "running" would otherwise have its keys locked for good.
        words = WORKING if {*options} - WORKING or state.state.lower() not in WORKING else WORKING - {"running"}
        if state.domain == "binary_sensor" and state.attributes.get("device_class") in ("running", "moving"):
            tests.append(f"is_state('{e}', 'on')")
        elif state.domain in ("sensor", "vacuum") and (
            state.state.lower() in words
            or words & {*options}
            or state.domain == "vacuum"
            or STATUS.search(f"{e} {state.name}")  # a status sensor of an idle machine: it may work when drawn later
        ):
            tests.append(f"states('{e}') | lower in {sorted(words)!r}")
    return " or ".join(tests) or None


def _locked(
    hass: HomeAssistant, root: dict[str, Any], answer: dict[str, Any], allowed: set[str], bindings: dict[str, Any]
) -> dict[str, Any]:
    """A key that presses a button or runs a script of a machine that is working (a printer's arrows, home) is drawn
    twice in its place: the live one while it is idle, a dimmed copy with no press while it works. Written here, not
    left to the answer: a model told to do it did it for 32 of 58 drawings. Stop, pause and the like stay live.
    @req HA-257"""
    works: dict[str, str] = {}  # control name -> its input
    for name, parts in (answer.get("controls") or {}).items():
        for part in _listed(parts):
            ids = _listed(part.get("entity")) if isinstance(part, dict) else []
            if not (isinstance(part, dict) and part.get("do") in ("press", "run")) or len(ids) != 1:
                continue
            state = hass.states.get(ids[0]) if isinstance(ids[0], str) else None
            if state is None or STAYS_LIVE.search(f"{ids[0]} {state.name}"):
                continue
            if (test := _working(hass, ids[0], allowed)) and (key := f"{name}_works"[:32]) not in bindings:
                bindings[key] = {"template": f"{{{{ 1 if {test} else 0 }}}}"}
                works[name] = key

    def plain(node: Any) -> Any:  # the copy that cannot be pressed and says so
        if isinstance(node, list):
            return [plain(v) for v in node]
        if not isinstance(node, dict):
            return node
        return {k: plain(v) for k, v in node.items() if k not in ("id", "on", "drag", "while", "bind")}

    def walk(node: Any) -> Any:
        if not isinstance(node, dict) or not isinstance(node.get("children"), list):
            return node
        kids: list[Any] = []
        for kid in node["children"]:
            tap = kid.get("on", {}).get("tap") if isinstance(kid, dict) and isinstance(kid.get("on"), dict) else None
            key = works.get(tap.get("emit")) if isinstance(tap, dict) else None
            if key is None:
                kids.append(walk(kid))
                continue
            own = kid.get("hidden")
            if own is True:  # drawn away for good: nothing to lock
                kids.append(walk(kid))
                continue
            idle = f"({own[1:-1]}) || {key}==1" if isinstance(own, str) and own.startswith("{") else f"{key}==1"
            dimmed = f"({own[1:-1]}) || {key}==0" if isinstance(own, str) and own.startswith("{") else f"{key}==0"
            kids += [{**kid, "hidden": f"{{{idle}}}"}, {**plain(kid), "opacity": 40, "hidden": f"{{{dimmed}}}"}]
        return {**node, "children": kids}

    return walk(root) if works else root


def _said(hass: HomeAssistant, entity_id: str, state: str) -> str:
    """The word `state_words` shows for a state of this entity: what a template's state_translated gives."""
    now, entry = hass.states.get(entity_id), er.async_get(hass).async_get(entity_id)
    return async_translate_state(
        hass,
        state,
        split_entity_id(entity_id)[0] if "." in entity_id else "",
        entry and entry.platform,
        entry and entry.translation_key,
        now.attributes.get("device_class") if now else None,
    )


def build(
    hass: HomeAssistant,
    answer: dict[str, Any],
    allowed: set[str],
    *,
    glass: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The spec an answer draws; Faults with everything wrong in it at once. `glass`: it is a page of that panel."""
    answer, faults = draft_read.put_right(
        whole(answer), glass_room(glass) if glass else None, lambda e, state: _said(hass, e, state)
    )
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

    shown = draft_read.reads(answer.get("root"))
    seen = {n: i for n, i in named.items() if n in shown} if isinstance(named := answer.get("inputs"), dict) else {}
    images = draft_camera.shown(answer.get("root"))
    each("inputs", lambda n, v: bindings.__setitem__(n, _input(hass, n, v, allowed, seen, n in images)))
    each("controls", lambda n, v: actions.__setitem__(n, [_control(hass, n, c, allowed) for c in _listed(v)[:8]]))
    each("state", remembered)
    if shown_cameras := draft_camera.cameras(bindings):
        answer = {**answer, "root": draft_camera.marked(answer.get("root"), shown_cameras)}
        faults += draft_camera.astray(answer["root"], shown_cameras)
    root, named, unnamed = draft_icons.named(hass, answer, _symbol, allowed)
    bindings |= named
    if not isinstance(root, dict) or not isinstance(root.get("type"), str):
        raise Faults([*faults, "root: a node of type col, row or box"])
    try:
        inputs = (answer.get("inputs") or {}).items()
        shut = frozenset(
            n for n, i in inputs if str(i["entity"]).startswith("cover.") and i.get("attribute") in POSITIONS
        )
        tiles = _tiles(hass, root, allowed)  # in the order of the drawing; None where what is drawn stands
        if tiles:
            root = {**root, "children": [k for k in root["children"] if isinstance(k, dict) and not _is_device(k)]}
        gap = root.get("gap") if isinstance(root.get("gap"), int) else 8
        reads = Reads(shut, _steps(root))
        if glass:
            reads = reads._replace(slider=glass_room(glass)["touch"][TOUCH_MM], faces=True, mm=glass["dpi"] / 25.4)
            root = _locked(hass, root, answer, allowed, bindings)
        root = _drawn({**root, "width": "fill", "height": "fill"}, reads)
        for kid in root.get("children") or [] if root["type"] == "row" else []:
            if isinstance(kid, dict) and kid.get("type") == "col":
                kid.setdefault("justify", "center")  # beside a symbol, not above it
        if shown_cameras:
            most = glass_room(glass) if glass else {"w": 460, "h": 460, "dpi": 160}
            root, wrong = draft_camera.framed(hass, root, bindings, (most["w"], most["h"]), most["dpi"])
            faults += wrong
        if root["type"] == "col":
            root["justify"] = "center"  # the card becomes as high as its content, so nothing is spread over it
    except Faults as err:
        raise Faults([*faults, *err.faults]) from err
    given = answer.get("inputs") or {}
    lists = {n for n, b in bindings.items() if n in given and "| list }}" in b.get("template", "")}
    drawn = answer.get("state") if isinstance(answer.get("state"), dict) else {}
    long = {n: (f"{n}_count", (given[n]["entity"], given[n].get("attribute"), given[n].get("count", 8))) for n in lists}
    long |= {n: (str(len(v)), n) for n, v in drawn.items() if isinstance(v, list) and n not in given}
    _rows_there_are(root, long)
    for name in lists:
        bindings[f"{name}_count"] = {"template": bindings[name]["template"].replace("| list }}", "| list | count }}")}
    document = {"lumilang": 1, "id": "card", "root": root}
    try:
        faults += draft_read.too_long(root)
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
    if faults:  # a missing icon is said beside them, by the name the answer wrote and never by what an entity holds
        faults = [
            *faults[:10],
            *(f"no icon {src[:60]}: it is left out, or take a name there is" for src in unnamed[:2]),
        ]
        raise Faults(faults)
    tile = {"tile": "lumilang", "node": root, "bindings": bindings, "actions": actions}
    page: dict[str, Any] = {"layout": "focus", "tiles": [tile]}
    if tiles:
        page = {"fill": True, "tiles": _between(tiles, root["children"], gap, tile)}
    spec = {"header": "none", "theme": "ha", "pages": [page]}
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
        # One that was kept is its screen's: once that is deleted, it is too, unless a design has a page made from it.
        gone = (
            draft and draft.get("kept") and draft_id not in self.hass.data[DESIGNS] and draft_id not in self.pointed()
        )
        return None if gone else draft

    def pointed(self) -> set[str]:
        """The drawn screens a tile of a design says it came from: their history is what "Change with AI" goes on from,
        so it stays as long as the design holds the page, whatever happens to the saved screen.  @req HA-174
        Those a version in a conversation holds stay as well, for who goes back to it.  @req HA-321"""
        return self.hass.data[TALKS].drawn() | {
            t["made"]["draft"]
            for design in self.hass.data[DESIGNS].list()
            for page in pages_of(design["spec"])
            for t in page.get("tiles") or []
            if isinstance(t, dict) and isinstance(t.get("made"), dict)
        }

    async def async_forget(self, draft_ids: set[str] | None = None) -> None:
        """The words of the requests that led to these, or to all, and the AI's note on each drawing, deleted with their
        conversation; the drawings stay.  @req HA-321"""
        await self._load()
        for draft_id in self._drafts.keys() if draft_ids is None else draft_ids & self._drafts.keys():
            self._drafts[draft_id]["steps"] = [
                s | {"wish": ""} | ({"answer": s["answer"] | {"note": ""}} if "answer" in s else {})
                for s in self._drafts[draft_id]["steps"]
            ]
        if self._drafts:
            await self._store.async_save(self._drafts)

    async def async_put(
        self,
        draft_id: str | None,
        wish: str,
        answer: dict[str, Any],
        again: bool = False,
        ready: dict[str, Any] | None = None,
        spec: dict[str, Any] | None = None,
        glass: dict[str, Any] | None = None,
        replace: bool = False,
    ) -> str:
        """The answer as the draft's newest state; `again`: it mends the last one instead of following it. `ready`: the
        card's configuration it started from, which is its first step. `spec`: what the answer built, judged then.
        `glass`: the panel it was drawn for, where it is a page's drawing. `replace`: it takes the last step's place, so
        a step back leads to before the wish and not to the answer it improved."""
        await self._load()
        old = self._drafts.get(draft_id or "", {}).get("steps", []) or ([{"wish": "", "ready": ready}] if ready else [])
        before = old[:-1] if (again and len(old) > 1) or (replace and old and "answer" in old[-1]) else old
        step = {"wish": wish, "answer": answer, "spec": spec} | ({"glass": glass} if glass else {})
        return self._save([*before, step][-STEPS_BACK - 1 :], draft_id)

    def _new(self) -> str:
        """An id for a draft's next step: a dashboard names the step it was saved with, so Cancel leaves that one shown
        and a kept screen stays as it is wherever else it is shown."""
        return f"d{secrets.token_hex(8)}"

    async def async_back(self, draft_id: str) -> str:
        """The draft one step earlier, by its id now. A ready card is no draft: `ready` says that this step was one."""
        await self._load()
        steps = self._drafts.get(draft_id, {}).get("steps", [])
        return self._save(steps[:-1], draft_id) if len(steps) > 1 and "answer" in steps[-2] else draft_id

    def ready(self, draft_id: str) -> dict[str, Any] | None:
        """The ready card one step before this draft."""
        steps = self._drafts.get(draft_id, {}).get("steps", [])
        return steps[-2].get("ready") if len(steps) > 1 else None

    def _save(self, steps: list[dict[str, Any]], before: str | None = None) -> str:
        """The steps under an id of their own; `was` is the kept screen they change."""
        draft_id, old = self._new(), self._drafts.get(before or "", {})
        was = before if old.get("kept") else old.get("was")
        self._drafts[draft_id] = {"steps": steps, "at": dt_util.utcnow().isoformat()} | ({"was": was} if was else {})
        self._store.async_delay_save(lambda: self._drafts, 1)
        if before:
            self.hass.data[TALKS].follow(before, draft_id)
        return draft_id

    def replaced(self, draft_id: str) -> bool:
        """Whether it was a screen until a change took its place: a dashboard still open on another device names it."""
        return self._drafts.get(draft_id, {}).get("kept") is False

    def spec(self, draft: dict[str, Any]) -> dict[str, Any]:
        """What the newest step draws, as it was judged when it was made: a player that has stopped shows no title now
        and will again. What is gone or no longer shared is a fault."""
        answer, spec, glass = (draft["steps"][-1].get(k) for k in ("answer", "spec", "glass"))
        allowed = {s.entity_id for s in shared(self.hass)} | set(answer.get("by_hand", []))
        if spec is None:
            return build(self.hass, answer, allowed, glass=glass)
        if lost := sorted(e for e in _entities(answer) if e not in allowed or self.hass.states.get(e) is None):
            raise Faults([f"there is no entity {e} in the data" for e in lost])
        return spec

    def as_it_is(self, draft_id: str) -> dict[str, Any]:
        """The draft's answer with what the person drew differently in the editor since they kept it."""
        answer = self._drafts[draft_id]["steps"][-1]["answer"]
        if (design := self.hass.data[DESIGNS].get(draft_id)) is None:
            return answer
        try:
            built = self.spec(self._drafts[draft_id])["pages"][0]["tiles"]
        except Faults:  # a device is gone or no longer shared: the AI is told so when it answers
            return answer
        pages = design["spec"].get("pages") or [{"tiles": design["spec"].get("tiles") or []}]
        tiles = [t for p in pages for t in p.get("tiles") or []]
        if [_bare(t) for t in tiles] == [_bare(t) for t in built]:
            return answer
        if len(tiles) != 1 or any(tiles[0].get(k) != built[0].get(k) for k in ("tile", "bindings", "actions")):
            raise Failed("ai_edited")
        return {**answer, "root": tiles[0]["node"]}

    async def async_keep(self, _event: Any = None) -> None:
        async with self._keeping:
            await self._async_keep()

    async def _async_keep(self) -> None:
        """A saved dashboard names a draft: it is a screen from now on, and its steps stay for the next change. A draft
        no dashboard names goes after a week."""
        await self._load()
        if not self._drafts:
            return
        named, whole = await self._named()
        designs = self.hass.data[DESIGNS]
        for draft_id in [d for d, v in self._drafts.items() if d in named and d not in designs and not v.get("kept")]:
            answer = self._drafts[draft_id]["steps"][-1]["answer"]
            try:
                spec = self.spec(self._drafts[draft_id])
            except Faults as err:
                _LOGGER.warning("the screen %s cannot be kept: %s", draft_id, err)
                continue
            if whole:
                # The one it changed; and, where a dashboard's change was undone, the one that change had made.
                after = [d for d, v in self._drafts.items() if v.get("was") == draft_id]
                for other in (self._drafts[draft_id].get("was"), *after):
                    await self._replace(other, named)
            await designs.async_create({"name": title_of(answer), "spec": spec}, draft_id)
            self._drafts[draft_id]["kept"] = True
        old = (dt_util.utcnow() - timedelta(days=KEPT_DAYS)).isoformat()
        pointed = self.pointed()
        self._drafts = {
            d: v
            for d, v in self._drafts.items()
            if d in designs or d in pointed or (not v.get("kept") and (not whole or d in named or v["at"] > old))
        }
        self._store.async_delay_save(lambda: self._drafts, 1)
        await self.hass.data[TALKS].async_tidy(set(self._drafts), old)

    async def _replace(self, was: str | None, named: set[str]) -> None:
        """The kept screen a change took the place of goes from the list, unless a dashboard or a panel shows it or the
        person has changed it since. Its steps stay a week as a draft: undoing the dashboard's change keeps it again."""
        from .websocket import showing

        designs = self.hass.data[DESIGNS]
        design, old = designs.get(was or ""), self._drafts.get(was or "")
        if design is None or old is None or was in named or design["rev"] > 1 or showing(self.hass, design["id"]):
            return
        old |= {"kept": False, "at": dt_util.utcnow().isoformat()}
        await designs.async_delete(design["id"])

    async def _named(self) -> tuple[set[str], bool]:
        """The screens the home's dashboards name, and whether every dashboard could be read."""
        from homeassistant.components.lovelace.const import ConfigNotFound

        found: set[str] = set()
        whole = True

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
            except ConfigNotFound:  # a dashboard Home Assistant makes itself has no config
                continue
            except HomeAssistantError:
                whole = False
        return found, whole


def _bare(tile: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in tile.items() if k != "uid"}  # which the screens' store adds


def title_of(answer: dict[str, Any]) -> str:
    title = " ".join(str(answer.get("title") or "").split())
    if len(title) > TITLE_MOST:  # the AI is asked for 2 to 4 words; a longer one is cut at a word, not in the middle
        fits = title[:TITLE_MOST]
        title = fits if title[TITLE_MOST] == " " else fits.rpartition(" ")[0] or fits
    return title or "Screen"


def uses(hass: HomeAssistant, answer: dict[str, Any]) -> list[dict[str, Any]]:
    """Every device the screen reads or acts on, and what it does: shown before anything is kept."""
    does: dict[str, list[str]] = {e: [] for e in sorted(_entities(answer))}
    for node in devices(answer):
        if (s := hass.states.get(e := node["entity"])) and s.domain in DEVICE:
            does[e] += [do for do in DEVICE[s.domain][_device_size(s.domain, node["size"])][1] if _can(s, do)]
    for control in (c for v in (answer.get("controls") or {}).values() for c in _listed(v)):
        for e in _listed(control["entity"]):
            if control["do"] not in does[e]:
                does[e].append(control["do"])
    return [{"entity": e, "name": s.name if (s := hass.states.get(e)) else e, "does": d} for e, d in does.items()]


def unshared(hass: HomeAssistant, wish: str) -> list[str]:
    """Devices the wish names that Assist may not see: the person is told, the AI is not."""
    return sorted(s.name for s in draft_missing.hidden_named(hass, wish))[:5]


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


def _made_of(drawn: str, fixed: list[str]) -> bool:
    """Whether `drawn` is the pieces `fixed` in their order with anything between them.

    One pass over it, no pattern: the AI writes the pieces, and a pattern of ten of them held Home Assistant up."""
    if len(fixed) == 1:
        return drawn == fixed[0]
    first, *middle, last = fixed
    if len(drawn) < len(first) + len(last) or not (drawn.startswith(first) and drawn.endswith(last)):
        return False
    at, end = len(first), len(drawn) - len(last)
    for piece in middle:
        if (found := drawn.find(piece, at, end)) < 0:
            return False
        at = found + len(piece)
    return True


def told(faults: list[dict[str, Any]], answer: dict[str, Any] | None) -> list[str]:
    """What the page found, for the AI: a drawn text is named as the answer wrote it, never by the value it showed,
    which may be that of a device the person does not share."""
    root = (answer or {}).get("root")
    texts, names = list(_words(root, ("text",))), {*_words(root, ("id", "emit", "tap", "change"))}
    pieces = {t: re.split(r"\{[^{}]*\}", t) for t in texts}

    def source(drawn: str) -> str:
        if (name := drawn.rpartition(".")[2]) in names:
            return f'"{name}"'
        fits = [t for t, fixed in pieces.items() if _made_of(drawn, fixed)]
        best = max(fits, key=lambda t: sum(map(len, pieces[t])), default=None)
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


SECRET = re.compile(
    r"(sk-[\w-]{6,}|(?i:bearer|basic)\s+\S+|"
    r"(?i:api[-_ ]?key|access[-_ ]?token|token|authorization|secret|password)[\W]{0,8}[\w.+/=-]{8,}|"
    r"[A-Za-z0-9_-]{32,})"
)


def cut_off(err: Exception) -> bool:
    """The provider stopped at its token limit: Home Assistant's own error for it carries a translation key of
    `response_max_tokens` (Anthropic); another provider's says so in words."""
    key = str(getattr(err, "translation_key", "") or "")
    return "max_tokens" in key or "token_limit" in key or bool(CUT_OFF_WORDS.search(draft_refused.start_of(str(err))))


CUT_OFF_WORDS = re.compile(
    r"(output|response|max(imum)?)[ _-]?tokens?[ _-]?limit|max(imum)?([ _-]output)?[ _-]tokens( reached)|max_tokens"
    r"|ausgabe-?token|uitvoertokens",
    re.IGNORECASE,
)


OPENS = re.compile(r'\{\s*"')


def unfinished(text: str) -> bool:
    """The answer holds a JSON object that never closes: it stopped in the middle. Some providers cut an answer off at
    their limit and say nothing. A closed code fence shows the answer was finished, only broken."""
    if text.rstrip().endswith("```") or not (start := OPENS.search(text)):
        return False
    depth, quoted, escaped = 0, False, False
    for char in text[start.start() :]:
        if quoted:
            quoted, escaped = char != '"' or escaped, char == "\\" and not escaped
        elif char == '"':
            quoted = True
        elif char in "{}":
            depth += 1 if char == "{" else -1
            if not depth:
                return False
    return True


def _without_secrets(text: str) -> str:
    """A provider's error text for the log: nothing that looks like a key or a token stays."""
    return SECRET.sub("***", text)


async def _answer(
    hass: HomeAssistant,
    agent: str,
    instructions: str,
    context: Any,
    attachments: list[dict[str, str]] | None = None,
    limit: int = ANSWER_S,
) -> Any:
    """What the AI Task answers, unread; Failed where it gives nothing."""
    from homeassistant.components.ai_task import async_generate_data

    # Home Assistant 2026.2.0, the oldest this integration runs on, takes no `context`: the call fails with a TypeError.
    known = inspect.signature(async_generate_data).parameters
    more = {"context": context} if "context" in known else {}
    if attachments:
        if "attachments" not in known:
            raise Failed("ai_failed")
        more["attachments"] = attachments
    try:
        async with asyncio.timeout(limit):
            result = await async_generate_data(
                hass, task_name="LumiLang screen", entity_id=agent, instructions=instructions, **more
            )
    except TimeoutError as err:
        raise Failed("ai_slow") from err
    except Exception as err:  # whatever the provider's integration raises, the person gets the same sentence
        # The provider's own words (a status, an error body) are for the log; the person gets one plain sentence.
        _LOGGER.warning("the AI %s did not answer: %s", agent, _without_secrets(str(err))[:300])
        if cut_off(err):
            raise Failed("ai_cut_off") from err
        raise Failed("ai_failed", **draft_refused.refusal(str(err))) from err
    return result.data


async def _ask(
    hass: HomeAssistant,
    agent: str,
    instructions: str,
    context: Any,
    attachments: list[dict[str, str]] | None = None,
    limit: int = ANSWER_S,
    wants: tuple[str, ...] = ("root", "cannot"),
) -> dict[str, Any]:
    data = await _answer(hass, agent, instructions, context, attachments, limit)
    try:
        return answer_of(data, wants)
    except Faults as err:
        if isinstance(data, str) and unfinished(data):
            raise Failed("ai_unfinished") from err  # asking again would be cut off the same way
        raise


async def async_make(
    hass: HomeAssistant,
    msg: dict[str, Any],
    context: Any,
    said: Callable[[dict], None],
    who: tuple[int, str | None] | None = None,
) -> None:
    """One wish to one draft: ask, check, and once more with what was wrong. `who`: the editor that asked, which a
    look at the drawing's picture goes to, if the person asked for one."""
    drafts = hass.data[DRAFTS]
    glass = msg.get("glass")  # a page of that panel's glass; without it, a dashboard card
    name = "draft_page_guide.md" if glass else "draft_guide.md"
    guide = await hass.async_add_executor_job(Path(__file__).with_name(name).read_text, "utf-8")
    guide, start = request_of(guide)
    guide = without_stamp(guide)
    known = agents(hass)
    agent = msg.get("agent") or known["preferred"]
    if agent not in [a["id"] for a in known["agents"]]:
        raise Failed("ai_none")
    began, again = time.monotonic(), bool(msg.get("faults"))
    draft = await drafts.async_get(msg["draft"]) if "draft" in msg else None
    if (
        "draft" in msg and draft is None
    ):  # no history to go on from: drawing another screen would take the place of this
        raise Failed("ai_gone")
    card = drafts.as_it_is(msg["draft"]) if draft else None
    faults = told(msg["faults"], card) if again else None
    ready = None
    if "ready" in msg and not card:  # the ready card itself is what the wish changes
        ready = {k: msg[k] for k in ("ready", "entities", "grid_options") if k in msg}
        card = starter(hass, msg["ready"], msg["entities"])
    wish, language, shots = msg["wish"], msg["language"], msg.get("photos") or []
    if shots and photos.reader_of(hass, agent) is None:  # said before anything is sent: a photo is never left out
        raise Failed("ai_blind")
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

    first: tuple[dict[str, Any], dict[str, Any], int | None, int] | None = None  # a valid drawing that scrolls
    kinds: list[str] = []  # what the answer says is missing
    seen: str | None = None  # what it says the photos show
    for turn in ("drawing", "correcting"):
        said({"step": "correcting" if faults else turn})
        # What is shared is read at each turn: it is what the AI is sent, and the only thing it may use.
        allowed = {s.entity_id for s in shared(hass)}
        answer: dict[str, Any] | None = None
        try:
            sent = hidden({k: v for k, v in card.items() if k != "by_hand"}) if card else None
            wrong = [hidden({"text": f})["text"] for f in faults] if faults else None
            asked = prompt(guide, hass, wish, msg["width"], language, sent, wrong, glass, start, len(shots))
            if shots:
                async with photos.attached(hass, shots) as files:
                    answer = await _ask(hass, agent, asked, context, attachments=files)
                blind = str(answer.get("cannot")).lower() in ("photo", "photos")
                photos.judged(hass, agent, blind)
                if blind:
                    raise Failed("ai_blind")
                seen = photos.said_of(answer.pop("seen", None)) or seen
            else:
                answer = await _ask(hass, agent, asked, context)
            if "cannot" in answer:
                raise Failed("ai_cannot", missing=draft_missing.find(hass, wish, [], set()))
            kinds = draft_missing.kinds_of(answer.pop("missing", None)) or kinds  # a mended answer may leave it out
            answer = shown({k: v for k, v in whole(answer).items() if k != "by_hand"})
            answer |= {"by_hand": mine} if mine else {}
            # Kept with the names and inputs its drawing has, for the next change.
            answer = draft_read.plain_states(draft_read.own_names(answer), lambda e, s: _said(hass, e, s))
            said({"step": "checking"})
            await _async_symbols(hass, answer, allowed | set(mine))
            spec = build(hass, answer, allowed | set(mine), glass=glass)
            rows = await async_rows(hass, spec)
            over = spec_overflow(spec, glass) if glass else 0
            for closer in (tightened(answer, over), less_high(answer, over, glass)) if over and glass else ():
                if closer is None:
                    continue
                fits = build(hass, closer, allowed | set(mine), glass=glass)
                if not spec_overflow(fits, glass):
                    answer, spec, over = closer, fits, 0
                    rows = await async_rows(hass, spec)
                    break
            if first is None and over and not faults:
                # Valid but taller than the glass: sent back once. It is kept until the second answer is better.
                first, faults, card = (answer, spec, rows, over), [fit_fault(over, glass)], answer
                continue
            if first and over >= first[3]:
                answer, spec, rows, _ = first  # the second is no better: the first stands
            break
        except (Faults, Failed) as err:
            if first:  # a faulty or missing second answer: the first valid drawing stands
                _LOGGER.debug("the second answer was not used (%r): the first drawing stands", err)
                answer, spec, rows, _ = first
                break
            if shots and isinstance(err, Failed) and err.placeholders.get("why") == "pictures":
                photos.judged(hass, agent, True)
                raise Failed("ai_blind") from err
            if not isinstance(err, Faults):
                raise
            _LOGGER.debug("a drawn screen has faults: %s", err)
            if faults:
                raise Failed("ai_nothing" if isinstance(err, NoDesign) else "ai_poor") from err
            # An answer that is no whole object is not sent back: only what is wrong with it.
            faults, card = _untold(err.faults, answer, secret), answer if _whole(answer) else card
    scrolls = spec_overflow(spec, glass) if glass else 0
    draft_id = await drafts.async_put(msg.get("draft"), wish, answer, again, ready, spec, glass)
    shown_as = made(hass, draft_id, answer, wish, rows)
    # For the person's page alone: the AI is not told of what is not shared.
    lacks = draft_missing.find(hass, wish, kinds, _entities(answer))
    shown_as |= {
        "missing": lacks | {"kinds": kinds},
        "unshared": sorted({*shown_as["unshared"], *(m["name"] for m in lacks["matches"])})[:5],
    }
    # A look needs a page of a panel, an editor to ask, an AI that takes pictures and has not shown it cannot read them,
    # nothing the person kept from the AI (a picture cannot hide a name as a text can), no camera (its picture is not
    # for it), and a draw that left time.
    skipped = None
    if msg.get("look"):
        skipped = (
            "no_glass"
            if not (glass and who)
            else "by_hand"
            if mine
            else "camera"
            if '"camera":' in json.dumps(spec["pages"])
            else "slow"
            if time.monotonic() - began >= draft_look.DRAW_S
            else "no_pictures"
            if agent in draft_look.looks(hass).blind or not draft_look.can_see(hass, agent)
            else None
        )
        if skipped:
            _LOGGER.debug("the AI was not asked to look at its drawing: %s", skipped)
    looking = bool(msg.get("look")) and skipped is None
    if shots:  # the person reads what the AI took from them, or that it did not say
        shown_as["seen"] = seen
    said(
        {
            "made": shown_as
            | {"seconds": round(time.monotonic() - began), "mended": bool(faults), "looks": looking}
            | ({"scrolls": scrolls} if scrolls else {})
        }
        | ({"nolook": skipped} if skipped else {})
    )
    if looking:
        await draft_look.async_look(
            hass,
            msg=msg,
            agent=agent,
            context=context,
            said=said,
            who=who,
            draft_id=draft_id,
            answer=answer,
            allowed=allowed,
            glass=glass,
        )


def starter(hass: HomeAssistant, ready: str, entities: list[str]) -> dict[str, Any]:
    """A ready card as an answer that draws it, for a wish to change; what is not shared stays unknown to the AI."""
    from .card import ready_spec

    size = {grid: name for name, grid in (("half", "1x1"), ("main", "2x1"), ("full", "2x2"))}
    kids = [
        {"type": "device", "entity": t["entity"], "size": size[t["size"]]}
        for t in ready_spec(ready, entities)["pages"][0]["tiles"]
        if split_entity_id(t["entity"])[0] in DEVICE and hass.states.get(t["entity"])
    ]
    mine = [k["entity"] for k in kids if not async_should_expose(hass, ASSISTANT, k["entity"])]
    answer = {"title": "", "note": "", "root": {"type": "col", "children": kids}, "inputs": {}, "controls": {}}
    return answer | {"state": {}} | ({"by_hand": mine} if mine else {})


def _whole(answer: dict[str, Any] | None) -> bool:
    try:
        return bool(answer) and bool(whole(answer))
    except Faults:
        return False


def made(
    hass: HomeAssistant, draft_id: str, answer: dict[str, Any], wish: str, rows: int | None = None
) -> dict[str, Any]:
    """What the editor shows of a drawing; `measured`: its rows are known, so the page need not find them."""
    return {
        "screen": draft_id,
        "title": title_of(answer),
        "note": str(answer.get("note") or "")[:300],
        "rows": rows or SIZES.get(answer.get("size"), SIZES["medium"]),
        "measured": rows is not None,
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
        vol.Required("type"): f"{DOMAIN}/draft/ask",
        vol.Required("text"): vol.All(str, vol.Length(max=200_000)),
        vol.Required("agent_id"): str,
        vol.Optional("language"): vol.Any(None, str),
        vol.Optional("photos", default=list): photos.PHOTOS,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_ask(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Home Assistant's `conversation/process` for the editor's request. There a provider's error text goes to the
    browser as it is; here only its kind is told. With photos the AI Task of the same account is asked, as Home
    Assistant hands a conversation agent none; `photos` then says what the AI saw, or that it is `blind`."""
    if msg["photos"]:
        connection.send_result(msg["id"], await _ask_photos(hass, connection.context(msg), msg))
        return
    from homeassistant.components.conversation import async_converse

    try:
        result = await async_converse(
            hass, msg["text"], None, connection.context(msg), msg.get("language"), msg["agent_id"]
        )
        told = result.as_dict()
    except Exception as err:  # as for a drawn screen: whatever the provider's integration raises
        told = {
            "response": {
                "response_type": "error",
                "data": {"code": "unknown"},
                "speech": {"plain": {"speech": str(err)}},
            }
        }
    response = told["response"]
    if response.get("response_type") == "error":
        text = str(((response.get("speech") or {}).get("plain") or {}).get("speech") or "")
        _LOGGER.warning("the AI %s did not answer: %s", msg["agent_id"], _without_secrets(text[:2000])[:300])
        text = draft_refused.start_of(text)
        code = (response.get("data") or {}).get("code")
        no = {"why": "cut"} if CUT_OFF_WORDS.search(text) else draft_refused.refusal(text)
        response = {"response_type": "error", "data": {"code": code, **(no if code == "unknown" else {})}}
    else:
        response = {k: response[k] for k in ("response_type", "speech", "data") if k in response}
    connection.send_result(msg["id"], {"response": response})


async def _ask_photos(hass: HomeAssistant, context: Any, msg: dict[str, Any]) -> dict[str, Any]:
    """The editor's request with photos, answered in the form of a conversation agent's."""

    def no(why: str | None) -> dict[str, Any]:
        return {"response": {"response_type": "error", "data": {"code": "unknown"} | ({"why": why} if why else {})}}

    if (reader := photos.reader_of(hass, msg["agent_id"])) is None:
        return no("pictures")
    asked = f"{msg['text']}\n\n{photos.rule(len(msg['photos']), msg.get('language') or 'en', tiles=True)}"
    try:
        async with photos.attached(hass, msg["photos"]) as files:
            data = await _answer(hass, reader, asked, context, files)
    except Failed as err:
        if (why := err.placeholders.get("why")) == "pictures":
            photos.judged(hass, reader, True)
        return no({"ai_slow": "slow", "ai_cut_off": "cut"}.get(err.key, why))
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False)
    saw = photos.seen_in(text)
    photos.judged(hass, reader, saw["blind"])
    return {"response": {"response_type": "action_done", "speech": {"plain": {"speech": text}}}, "photos": saw}


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/draft/limit", vol.Required("agent"): str})
@websocket_api.require_admin
@callback
def ws_limit(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The model and output limit of one AI task or conversation agent, to warn before and after asking it."""
    connection.send_result(msg["id"], ai_limits.limit_of(hass, msg["agent"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/draft/devices",
        vol.Optional("wish", default=""): vol.All(str, vol.Length(max=1000)),
        vol.Optional("used", default=list): vol.All([str], vol.Length(max=300)),
    }
)
@websocket_api.require_admin
@callback
def ws_devices(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What an AI may be told of for this wish and its answer may use: the devices the person shares with the assistant,
    before them those the wish can mean (`more`: how many of these did not fit), with the entities on the screen in
    `used`. `fits` is for the page alone. For an administrator: it names entities Assist may not see."""
    wish, everything = msg["wish"], hass.data[SETTINGS].data.get(CONF_AI_ALL) is True
    named, more = draft_missing.along(hass, wish, msg["used"], everything)
    connection.send_result(
        msg["id"],
        {
            "devices": [*named, *offered(hass, wish)],
            "more": more,
            "fits": draft_missing.fits(hass, wish, msg["used"]),
            "everything": everything,
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/draft/make",
        vol.Required("wish"): WISH,
        vol.Required("width"): vol.All(int, vol.Range(min=200, max=2400)),
        vol.Optional("language", default="en"): vol.Match(r"^[A-Za-z-]{2,12}$"),
        vol.Optional("agent"): str,
        vol.Optional("glass"): GLASS,
        vol.Optional("look", default=False): bool,
        vol.Exclusive("draft", "from"): DRAFT_ID,
        vol.Exclusive("ready", "from"): vol.In(("lights", "blinds", "heating", "music", "room")),
        vol.Optional("entities", default=list): vol.All([vol.Match(r"^[a-z0-9_]+\.[a-z0-9_]+$")], vol.Length(max=12)),
        vol.Optional("grid_options"): {vol.In(("columns", "rows")): vol.Any(int, vol.In(("full", "auto")))},
        vol.Optional("faults"): vol.All([FAULT], vol.Length(min=1, max=12)),
        vol.Optional("photos", default=list): photos.PHOTOS,
    }
)
@websocket_api.require_admin
@callback
def ws_make(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Draw a wish: events `{step}`, then `{made}` or `{failed}`. Unsubscribing stops it."""

    user = connection.user.id if connection.user else None

    @callback
    def said(event: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], event))

    async def run() -> None:
        try:
            await async_make(hass, msg, connection.context(msg), said, (id(connection), user))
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
    draft = await drafts.async_get(draft_id)
    if draft is not None and msg["back"]:
        if ready := drafts.ready(draft_id):
            connection.send_result(msg["id"], {"ready": ready})
            return
        draft = await drafts.async_get(draft_id := await drafts.async_back(draft_id))
    if draft is None:
        connection.send_result(msg["id"], None)
        return
    step, rows = draft["steps"][-1], None
    with contextlib.suppress(Faults):  # a device is gone: the card itself says which
        rows = await async_rows(hass, drafts.spec(draft))
    shown = made(hass, draft_id, step["answer"], step["wish"], rows) | {"back": len(draft["steps"]) > 1}
    connection.send_result(msg["id"], shown)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/draft/page", vol.Required("draft"): DRAFT_ID})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_page(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A drawn screen as one page of a design: its tiles, each saying which drawn screen it came from, so the editor can
    go on from it with "Change with AI". `null` where there is no such screen, `{faults}` where a device it needs is
    gone or no longer shared. The tiles are what `build` made: bindings and actions this module wrote. `pages` where the
    drawing has several, for the editor to measure each.  @req HA-174 @req HA-270"""
    connection.send_result(msg["id"], await async_page(hass, msg["draft"]))


async def async_page(hass: HomeAssistant, draft_id: str) -> dict[str, Any] | None:
    """What `draft/page` answers for a drawn screen."""
    drafts = hass.data[DRAFTS]
    draft = await drafts.async_get(draft_id)
    if draft is None:
        return None
    try:
        page = drafts.spec(draft)["pages"][0]
    except Faults as err:
        return {"faults": err.faults}
    made = {"draft": draft_id, "at": draft["at"]}
    step = draft["steps"][-1]
    out = {"title": title_of(step["answer"]), **{k: v for k, v in page.items() if k != "tiles"}}
    pages = draft_look.pages_of(step["answer"])
    return {"page": out | {"tiles": [{**t, "made": made} for t in page["tiles"]]}} | ({"pages": pages} if pages else {})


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
    root = step["answer"]["root"]
    if devices(step["answer"]):
        kids = [{**k, "entity": new} if _is_device(k) and k["entity"] == old else k for k in root["children"]]
        parts["root"] = {**root, "children": kids}
    was, name = _name(hass, old), _name(hass, new)
    others = tuple(_name(hass, e) for e in _entities(step["answer"]) - {old})
    before = {**step["answer"], **parts}
    answer = reworded(before, was, name, others)
    mine = [e for e in answer.get("by_hand", []) if e != old]
    may = {s.entity_id for s in shared(hass)} | {*mine, new}
    await _async_symbols(hass, answer, may)
    try:
        spec = build(hass, answer, may, glass=step.get("glass"))
        rows = await async_rows(hass, spec)
    except Faults:
        connection.send_result(msg["id"], {"unfit": True})
        return
    answer["by_hand"] = [*mine, new]
    draft_id = await drafts.async_put(msg["draft"], step["wish"], answer, spec=spec, glass=step.get("glass"))
    # Words that do not name the device are not found: the person is asked to read them.
    drawn = any(
        old in _listed(p.get("entity"))
        for v in (step["answer"].get(k) or {} for k in ("inputs", "controls"))
        for x in v.values()
        for p in _listed(x)
    )
    unnamed = was if drawn and answer["root"] == before["root"] and was != name else None
    shown = made(hass, draft_id, answer, step["wish"], rows) | {"back": True, "words_for": unnamed}
    connection.send_result(msg["id"], shown)


@callback
def async_setup(hass: HomeAssistant) -> None:
    drafts = hass.data[DRAFTS] = Drafts(hass)
    draft_look.async_setup(hass)
    for command in (photos.ws_readers, ws_agents, ws_ask, ws_limit, ws_devices, ws_make, ws_get, ws_page, ws_connect):
        websocket_api.async_register_command(hass, command)

    @callback
    def saved(event: Event) -> None:
        hass.async_create_task(drafts.async_keep())

    hass.bus.async_listen("lovelace_updated", saved)
    async_track_time_interval(hass, drafts.async_keep, timedelta(days=1), cancel_on_shutdown=True)
