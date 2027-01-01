"""Domain tiles: one entity as a LumiLang component instance, its bindings, actions and sheet.

Every tile is an instance of a component the document defines once (`tile`, `info`, `climate`, ...),
so its state keys and verbs are scoped by the instance id: tile `t3` binds `t3.on`, `t3.txt` and
emits `t3.tap`. Sizes are grid cells: `1x1` is one column by one row, `2x1` two columns, `2x2`
two columns by two rows; the compiler clamps the span to the columns a panel has.

A tile may bring a sheet: a document layer (an option list, a colour card, a keypad, a confirm)
shown while its local key `t3.sheet` is 1 or more. The tile's tap sets it on the panel, a button
in the sheet sets it back; no round trip. A hidden layer builds nothing, but the panel's budget
charges it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
import re
from typing import Any

from . import (
    agenda as agendas,
    alarm_panel,
    daylight,
    energy_day,
    forecast as forecasts,
    history as histories,
    icons,
    robot,
    todo as todos,
)
from .calls import only_from
from .const import PICTURE_STAND_SECONDS
from .library import PREFIX
from .values import Expr, calc, chain, check, cmp, lone_key, pick, read, tenths

_LOGGER = logging.getLogger(__name__)

KINDS = (
    "light",
    "toggle",
    "button",
    "sensor",
    "climate",
    "media",
    "weather",
    "select",
    "number",
    "cover",
    "fan",
    "vacuum",
    "timer",
    "alarm",
    "lock",
    "clock",
    "page",
    "lumilang",
    "energy",
    "energy_today",
    "camera",
)
ALIASES = {
    "switch": "toggle",
    "scene": "button",
    "person": "sensor",
    "input_select": "select",
    "input_number": "number",
    "alarm_control_panel": "alarm",
}
SIZES = ("1x1", "2x1", "2x2")
CARD_DOMAINS = ("calendar",)  # entities whose tile is a card from the first: 2x2, as the picker offers it
NO_ENTITY = ("lumilang", "clock", "page", "energy", "energy_today")

TOGGLE_DOMAINS = {
    # domain: (state that lights the tile, service when asked on, when asked off)
    "light": ("on", "turn_on", "turn_off"),
    "switch": ("on", "turn_on", "turn_off"),
    "input_boolean": ("on", "turn_on", "turn_off"),
    "fan": ("on", "turn_on", "turn_off"),
    "automation": ("on", "turn_on", "turn_off"),
    "siren": ("on", "turn_on", "turn_off"),
    "humidifier": ("on", "turn_on", "turn_off"),
    "cover": ("open", "open_cover", "close_cover"),
    "valve": ("open", "open_valve", "close_valve"),
    "lock": ("locked", "lock", "unlock"),
    "media_player": ("playing", "media_play", "media_pause"),
    "vacuum": ("cleaning", "start", "return_to_base"),
    "timer": ("active", "start", "pause"),
}
BUTTON_DOMAINS = {"scene": "turn_on", "script": "turn_on", "button": "press", "input_button": "press"}
# A domain's own tile kind.
OWN_KIND = {
    "light": "light",
    "climate": "climate",
    "weather": "weather",
    "media_player": "media",
    "select": "select",
    "input_select": "select",
    "number": "number",
    "input_number": "number",
    "cover": "cover",
    "fan": "fan",
    "vacuum": "vacuum",
    "timer": "timer",
    "alarm_control_panel": "alarm",
    "lock": "lock",
    "water_heater": "climate",
    "camera": "camera",
}
# HA's state colours (docs/design/ha-look.md): a domain's state -> the token its icon circle wears.
# A state not listed is inactive: `muted` on `surface-2`.
TONES = ("light", "heat", "cool", "ok", "danger", "warn", "shade", "water")
_SHADE = dict.fromkeys(("open", "opening", "closing"), "shade")
_ARMED = ("armed_home", "armed_away", "armed_night", "armed_vacation", "armed_custom_bypass")
TONE: dict[str, dict[str, str]] = {
    "light": {"on": "light"},
    "switch": {"on": "light"},
    "input_boolean": {"on": "light"},
    "binary_sensor": {"on": "light"},
    "climate": {"heat": "heat", "cool": "cool", "heat_cool": "light", "auto": "ok", "dry": "warn", "fan_only": "water"},
    "lock": {
        "locked": "ok",
        "unlocked": "danger",
        "jammed": "danger",
        **dict.fromkeys(("open", "opening", "locking", "unlocking"), "warn"),
    },
    "person": {"home": "ok"},
    "device_tracker": {"home": "ok"},
    "alarm_control_panel": {**dict.fromkeys(_ARMED, "ok"), "triggered": "danger", "arming": "warn", "pending": "warn"},
    "cover": _SHADE,
    "valve": _SHADE,
    "fan": {"on": "water"},
    "humidifier": {"on": "water"},
    "vacuum": {"cleaning": "water"},
    "lawn_mower": {"mowing": "water"},
    "media_player": {"playing": "cool"},
    "water_heater": dict.fromkeys(("eco", "electric", "gas", "heat_pump", "high_demand", "performance"), "heat"),
}
_COVER_ATTRS = (("current_position", 4), ("current_tilt_position", 128))  # with the feature bit that sets it
STOP = 8  # CoverEntityFeature.STOP and ValveEntityFeature.STOP
LOCK_OPEN = 1  # LockEntityFeature.OPEN
STOPS = {"cover": "stop_cover", "valve": "stop_valve"}
# A domain's level bar: (attribute 0..100, service, its field, the supported_features bit it needs or 0, the
# attributes bounding it). A dragged value is clamped to those bounds, as HA refuses one outside them.
LEVELS = {
    "fan": ("percentage", "fan.set_percentage", "percentage", 0, None),  # snapped to percentage_step, 0 is off
    "humidifier": ("humidity", "humidifier.set_humidity", "humidity", 0, ("min_humidity", "max_humidity")),
    "valve": ("current_position", "valve.set_valve_position", "position", 4, None),
}
LEVEL_TEXT = ("fan", "humidifier", "valve")
COLOUR_MODES = ("color_temp", "hs", "rgb", "rgbw", "rgbww", "xy")
# The parts a tile's `features` may name, the editor's ticks: the domains drawing it, the least tile size, what the
# entity must have (`color_modes`: one of these supported, `numeric`: a number state) and whether it is drawn unasked.
# Every other part (fan speed, modes, keypad, levels) is drawn whenever the entity supports it, never ticked off.
OPTIONAL_PARTS: dict[str, dict[str, Any]] = {
    # A light that lists no modes keeps its bar, as it always had; one listing only `onoff` has none.
    "brightness": {
        "domains": ("light",),
        "size": "2x1",
        "needs": {"color_modes": ("brightness", *COLOUR_MODES), "unlisted": True},
    },
    "color": {"domains": ("light",), "size": "2x1", "needs": {"color_modes": COLOUR_MODES}},
    "agenda": {"domains": ("calendar",), "size": "2x2", "needs": {}},
    "presence": {"domains": ("person",), "size": "2x1", "needs": {}},
    "arc": {"domains": ("sun",), "size": "2x2", "needs": {}},
    "list": {"domains": ("todo",), "size": "2x2", "needs": {}},
    "history": {"domains": None, "size": "2x2", "needs": {"numeric": True}},  # None: any domain the needs fit
    "robot": {"domains": tuple(robot.KEYS), "size": "2x2", "needs": {}},
    "status": {"domains": ("alarm_control_panel",), "size": "2x2", "needs": {}, "unasked": False},
    "forecast": {"domains": ("weather",), "size": "2x2", "needs": {}},
}
# A thermostat's domain: (its modes attribute, the service setting one, that service's field).
THERMOSTATS = {
    "climate": ("hvac_modes", "set_hvac_mode", "hvac_mode"),
    "water_heater": ("operation_list", "set_operation_mode", "operation_mode"),
}
CODE_DIGITS = 6  # 1 + 6 digits stays exact in the panel's float32 state
MAX_OPTIONS = 12
# A colour card: three white temperatures (K) and six hues (HA's hs_color, full saturation).
KELVIN = (2700, 4000, 6500)
HUES = (0, 30, 60, 120, 220, 280)
# The glass's own texts in English, for a compile without HA; async_texts() reads HA's language.
_EN = json.loads((Path(__file__).parent / "translations" / "en.json").read_text("utf-8"))
TEXTS: dict[str, str] = _EN["config_panel"]["panel"]


def default_kind(domain: str) -> str:
    if domain in OWN_KIND:
        return OWN_KIND[domain]
    if domain in TOGGLE_DOMAINS:
        return "toggle"
    if domain in BUTTON_DOMAINS:
        return "button"
    return "sensor"


def _supports(entity: Entity | None, bit: int) -> bool:
    """Whether the entity's supported_features has `bit`."""
    features = entity.attributes.get("supported_features") if entity else None
    return isinstance(features, int) and not isinstance(features, bool) and bool(features & bit)


def part_offered(feature: str, entity: Entity, size: str) -> bool:
    """Whether a tile of `size` can draw `feature` (OPTIONAL_PARTS) for `entity`, asked or not."""
    part = OPTIONAL_PARTS[feature]
    if part["domains"] is not None and entity.domain not in part["domains"]:
        return False
    if SIZES.index(size) < SIZES.index(part["size"]):
        return False
    needs = part["needs"]
    modes = entity.attributes.get("supported_color_modes")
    if "color_modes" in needs and not (
        set(modes) & set(needs["color_modes"]) if modes else needs.get("unlisted", False)
    ):
        return False
    return not needs.get("numeric") or _numeric(entity)


def _part(b: Build, feature: str) -> bool:
    """Whether this tile draws `feature`: offered, and asked for (`features`), or unasked when the spec names none."""
    if not part_offered(feature, b.entity, b.size):
        return False
    asked = b.opts.get("features")
    return feature in asked if asked is not None else OPTIONAL_PARTS[feature].get("unasked", True)


def _leveled(entity: Entity) -> bool:
    """Whether the entity has a level bar: its domain has one, it reports the level and supports setting it."""
    level = LEVELS.get(entity.domain)
    return (
        level is not None
        and entity.attributes.get(level[0]) is not None
        and (not level[3] or _supports(entity, level[3]))
    )


def default_size(kind: str, entity: Entity | None = None) -> str:
    attrs = entity.attributes if entity else {}
    if kind == "cover":
        return SIZES[sum(attrs.get(a) is not None and _supports(entity, bit) for a, bit in _COVER_ATTRS)]
    if entity is not None and kind in ("fan", "toggle") and _leveled(entity):
        return "2x1"
    if kind in ("energy", "energy_today", "camera") or (
        kind == "sensor" and entity is not None and entity.domain in CARD_DOMAINS
    ):
        return "2x2"
    return "2x1" if kind in ("climate", "media", "weather", "number", "vacuum", "timer") else "1x1"


@dataclass
class Entity:
    """What the compiler knows of an entity when it compiles."""

    entity_id: str
    name: str
    icon: str | None = None
    device_class: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)
    state: str | None = None  # as HA has it now, where the compiler was given it
    state_names: dict[str, str] = field(default_factory=dict)  # HA's words for its own states (its translation_key)
    device_id: str | None = None  # the device it belongs to, where it has one
    made_for: Any = None  # what Home Assistant's registry says it can do: a saved tile is made for that (HA-311)
    device: str | None = None  # that device's name as a person sees it (name_by_user, else name)

    @property
    def own(self) -> str | None:
        """The part of its name that is its own: what HA's friendly name says after the device's name ("Nozzle
        temperature" of "Workshop printer Nozzle temperature"). None where it has no device, its name does not begin
        with the device's, or nothing is left."""  # @req HA-211
        if not self.device or not self.name.startswith(f"{self.device} "):
            return None
        return self.name[len(self.device) + 1 :].strip() or None

    @property
    def domain(self) -> str:
        return self.entity_id.split(".", 1)[0]

    @classmethod
    def of(cls, state: Any) -> Entity:
        """An HA state as the compiler knows it."""
        attrs = dict(state.attributes)
        name = attrs.get("friendly_name") or state.entity_id
        return cls(state.entity_id, name, attrs.get("icon"), attrs.get("device_class"), attrs, state.state)


@dataclass
class Tile:
    """A compiled tile: its node, what it adds to the screen, and its sheet."""

    node: dict[str, Any]
    bindings: dict[str, Any] = field(default_factory=dict)
    actions: dict[str, Any] = field(default_factory=dict)
    rows: int = 1
    layers: list[dict[str, Any]] = field(default_factory=list)
    state: dict[str, Any] = field(default_factory=dict)
    goto: int | None = None  # a page tile: the spec page it shows
    size: str | None = None  # the size the spec asked for (or the entity's default), before a grid clamps it
    short: bool = False  # made smaller than asked: as asked it was taller than the glass shows at once
    fitted: str | None = None  # the size it's shown at when `short`
    low: int = 0  # in a document, its rows where a page is short of room; 0: always as many
    cut: bool = False  # its name is longer than the room it is given: the glass would end it in an ellipsis (HA-211)


@dataclass
class Build:
    """One tile's inputs: its id, entity, size, cells, the labels to show states in, the glass texts."""

    tid: str
    entity: Entity
    size: str
    width_mm: float
    name: str
    icon: str
    tap: Any = "toggle"
    touch: bool = True  # False: read-only, so no controls row
    labels: Callable[[str, str | None], dict[str, str]] = lambda _d, _c: {}
    temp_unit: str = "°C"
    texts: dict[str, str] = field(default_factory=lambda: dict(TEXTS))
    opts: dict[str, Any] = field(default_factory=dict)  # the spec's tile: page, min, max
    rows_fit: int = 99  # the rows the glass shows below a title
    plain: bool = False  # no room for a feature beside or below the name: the tile's tap does it, or its sheet
    page: bool = False  # alone on a glass wider than a round face (a focus page): a thermostat's page form, HA-46
    script: dict[str, Any] | None = None  # a script's own {service, fields} (calls.script_service), where HA has it
    dpi: int = 160
    room_mm: float = 0.0  # a focus page: the height between its bands, which its one tile fills
    card: bool = False  # on a dashboard card (HA-110): Home Assistant asks what a panel's own sheet would
    row_mm: float = 12.0  # the grid's row, and the gap between rows: what a picture's frame has to fill (HA-170)
    gap_mm: float = 2.0

    def __post_init__(self) -> None:
        self.name = icons.face(self.name)

    def key(self, name: str) -> str:
        return f"{self.tid}.{name}"

    @property
    def state_labels(self) -> dict[str, str]:
        return self.labels(self.entity.domain, self.entity.device_class) | self.entity.state_names

    @property
    def wide(self) -> bool:
        return self.size != "1x1"


# --- the components ------------------------------------------------------------------------

RADIUS = "2.5mm"  # a card's corners: the tile's, and every sheet's

CLASSES: dict[str, dict[str, Any]] = {
    "tile": {
        "background-color": "surface-1",
        "border-radius": RADIUS,
        "padding": "1.5mm",
        "states": {"pressed": {"background-color": "surface-2"}},
    },
    "chip": {"background-color": "surface-2", "border-radius": "3.75mm", "width": "7.5mm", "height": "7.5mm"},
    "glyph": {"font": "icon", "color": "muted"},
    # Lit: the glyph in the ground's colour on a circle of the state's colour, as the `ha` library's tile draws it.
    "lit": {"color": "bg"},
    "name": {"font": "label", "color": "fg"},
    # The state is the tile's news: `label`, not `caption`, so `muted` holds its 60 floor on `surface-1`.
    "state": {"font": "label", "color": "muted"},
    "big": {"font": "title", "color": "fg"},
    "step": {
        "background-color": "surface-2",
        "color": "fg",
        "font": "icon",
        "border-radius": "3.5mm",
        "width": "7mm",
        "height": "7mm",
        "states": {"pressed": {"background-color": "surface-3"}},
    },
    # A feature's key: 9 mm, as it is hit often (TOUCH.md), not HA's 42 px.
    "feature": {
        "background-color": "surface-2",
        "color": "fg",
        "font": "icon",
        "border-radius": "4.5mm",
        "width": "9mm",
        "height": "9mm",
        "states": {"pressed": {"background-color": "surface-3"}},
    },
    "head": {"border-radius": "2mm", "states": {"pressed": {"background-color": "surface-2"}}},
    "key": {
        "background-color": "surface-2",
        "color": "fg",
        "font": "label",
        "border-radius": "1.5mm",
        "height": "7mm",
        "states": {
            "pressed": {"background-color": "surface-3"},
            "checked": {"background-color": "accent", "background-opacity": 20},
        },
    },
    "glyph_key": {"font": "icon"},
    "dot": {"background-color": "fg", "border-radius": "1.25mm", "width": "2.5mm", "height": "2.5mm"},
    "rail": {"background-color": "surface-2", "border-radius": "2mm"},
    "fill": {"background-color": "accent", "border-radius": "2mm"},
    "fill_light": {"background-color": "light", "border-radius": "2mm"},
    "fill_shade": {"background-color": "shade", "border-radius": "2mm"},
    "trace": {"stroke-color": "accent", "stroke-width": 2},
    # The circle of a lit tile: its state's colour, whole (a 20 % tint left the glyph under Lc 45 in most looks).
    **{f"tone_{t}": {"background-color": t} for t in TONES},
}

SLIDER_SHARE = 0.45  # a slider beside a name: this share of the tile, so the name keeps the rest
_LIT = "{on == 1}"

# display-fleet UI-66: a panel announcing `while` draws `while` looks and ignores `states`; an older one, the reverse.
WHILE_CAP = "while"
# LVGL's state weights (LUMILANG_STATE_DRAGGING is LV_STATE_USER_1): the heavier wins; in `while` the later entry does.
_WEIGHT = {"checked": 0x01, "focused": 0x02, "pressed": 0x20, "disabled": 0x80, "dragging": 0x1000}


def _entries(states: Any, where: str) -> list[dict[str, Any]]:
    """`states` as `while` entries, lightest first; only `pressed` moved under `states`, so the rest snap."""
    if not isinstance(states, dict):
        _LOGGER.warning("%s: `states` is not a mapping; dropped", where)
        return []
    out = []
    for name, body in states.items():
        if name not in _WEIGHT:
            _LOGGER.warning("%s: `states.%s` is no state a panel knows; dropped", where, name)
        elif isinstance(body, dict) and body:
            out.append({"state": name, **body, **({} if name == "pressed" else {"duration": 0})})
    return sorted(out, key=lambda e: _WEIGHT[e["state"]])


def _merge(entries: list[dict[str, Any]], existing: Any) -> list[dict[str, Any]]:
    """`entries` before `existing`; a state `existing` already names takes both, its own keys winning."""
    rest = [e for e in existing if isinstance(e, dict)] if isinstance(existing, list) else []
    named = {e["state"]: i for i, e in enumerate(rest) if "state" in e}
    head = []
    for e in entries:
        if e["state"] in named:
            rest[named[e["state"]]] = {**e, **rest[named[e["state"]]]}
        else:
            head.append(e)
    return head + rest


def _body_as_while(body: dict[str, Any], entries: list[dict[str, Any]]) -> dict[str, Any]:
    """A class or style body with its `states` (as `entries`) written into its `while`."""
    if "states" not in body:
        return body
    out = {k: v for k, v in body.items() if k != "states"}
    if entries or "while" in out:
        out["while"] = _merge(entries, out.get("while"))
    return out


def _names(cls: Any) -> list[str]:
    """A node's classes where they are fixed; a class chosen by state can't be ranked ahead of time."""
    if isinstance(cls, str):
        return [cls]
    return [c for c in cls if isinstance(c, str)] if isinstance(cls, list) else []


def states_as_while(doc: dict[str, Any]) -> dict[str, Any]:
    """A document written with `states` (a screen file, an AI's, a stored one) for a panel announcing `while`.

    A node taking looks from several sources gets them all again on its own `while`, heaviest last, since
    LVGL ranked them by state across every class and its style while `while` layers class by class."""
    classes = doc.get("classes") if isinstance(doc.get("classes"), dict) else {}
    stated = {
        n: _entries(b["states"], f"class {n}") for n, b in classes.items() if isinstance(b, dict) and "states" in b
    }

    def node(v: Any) -> Any:
        if isinstance(v, list):
            return [node(x) for x in v]
        if not isinstance(v, dict):
            return v
        out = {k: node(x) for k, x in v.items() if k != "style"}
        style = v.get("style")
        own = _entries(style["states"], "a style") if isinstance(style, dict) and "states" in style else []
        sources = [stated[n] for n in _names(v.get("class")) if stated.get(n)] + ([own] if own else [])
        if isinstance(style, dict):
            out["style"] = (
                {k: x for k, x in style.items() if k != "states"} if len(sources) > 1 else _body_as_while(style, own)
            )
        elif "style" in v:
            out["style"] = style
        if len(sources) > 1:
            out["while"] = _merge(
                sorted((e for s in sources for e in s), key=lambda e: _WEIGHT[e["state"]]), out.get("while")
            )
        return out

    out = node({k: v for k, v in doc.items() if k != "classes"})
    if "classes" in doc:
        out["classes"] = {
            n: _body_as_while(b, stated.get(n, [])) if isinstance(b, dict) else b for n, b in classes.items()
        }
    return out


# The compiler's own classes, written once for panels announcing `while`.
WHILE_CLASSES = {n: _body_as_while(b, _entries(b["states"], n)) if "states" in b else b for n, b in CLASSES.items()}
# The kinds whose tap, release or setpoint asks their entity for a change, and so wait for it (waits.py).
WAIT_KINDS = ("toggle", "light", "button", "cover", "fan", "lock", "climate")  # climate: its setpoint keys (#126)
# `busy` (waits.py): 1, the chip breathes while the entity has not answered the tap; 2, it did not. A panel with
# `states` only has no `while`, so it shows neither. To `accent`: `accent-container` sat within WCAG 1.2 of a chip.
BUSY_LOOKS = [
    {
        "state": "{busy == 1}",
        "background-color": "accent",
        "duration": 700,
        "timing-function": "ease-in-out",
        "repeat": -1,
    },
    {"state": "{busy == 2}", "background-color": "danger", "duration": 150},
]
# A script tile's chip (RUN_COMPONENTS, HA-25) also breathes while `run` (its script is on): HA is working on it.
RUN_LOOKS = [{**BUSY_LOOKS[0], "state": "{run == 1}"}, *BUSY_LOOKS]


def _waited(v: Any, looks: list[dict[str, Any]]) -> Any:
    if isinstance(v, list):
        return [_waited(x, looks) for x in v]
    if not isinstance(v, dict):
        return v
    out = {k: _waited(x, looks) for k, x in v.items()}
    if isinstance(v.get("class"), list) and v["class"][:1] == ["chip"]:
        out["while"] = looks
    return out


def waited(components: dict[str, Any]) -> dict[str, Any]:
    """The components with the wait's look on every chip (a script's, RUN_COMPONENTS, its run's too): on the node,
    since a class's `$` is the global key, not the tile's."""
    return {n: _waited(c, RUN_LOOKS if n in RUN_COMPONENTS else BUSY_LOOKS) for n, c in components.items()}


def _by_tone(prefix: str) -> str:
    """The class for the entity's `tone`, halved: a class list holds 8 entries and the tones alone are 8."""
    names = [f"{prefix}_{t}" for t in TONES]
    return pick(cmp("tone", ">", 4), chain("tone", names[4:], 5), chain("tone", names[:4], 1))


_TONED = _by_tone("tone")
_LIT_GLYPH = "{tone > 0 ? 'lit' : ''}"
_OPEN = {"set": {"sheet": 1}}


def as_mdi(doc: dict[str, Any]) -> dict[str, Any]:
    """`doc` for a panel with MDI built-ins (UI-63): each glyph label an `mdi:` image, tinted as it was coloured."""
    classes = doc.get("classes") or {}
    for name in ("glyph", "lit"):
        if name in classes and "color" in classes[name]:
            classes[name] = {**classes[name], "tint": classes[name]["color"]}

    def walk(v: Any) -> Any:
        if isinstance(v, list):
            return [walk(x) for x in v]
        if not isinstance(v, dict):
            return v
        cls = v.get("class")
        if v.get("type") == "label" and isinstance(cls, list) and "glyph" in cls and "text" in v:
            rest = {k: x for k, x in v.items() if k not in ("type", "text")}
            return {
                **rest,
                "type": "image",
                "src": ({"$": lone} if (lone := lone_key(v["text"])) else v["text"]),
                "alt": "icon",
            }
        return {k: walk(x) for k, x in v.items()}

    return walk(doc)


def _chip(icon: Any = None, toned: bool = True, opens: bool = False) -> dict[str, Any]:
    """The icon in a circle, in the colour of the entity's state (`tone`) when it has one."""
    glyph = {"type": "label", "class": ["glyph", *([_LIT_GLYPH] if toned else [])], "text": icon or {"param": "icon"}}
    tap = {"id": "more", "on": {"tap": _OPEN}} if opens else {}
    return {
        "type": "col",
        "class": ["chip", *([_TONED] if toned else [])],
        **tap,
        "justify": "center",
        "align": "center",
        "children": [glyph],
    }


def _texts(
    state: bool = True, top: Any = None, bottom: Any = None, reading: bool = False, wraps: bool = False
) -> dict[str, Any]:
    """The name over the state; `reading`: the state is a value that leads the tile, one line of `title`."""
    # A name or a track title takes `lines` (2 where the tile holds them); a reading's name one, beside its big value,
    # unless it `wraps`: a sensor's tile gives a cut name its second line before it ends in an ellipsis  @req HA-211
    lines = {"param": "lines"} if wraps or not reading else 1
    kids = [
        {
            "type": "label",
            "class": "name",
            "width": "fill",
            "max-lines": lines,
            "text-overflow": "ellipsis",
            "text": top or {"param": "name"},
        }
    ]
    if state:
        kids.append({"type": "label", "class": "big" if reading else "state", "width": "fill", "text": bottom or {"param": "say"}})
    return {"type": "col", "width": "fill", "justify": "center", "gap": "0.5mm", "children": kids}


def _row(*children: dict[str, Any], **props: Any) -> dict[str, Any]:
    return {"type": "row", "gap": "2mm", "align": "center", **props, "children": list(children)}


def _tile(*children: dict[str, Any], tall: bool = False, **props: Any) -> dict[str, Any]:
    if tall:
        return {"type": "col", "class": "tile", "gap": "2mm", **props, "children": list(children)}
    return _row(*children, **{"class": "tile", **props})


def _featured(
    chip: dict[str, Any] | None,
    *features: dict[str, Any],
    top: Any = None,
    bottom: Any = None,
    end: tuple[dict[str, Any], ...] = (),
    beside: bool = False,
    **head: Any,
) -> dict[str, Any]:
    """HA's tile with features: the name row (taking `head`'s tap), each feature full width below it; or,
    `beside`, the features after the name in one row, a slider kept to 45 % so the name keeps the rest.
    No `chip`: a card's, which is pressed."""
    texts = _texts(top=top, bottom=bottom)
    row = _row(
        *((chip, texts) if chip else (_by_pressed_chip(texts),)),
        *end,
        width="fill",
        **({"id": "head", "class": "head", **head} if head else {}),
    )
    if not beside:
        return _tile(row, *features, tall=True)
    return _tile(row, *(_narrow(f) for f in features))


ROW_KEY = "8.5mm"
_VOLUME = {"type": "label", "class": "glyph_key", "text": icons.glyph("speaker-high")}


def _narrow(feature: dict[str, Any]) -> dict[str, Any]:
    """A feature beside the name: a slider 45 % wide, a row of keys as wide as its keys."""
    if feature.get("class") == "rail":
        return {**feature, "width": f"{SLIDER_SHARE:.0%}"}
    # A key beside the name is 8.5 mm: a 12 mm row less its padding leaves 9 mm, which rounds a 9 mm key's last
    # pixel off on a 3.5" glass (uicheck TOUCH-16). Still above TOUCH.md's 6.5 mm.
    kids = [
        {**k, "width": "12mm"}
        if k.get("class") == "big"
        else {**k, "width": ROW_KEY, "height": ROW_KEY}
        if k.get("class") == "feature"
        else k
        for k in feature.get("children", [])
    ]
    return {k: v for k, v in feature.items() if k != "width"} | ({"children": kids} if kids else {})


def _rail(key: str, fill: Any = "fill", **props: Any) -> dict[str, Any]:
    """A horizontal drag bar writing `key` from the params `lo` to `hi`, reporting it on release."""
    part = {"set": key, "min": {"param": "lo"}, "max": {"param": "hi"}, "step": {"param": "step"}}
    width = calc(f"({key} - lo) * 100 / (hi - lo) * 1%")
    return {
        "type": "box",
        "id": key,
        "class": "rail",
        "width": "fill",
        "height": "9mm",
        **props,
        "drag": {"x": part},
        "on": {"drag-end": key},
        "children": [{"type": "box", "class": fill, "height": "fill", "width": width}],
    }


def _key(nid: str, glyph: Any, tap: Any) -> dict[str, Any]:
    # "{pp}" is a binding (the play/pause glyph by state), not a glyph name.
    text = icons.glyph(glyph) if isinstance(glyph, str) and not glyph.startswith("{") else glyph
    return {"type": "button", "id": nid, "class": "feature", "text": text, "on": {"tap": tap}}


def _keys(*keys: dict[str, Any]) -> dict[str, Any]:
    """Feature keys spread across the tile."""
    kids = [keys[0]]
    for k in keys[1:]:
        kids += [{"type": "spacer"}, k]
    return _row(*kids, width="fill")


def _setpoint(op: str) -> dict[str, Any]:
    # set + emit: the number moves at once, and the emit reports the value it set.
    return _key(
        "down" if op == "-" else "up",
        "minus" if op == "-" else "plus",
        {"set": {"sp": calc(f"clamp(sp {op} step, lo, hi)")}, "emit": "sp"},
    )


_NAMED = {"name": None, "icon": None, "lines": 1, "say": "{txt}"}
_RANGE = {"lo": 0, "hi": 100, "step": 1}
_CLIMATE = {**_NAMED, "step": 0.5, "lo": 7, "hi": 35, "now": "{now}"}
_PARTED = {"num": "{num}", "unit": "{unit}", "none": 0}
# A name on two lines of `label` (14 px) over the state's line of `label`, with the 0.5 mm between them.
NAME_TWO_LINES_PX = 52
# The `label` role's size on the glass (lumilang SPEC.md font roles), and a wide glyph's advance as a share of it: a
# word measured with them is never wider than drawn, so a second name line is given only where no word breaks across it.
LABEL_PX = 14
GLYPH_EM = 0.62
# The average advance of a name's letters as a share of the `label` size: what a name of this many letters takes, to
# tell a name that is cut from one that is not (a name's widest word is GLYPH_EM's concern, not this one).
NAME_EM = 0.5
# A one-row tile's room inside its padding (spec.ROW_H less twice TILE_PAD; tests/test_faults_real_ha.py holds them
# equal), and what a name over a big value (the time over its date) needs of it, measured in the editor's preview: at
# 96 dpi the 34 px clip the name's top and the date's foot by about 3 px, at 104 dpi (36.9 px) both stand whole. A
# glass of fewer dots per inch leaves the big value out (the tile reads as its name over its state) and the clock its
# date.
ROW_INNER_MM = 9.0
READING_PX = 36
_TRANSPORT = _keys(_key("prev", "skip-back", "prev"), _key("pp", "{pp}", "pp"), _key("next", "skip-forward", "next"))
_TAP = {"checked": _LIT, "on": {"tap": "tap"}}
_STOP_MARK = {"type": "box", "width": "3mm", "height": "3mm"}  # the icon font has no stop sign: a square
_STOP_MARK |= {"style": {"background-color": "fg", "border-radius": "0.5mm"}}
_HALT = {"type": "col", "id": "halt", "class": "feature", "justify": "center", "align": "center"}
_HALT |= {"children": [_STOP_MARK], "on": {"tap": "halt"}, "hidden": "{no_halt > 0}"}  # it cannot be stopped


def _across(*parts: dict[str, Any]) -> dict[str, Any]:
    """A dashboard card's row of controls, sharing its whole width as Home Assistant's tile features do."""
    return _row(*({**p, "width": "fill"} for p in parts), width="fill")


def _mark(nid: str, name: str, emits: str, **props: Any) -> dict[str, Any]:
    """A key with a symbol of Home Assistant's own, which the text of a button has no glyph for."""
    image = {"type": "image", "src": f"mdi:{name}", "alt": name, "tint": "fg", "width": "5mm", "height": "5mm"}
    key = {"type": "col", "id": nid, "class": "feature", "justify": "center", "align": "center", **props}
    return key | {"children": [image], "on": {"tap": emits}}


_SHUTTER = _across(_mark("raise", "arrow-up", "raise"), _HALT, _mark("lower", "arrow-down", "lower"))
_PLAYER = _across(_key("prev", "skip-back", "prev"), _key("pp", "{pp}", "pp"), _key("next", "skip-forward", "next"))
CARD_MODES = 4  # a card's thermostat shows this many modes as keys; with more, the last key opens the dialog with all
MODE_ORDER = ("off", "heat", "cool", "heat_cool", "auto", "dry", "fan_only")  # the same places on every card


def _mode(i: int, off: bool = False) -> dict[str, Any]:
    """The key of mode `i`; the first one twice, since "off" is chosen in grey and not in the accent's colour."""
    key = {"type": "button", "id": f"mode{i}", "class": "key", "width": "fill", "text": {"param": f"m{i}"}}
    key |= {"on": {"tap": f"o{i}"}, "checked": f"{{sel == {i}}}", "hidden": f"{{modes < {i + 1}}}"}
    if off:
        return key | {"id": "mode_off", "class": "key_off", "hidden": "{has_off == 0}"}
    return key if i else key | {"hidden": "{has_off > 0 || modes < 1}"}


# What only a dashboard card's tiles wear (HA-110).
CARD_LOOKS: dict[str, dict[str, Any]] = {
    "rail": {**CLASSES["rail"], "background-color": "accent_tint"},  # the filling's colour, pale, as Home Assistant's
    "rail_light": {**CLASSES["rail"], "background-color": "light_tint"},
    "rail_shade": {**CLASSES["rail"], "background-color": "shade_tint"},
    "track": {"background-color": "muted", "border-radius": "3mm", "width": "10.5mm", "height": "5.4mm"},
    "track_on": {"background-color": "accent"},
    "knob": {"background-color": "surface-1", "border-radius": "2.1mm", "width": "4.2mm", "height": "4.2mm"},
    "grip": {"background-color": "surface-1", "border-radius": "0.5mm", "width": "1mm", "height": "4.6mm"},
    "grip_low": {"background-color": "muted"},
    "low": {"background-opacity": 0},
    "key_off": {
        **CLASSES["key"],
        "states": {**CLASSES["key"]["states"], "checked": {"background-color": "muted", "color": "surface-1"}},
    },
}
# ... by whether the page's engine reads `while`.
CARD_WEAR = {
    False: CARD_LOOKS,
    True: {n: _body_as_while(c, _entries(c["states"], n)) if "states" in c else c for n, c in CARD_LOOKS.items()},
}
_MORE = {"on": {"tap": "more"}}  # Home Assistant's own dialog for the device (card.py)
# A light's switch as everybody knows it, where the card is wide enough for one beside the name.
_SWITCH = {
    "type": "col",
    "id": "switch",
    "width": "12mm",
    "height": "9mm",
    "justify": "center",
    "align": "center",
    "hidden": "{narrow > 0}",
    **_TAP,
    "children": [
        _row(
            {"type": "box", "width": calc("0.6mm + on * 5.1mm"), "height": "1mm"},
            {"type": "box", "class": "knob"},
            **{"class": ["track", pick(cmp("on", "==", 1), "track_on")], "gap": 0},
        )
    ],
}


def _pressed_chip() -> dict[str, Any]:
    """The icon that switches, as on Home Assistant's own tile: its circle in a place a finger hits."""
    place = {"type": "col", "id": "power", "width": "9mm", "height": "9mm", "justify": "center", "align": "start"}
    return {**place, **_TAP, "children": [_chip()]}


def _by_pressed_chip(texts: dict[str, Any]) -> dict[str, Any]:
    """The name right of that icon, where it stands beside every other: the finger's place is wider than the circle."""
    return _row(_pressed_chip(), texts, gap="0.7mm", width="fill")


def _card_rail(key: str, fill: Any, closes: bool = False, rail: Any = "rail") -> dict[str, Any]:
    """Home Assistant's slider: filled up to its grip, which stays in sight at the low end. `closes`: a blind's,
    filled as far as the blind covers the window."""
    share = f"(hi - {key}) * 100 / (hi - lo)" if closes else f"({key} - lo) * 100 / (hi - lo)"
    least = Expr(f"{key} >= hi" if closes else f"{key} <= lo")
    part = {"set": key, "min": {"param": "lo"}, "max": {"param": "hi"}, "step": {"param": "step"}}
    grip = {"type": "box", "class": ["grip", pick(least, "grip_low")]}
    filled = {"type": "row", "class": [fill, pick(least, "low")], "height": "fill", "justify": "end", "align": "center"}
    filled |= {"width": calc(f"(({share}) * 0.92 + 8) * 1%"), "gap": "1.4mm", "children": [grip, {"type": "box"}]}
    return {
        "type": "box",
        "id": key,
        "class": rail,
        "width": "fill",
        "height": "9mm",
        "drag": {"x": {**part, **({"direction": "to-left"} if closes else {})}},
        "on": {"drag-end": key},
        "children": [filled],
    }


# A level in words follows the finger: `lvl` is what the slider shows, `pct` the percent sign as the language sets it.
_LEVEL = "{live > 0 && lvl > 0 ? fixed(lvl, 0) : ''}{live > 0 && lvl > 0 ? pct : txt}"
_POSITION = "{lvl > 0 ? word : txt}{lvl > 0 ? ' · ' : ''}{lvl > 0 ? fixed(lvl, 0) : ''}{lvl > 0 ? pct : ''}"


# The setpoint, its decimals fixed by `step` so the number keeps its place (SPEC.md UI-7); the state line says °C.
_SP = {
    "type": "label",
    "class": "big",
    "width": "fill",
    "text-align": "center",
    "text": "{sp}",
}
_CAPTION = {"type": "label", "class": "state", "width": "12mm"}
# A card's thermostat: the target between its keys, by name and with its unit. One that keeps a range, or is off and
# has no target, shows that and no keys (`one` 0): a number to step from would be made up.
_CARD_CLIMATE = {
    **_CLIMATE,
    "digits": 1,
    "label": "",
    "l_low": "",
    "l_high": "",
    "narrow": 0,
    "modes": 0,
    "has_off": 0,
    "more": 0,
}
_CARD_CLIMATE |= {f"m{i}": "" for i in range(CARD_MODES)}
_TARGET_TEXT = {"type": "label", "width": "fill", "text-align": "center"}


def _bound_keys(key: str, least: str, most: str) -> dict[str, Any]:
    """One end of the range a thermostat keeps, between its keys: it never passes the other end."""

    def step(op: str) -> dict[str, Any]:
        tap = {"set": {key: calc(f"clamp({key} {op} step, {least}, {most})")}, "emit": key}
        return {**_key(f"{key}_{'down' if op == '-' else 'up'}", "minus" if op == "-" else "plus", tap), "width": "9mm"}

    said = {"type": "col", "width": "fill", "gap": 0, "children": [
        {**_TARGET_TEXT, "style": {"font": "caption", "color": "muted"}, "text": {"param": f"l_{key}"}},
        {**_TARGET_TEXT, "style": {"font": "label", "color": "fg"}, "text": f"{{fixed({key}, digits)}}{{unit}}"},
    ]}  # fmt: skip
    return _row(step("-"), said, step("+"), gap="0.5mm")


_ENDS = {
    **_across(_bound_keys("low", "lo", "high"), _bound_keys("high", "low", "hi")),
    "hidden": "{two == 0 || narrow > 0}",
}
# Four keys leave no room for two numbers on a narrow card: one key shows both and opens Home Assistant's dialog.
_ENDS_NARROW = {"type": "button", "id": "ends", "class": "key", "width": "fill", "height": "9mm"}
_ENDS_NARROW |= {"text": "{aim}", "on": {"tap": "more"}, "hidden": "{two == 0 || narrow == 0}"}
_ONE_TARGET = "{one > 0 ? fixed(sp, digits) : aim}{one > 0 ? unit : ''}"
_TARGET = _across(
    {**_setpoint("-"), "hidden": "{one == 0}"},
    {
        "type": "col",
        "gap": 0,
        "children": [
            {**_TARGET_TEXT, "style": {"font": "caption", "color": "muted"}, "text": {"param": "label"}},
            {
                **_TARGET_TEXT,
                "style": {"font": "body", "color": "fg"},
                "text": _ONE_TARGET,
            },
        ],
    },
    {**_setpoint("+"), "hidden": "{one == 0}"},
)
_TARGET["hidden"] = "{two > 0}"
_TITLE = "{title}"
_TXT = "{txt}"


def _two_digits(key: str) -> list[dict[str, Any]]:
    """A number below 100 in two digits: a "0" before it while it is below 10."""
    zero = {"type": "label", "class": "big", "text": "0", "hidden": calc(f"{key} >= 10")}
    return [zero, {"type": "label", "class": "big", "text": read(key)}]


# The clock tile's time, HH:MM, from the panel's own clock (UI-89, HA-40): Home Assistant sends no time, only the zone.
_HHMM = _row(*_two_digits("g.time.hour"), {"type": "label", "class": "big", "text": ":"}, *_two_digits("g.time.minute"))
_HHMM |= {"gap": 0, "width": "fill"}
_SYNCED = "{g.time.valid}"  # dashes until the panel's clock has the time


# A week's geometry: a day's column holds "-12°" in `caption` (px, as text is); the weather now beside the days.
WEEK = {"day_px": 40, "gap_mm": 0.5, "now_mm": 20.0, "pad_mm": float(CLASSES["tile"]["padding"].removesuffix("mm"))}
DAY_GAP = WEEK["gap_mm"]
# A day's name and low quiet, its high plain; its bar on a track, a dot kept inside it. Styles, not classes: only a
# week's document carries them. The bar in pixels, as the text beside it is: millimetres are a round AMOLED's height.
_DAY = {"type": "label", "width": "fill", "text-align": "center", "style": {"font": "caption", "color": "muted"}}
# One column a day: its name, sky, high, bar and low; `i` past the days the tile holds is hidden (`shown`).
_WEEK = {
    "type": "row",
    "width": "fill",
    "height": "fill",
    "gap": f"{DAY_GAP}mm",
    "children": [
        {
            "type": "repeat",
            "count": forecasts.MAX_DAYS,
            "binding": {
                n: {"$": p}
                for n, p in zip(("day", "sky", "high", "low", "mid", "tall", "has"), forecasts.PARTS, strict=True)
            },
            "children": [
                {
                    "type": "col",
                    "width": "fill",
                    "height": "fill",
                    "align": "center",
                    "gap": "0.5mm",
                    "hidden": "{i >= shown}",
                    "children": [
                        {**_DAY, "text": "{day}"},
                        {"type": "label", "class": ["glyph"], "text": "{sky}", "hidden": "{has == 0}"},
                        {**_DAY, "style": {"font": "caption", "color": "fg"}, "text": "{high}"},
                        {
                            "type": "box",
                            "width": 12,
                            "height": "fill",
                            "padding": 6,
                            "style": {"background-color": "surface-2", "border-radius": 6},
                            "hidden": "{has == 0}",
                            "children": [
                                {
                                    "type": "box",
                                    "hidden": "{has < 2}",
                                    "style": {"background-color": "warn", "border-radius": 6},
                                    "width": 12,
                                    "min-height": 12,
                                    "height": "{tall * 1%}",
                                    "at": {"x": 50, "y": "{mid}"},
                                }
                            ],
                        },
                        {**_DAY, "text": "{low}"},
                    ],
                }
            ],
        }
    ],
}


def _thermostat(**props: Any) -> dict[str, Any]:
    """The name and state, the setpoint read at the end."""
    setpoint = {**_SP, "text": "{sp}°", "width": "15mm", "text-align": "end"}
    return {"params": _CLIMATE, "root": _tile(_chip(), _texts(), setpoint, **props)}


def _dimmer(opens: bool = False) -> dict[str, Any]:
    on = {"tap": "tap", "hold": _OPEN} if opens else {"tap": "tap"}
    rail = _rail("lvl", {"param": "fill"})
    return {
        "params": {**_NAMED, **_RANGE, "fill": "fill"},
        "root": _featured(_chip(opens=opens), rail, **{**_TAP, "on": on}),
    }


# A history card (HA-49). The finger writes `hr` (0-23) and `scrub` (1 while down) on the panel from the moment it
# lands (UI-91 `start: press`); the release puts both back and nothing is sent. Nothing the finger drives rebuilds: the
# bars read no finger key, a column behind them marks the hour, and every look it drives snaps (`duration: 0`) and shows
# through opacity, never `hidden`.
def _shown_while(cond: str, **style: Any) -> dict[str, Any]:
    return {**style, "opacity": 0, "while": [{"state": cond, "opacity": 100, "duration": 0}]}


_SCRUB = "{scrub == 1}"
_HOUR_X = calc(f"(round(hr) + 0.5) * {100 / histories.HOURS:.4f}")


def _history_head(headline: bool = False) -> dict[str, Any]:
    """The card's header: the chip, name and reading, or under a finger that hour's line; `headline`, the reading in
    `numeral`, the area chart's."""
    texts = _texts(reading=True)
    if headline:
        texts["children"][1]["class"] = "headline"
    return {
        "type": "box",
        "width": "fill",
        "height": "11mm" if headline else f"{float(CLASSES['chip']['height'].removesuffix('mm')):g}mm",
        "padding": 0,
        "children": [
            _row(
                # A narrow or round glass gives the name and reading the chip's width.
                {**_chip(toned=False), "when": {"compact": {"hidden": True}, "round": {"hidden": True}}},
                texts,
                width="fill",
                height="fill",
                style={"while": [{"state": _SCRUB, "opacity": 0, "duration": 0}]},
            ),
            # One label an hour: a look may not read a repeat's `i`, and a class picked by the finger's hour rebuilds.
            *(
                {
                    "type": "label",
                    "class": "big",
                    "width": "fill",
                    "text-overflow": "ellipsis",
                    "max-lines": 1,
                    "at": {"x": 50, "y": 50},
                    "text": read(f"read{k}"),
                    "style": _shown_while(calc(f"round(hr) == {k}")),  # hr is -1 but under a finger
                    "when": {"compact": {"class": "name"}},  # "05:00 · 45 %" on a narrow glass's one line
                }
                for k in range(histories.HOURS)
            ),
        ],
    }


_HISTORY_HEAD = _history_head()
_HISTORY_GRAPH = {
    "type": "box",
    "id": "graph",
    "width": "fill",
    "height": "fill",
    "padding": 0,
    "drag": {
        "x": {"set": "hr", "min": 0, "max": histories.HOURS - 1, "step": 1},
        "start": "press",
        "pressed": "scrub",
        "release": "restore",
    },
    "children": [
        {
            "type": "box",
            "width": "4%",
            "height": "fill",
            "at": {"x": _HOUR_X, "y": 50},
            "style": _shown_while(_SCRUB, **{"background-color": "accent-container", "border-radius": "0.5mm"}),
        },
        {
            "type": "shapes",
            "width": "fill",
            "height": "fill",
            "children": [
                {
                    "type": "repeat",
                    "count": histories.HALF,
                    "binding": {"v": {"$": half}},
                    "children": [
                        {
                            "type": "box",
                            "width": "3%",
                            "height": "{v * 1%}",
                            "at": {
                                "x": calc(f"(i + {h * histories.HALF + 0.5}) * {100 / histories.HOURS:.4f}"),
                                "y": "{100 - v / 2}",
                            },
                            "style": {"background-color": "accent", "border-radius": "0.5mm"},
                        }
                    ],
                }
                for h, half in enumerate(("first", "second"))
            ],
        },
        {
            "type": "box",
            "width": "0.3mm",
            "height": "fill",
            "at": {"x": _HOUR_X, "y": 50},
            "style": _shown_while(_SCRUB, **{"background-color": "fg"}),
        },
    ],
}
_HISTORY_AXIS = _row(
    {"type": "label", "class": "state", "text": "{since}", "width": "fill"},
    {"type": "label", "class": "state", "text": {"param": "now"}},
    width="fill",
)
# The day's range under the graph and its change over the day: plain text, so a paper glass draws them flat.  @req HA-68
_HISTORY_STATS = _row(
    {"type": "label", "class": "state", "text": "{range}", "width": "fill", "max-lines": 1},
    {"type": "label", "class": "state", "text": "{change}", "max-lines": 1},
    width="fill",
    when={"compact": {"hidden": True}, "round": {"hidden": True}},  # a small face keeps its graph's height
)


# The card's other charts (HA-49 `chart`): the same hours and finger, the graph drawn another way. A height `v` is the
# hour's percent of the graph; `n` the next hour's, which a line runs to; the newest hour is the second half's last.
_HOUR_STEP = 100 / histories.HOURS
_NEWEST = f"i == {histories.HALF - 1}"


def _hours(half: int, offset: float, index: str = "i") -> str:
    """Hour `index` of half `half`, `offset` hours on, as an x in percent of the graph."""
    return calc(f"({index} + {half * histories.HALF + offset}) * {_HOUR_STEP:.4f}")


def _halves(*shapes_of: Any, index_name: str | None = None, with_next: bool = False) -> list[dict[str, Any]]:
    """A repeat over each half's hours; `shapes_of(half)` gives the shapes of the half numbered `half`."""
    return [
        {
            "type": "repeat",
            "count": histories.HALF,
            **({"as": index_name} if index_name else {}),
            "binding": {"v": {"$": name}, **({"n": {"$": histories.NEXT[half]}} if with_next else {})},
            "children": [shape for make in shapes_of for shape in make(half)],
        }
        for half, name in enumerate(("first", "second"))
    ]


def _shapes(*children: Any) -> dict[str, Any]:
    return {"type": "shapes", "width": "fill", "height": "fill", "children": list(children)}


_RULE = {"type": "box", "class": "chart_rule", "width": "100%", "height": "0.25mm"}
_LINE_Y = "(96 - {} * 0.9)"  # a height to a y, kept off both edges so the stroke and the dot stay whole


def _line_segment(half: int) -> list[dict[str, Any]]:
    """Hour to next hour: the fill under it, then the stroke; the newest hour has no next."""
    x_from, x_to = _hours(half, 0.5, "hour"), _hours(half, 1.5, "hour")
    y_from, y_to = calc(_LINE_Y.format("v")), calc(_LINE_Y.format("n"))
    hidden = {"hidden": calc(f"hour == {histories.HALF - 1}")} if half else {}
    return [
        {
            "type": "polygon",
            "class": "chart_area",
            **hidden,
            "points": [[x_from, y_from], [x_to, y_to], [x_to, 100], [x_from, 100]],
        },
        {"type": "line", "class": "chart_line", **hidden, "points": [[x_from, y_from], [x_to, y_to]]},
    ]


_CHART_GRAPHS: dict[str, list[dict[str, Any]]] = {
    # A thin line over a soft fill, the newest hour a ringed dot.
    "line": [
        _shapes(
            {**_RULE, "at": {"x": 50, "y": 99}},
            *_halves(_line_segment, index_name="hour", with_next=True),
            {
                "type": "repeat",
                "count": histories.HALF,
                "binding": {"v": {"$": "second"}},
                "children": [
                    {
                        "type": "box",
                        "class": "chart_dot",
                        "hidden": calc(f"i != {histories.HALF - 1}"),
                        "at": {"x": _hours(1, 0.5), "y": calc(_LINE_Y.format("v"))},
                    }
                ],
            },
        )
    ],
    # Bold rounded columns, the newest whole, the day's high marked by a rule and its value.
    "columns": [
        _shapes(
            {**_RULE, "at": {"x": 50, "y": 14}},
            *_halves(
                lambda half: [
                    {
                        "type": "box",
                        "class": pick(_NEWEST, "col_now", "col") if half else "col",
                        "width": "3.4%",
                        "height": calc("v * 0.86 * 1%"),
                        "at": {"x": _hours(half, 0.5), "y": calc("100 - v * 0.43")},
                    }
                ]
            ),
            {"type": "label", "class": "state", "text": "{high}", "at": {"x": 88, "y": 6}},
        )
    ],
    # A meter of ten cells an hour, lit up to the hour's height, the rest dim.
    "segments": [
        _shapes(
            *_halves(
                lambda half: [
                    {
                        "type": "box",
                        "class": pick(
                            f"v >= {cell * 10 + 5}",
                            Expr(pick(_NEWEST, "led_now", "led_on")[1:-1]) if half else "led_on",
                            "led_off",
                        ),
                        "width": "3.2%",
                        "height": "8%",
                        "at": {"x": _hours(half, 0.5), "y": round(100 - (cell + 0.5) * 10, 2)},
                    }
                    for cell in range(10)
                ]
            )
        )
    ],
    # A stepped area fading from the accent down, no rule or scale: the reading above it is the headline.
    "area": [
        _shapes(
            *_halves(
                lambda half: [
                    {
                        "type": "box",
                        "class": "area_fill",
                        "width": "4.2%",
                        "height": calc("v * 0.92 * 1%"),
                        "at": {"x": _hours(half, 0.5), "y": calc("100 - v * 0.46")},
                    },
                    {
                        "type": "box",
                        "class": "area_cap",
                        "width": "4.2%",
                        "height": "0.6mm",
                        "at": {"x": _hours(half, 0.5), "y": calc("100 - v * 0.92")},
                    },
                ]
            )
        )
    ],
}
CHART_CLASSES: dict[str, dict[str, Any]] = {
    "chart_line": {"stroke-color": "accent", "stroke-width": "0.6mm"},
    "chart_area": {"fill-color": "accent", "opacity": 22},
    "chart_dot": {
        "background-color": "accent",
        "border-radius": "1.5mm",
        "width": "3mm",
        "height": "3mm",
        "border-width": "0.6mm",
        "border-color": "fg",
    },
    "chart_rule": {"background-color": "outline"},
    "col": {"background-color": "accent", "opacity": 45, "border-radius": "1mm"},
    "col_now": {"background-color": "accent", "border-radius": "1mm"},
    "led_on": {"background-color": "accent", "opacity": 60, "border-radius": "0.4mm"},
    "led_now": {"background-color": "accent", "border-radius": "0.4mm"},
    "led_off": {"background-color": "outline", "opacity": 35, "border-radius": "0.4mm"},
    "area_fill": {"background-color": "accent", "gradient-to": "surface-1", "gradient-direction": "to-bottom"},
    "area_cap": {"background-color": "accent"},
    "headline": {"font": "numeral", "color": "fg"},
}


CHART_COMPONENTS = tuple(f"history_{chart}" for chart in _CHART_GRAPHS)
assert _CHART_GRAPHS.keys() == set(histories.CHARTS[1:]), "every chart but the default bars has its graph"


def _history_chart(chart: str) -> dict[str, Any]:
    """The history card drawing its hours as `chart`; the area's reading is its headline, with no range line."""
    graph = {
        **_HISTORY_GRAPH,
        "children": [_HISTORY_GRAPH["children"][0], *_CHART_GRAPHS[chart], _HISTORY_GRAPH["children"][-1]],
    }
    if chart != "area":
        return _tile(_HISTORY_HEAD, graph, _HISTORY_AXIS, _HISTORY_STATS, tall=True, gap="1mm")
    return _tile(_history_head(headline=True), graph, _HISTORY_AXIS, tall=True, gap="1mm")


_PRESENCE = _texts(state=False)
_PRESENCE["children"].append(
    _row(
        {"type": "label", "class": "state", "text": _TXT, "max-lines": 1, "text-overflow": "ellipsis"},
        {"type": "label", "class": "state", "text": "{dist}", "max-lines": 1},
        {
            "type": "label",
            "class": "state",
            "text": "{since}",
            "max-lines": 1,
            "when": {"compact": {"hidden": True}, "round": {"hidden": True}},
        },
        width="fill",
    )
)


# The sun's day (HA-71): a bar a two-hour slot, its height the sun's elevation in percent of the highest it gets here,
# and a line where the day stands now; rise and set under the ends, the day's length between.
_SUN_GRAPH = {
    "type": "box",
    "width": "fill",
    "height": "fill",
    "padding": 0,
    "children": [
        {
            "type": "shapes",
            "width": "fill",
            "height": "fill",
            "children": [
                {
                    "type": "repeat",
                    "count": daylight.SLOTS,
                    "binding": {"v": {"$": "arc"}},
                    "children": [
                        {
                            "type": "box",
                            "width": "5%",
                            "height": "{v * 1%}",
                            "at": {
                                "x": calc(f"(i + 0.5) * {100 / daylight.SLOTS:.4f}"),
                                "y": "{100 - v / 2}",
                            },
                            "style": {"background-color": "accent", "border-radius": "0.5mm"},
                        }
                    ],
                }
            ],
        },
        {
            "type": "box",
            "width": "0.3mm",
            "height": "fill",
            "at": {"x": calc(f"(now + 0.5) * {100 / daylight.SLOTS:.4f}"), "y": 50},
            "style": {"background-color": "fg"},
        },
    ],
}
_SUN_TIMES = _row(
    {"type": "label", "class": "state", "text": "{rise}", "width": "fill"},
    {
        "type": "label",
        "class": "state",
        "text": "{length}",
        "width": "fill",
        "text-align": "center",
        "when": {"compact": {"hidden": True}},
    },
    {"type": "label", "class": "state", "text": "{set}", "width": "fill", "text-align": "end"},
    width="fill",
)


# A to-do list (HA-70): a row an item, a circle ticked while it is done, its title and when it is due. The tap is an
# overlay of one box a row with its own verb (r0, r1, ...), so the screen declares every verb it may emit (HA-26).
def _todo_node(rows: int, tap: bool) -> dict[str, Any]:
    row = _row(
        {
            "type": "box",
            "class": "rail",
            "width": "4mm",
            "height": "4mm",
            "when": {"round": {"width": 18, "height": 18}},  # px: a round glass is a dense one, where mm run large
            "style": {
                "border-width": 1,
                "border-color": "fg",
                "while": [{"state": "{d == 1}", "background-color": "fg"}],
            },
        },
        {
            "type": "label",
            "class": "name",
            "text": "{what}",
            "width": "fill",
            "max-lines": 1,
            "text-overflow": "ellipsis",
        },
        {
            "type": "label",
            "class": "state",
            "text": "{due}",
            "max-lines": 1,
            "when": {"compact": {"hidden": True}},
        },
        width="fill",
        height="fill",
    )
    list_ = {
        "type": "col",
        "width": "fill",
        "height": "fill",
        "gap": "1mm",
        "children": [
            {
                "type": "repeat",
                "count": rows,
                "binding": {"what": {"$": "titles"}, "due": {"$": "due"}, "d": {"$": "done"}},
                "children": [row],
            }
        ],
    }
    taps = {
        "type": "col",
        "width": "fill",
        "height": "fill",
        "gap": "1mm",
        "at": {"x": 50, "y": 50},
        "children": [
            {"type": "box", "id": f"r{k}", "width": "fill", "height": "fill", "on": {"tap": {"emit": f"r{k}"}}}
            for k in range(rows)
        ],
    }
    body = {
        "type": "box",
        "width": "fill",
        "height": "fill",
        "padding": 0,
        "children": [list_, *([taps] if tap else [])],
    }
    head = _row({**_chip(toned=False), "when": {"round": {"hidden": True}}}, _texts(state=False), width="fill")
    return _tile(head, body, tall=True, gap="1mm")


TODO_ROWS = (2, 5)


# A vacuum or lawn mower (HA-75): its state, its battery, and, where it can, keys that start, pause and dock it.
_ROBOT_KEYS = (("go", "play"), ("stop", "pause"), ("dock", "house"))


def _robot_node(keys: bool) -> dict[str, Any]:
    head = _row({**_chip(), "when": {"round": {"hidden": True}}}, _texts(reading=True, bottom="{state}"), width="fill")
    level = _row(
        {"type": "label", "class": "state", "text": {"param": "l_battery"}},
        {"type": "label", "class": "name", "text": "{battery}", "width": "fill", "max-lines": 1},
        width="fill",
        hidden="{lean > 0}",  # two rows of room: the keys take the one below the head
    )
    keyrow = _keys(*({**_key(n, g, n), "hidden": calc(f"no_{n} > 0")} for n, g in _ROBOT_KEYS))
    return _tile(head, level, *([keyrow] if keys else []), tall=True, gap="1mm")


# Today's energy (HA-73): four cells, each a label over its kWh; the values are four scalar texts.
def _energy_cell(part: str) -> dict[str, Any]:
    # A small face is a column of lines, each its label and its value: "11.3 kWh" in `title` is wider than half of it.
    return {
        "type": "col",
        "width": "fill",
        "justify": "center",
        "gap": "0.5mm",
        "when": {"compact": {"type": "row", "align": "center", "gap": "2mm"}},
        "children": [
            {"type": "label", "class": "state", "text": {"param": f"l_{part}"}, "width": "fill", "max-lines": 1},
            {
                "type": "label",
                "class": "big",
                "text": read(part),
                "width": "fill",
                "max-lines": 1,
                "when": {"compact": {"class": "name", "width": "hug"}},
            },
        ],
    }


# An alarm panel (HA-74): its state, who changed it, and, only where asked, keys that arm and disarm it. `keys` draws
# them, `code` says it needs a code and draws none; a panel never holds or sends a code.
ALARM_VERBS = (("arm_home", "alarm_arm_home", "armed_home"), ("arm_away", "alarm_arm_away", "armed_away"))
ALARM_DISARM = ("disarm", "alarm_disarm", "disarmed")


def _alarm_node(variant: str) -> dict[str, Any]:
    head = _row(
        {**_chip(), "when": {"round": {"hidden": True}}},
        _texts(reading=True, bottom="{state}"),
        width="fill",
    )
    by = _row(
        {"type": "label", "class": "state", "text": {"param": "l_by"}},
        {"type": "label", "class": "name", "text": "{by}", "width": "fill", "max-lines": 1},
        width="fill",
        # Gone where nobody is named; on two rows of room the keys or the note take its place below the head.
        hidden=f"{{lean > 0 || by == '{forecasts.DASH}'}}",
    )
    keys = [
        {
            "type": "button",
            "id": name,
            "class": "key",
            "width": "fill",
            "text": {"param": f"l_{name}"},
            "on": {"tap": name},
            **({"hidden": calc(f"no_{name} > 0")} if name != "disarm" else {}),
        }
        for name in ("arm_home", "arm_away", "disarm")
    ]
    tail = {
        "read": [],
        "keys": [_row(*keys, width="fill")],
        "code": [{"type": "label", "class": "state", "text": {"param": "note"}, "width": "fill", "max-lines": 2}],
    }[variant]
    return _tile(head, by, *tail, tall=True, gap="1mm")


# An agenda (HA-69): a calendar's coming events, a row each, when and what. A row past `shown` is hidden; the rows bind
# arrays of `shown`, so a short tile pays for the rows it draws.
AGENDA_ROWS = 5
_AGENDA_ROW = _row(
    {
        "type": "label",
        "class": "state",
        "text": "{when}",
        "width": 72,  # px, as the text is: "Mon 07:00"
        "max-lines": 1,
    },
    {
        "type": "label",
        "class": "name",
        "text": "{what}",
        "width": "fill",
        "max-lines": 1,
        "text-overflow": "ellipsis",
    },
    width="fill",
    hidden="{i >= shown}",
    when={"compact": {"type": "col", "align": "start", "gap": 0}},  # a small face stacks the time over the title
)
_AGENDA = {
    "type": "col",
    "width": "fill",
    "height": "fill",
    "gap": "1mm",
    "children": [
        {
            "type": "repeat",
            "count": AGENDA_ROWS,
            "binding": {"when": {"$": "starts"}, "what": {"$": "titles"}},
            "children": [_AGENDA_ROW],
        }
    ],
}


# A camera's picture on a panel that Home Assistant does not reach: the panel itself counts the seconds since the last
# answer for it (an image's `age`; an older firmware leaves the key at -1) and shows why in its place.  @req HA-170
_OLD, _FRESH = f"pic_age > {PICTURE_STAND_SECONDS}", f"pic_age <= {PICTURE_STAND_SECONDS}"


def _art(
    src: str = "art", on: str = "art_on", toned: bool = True, blank: bool = False, link: Any = None
) -> dict[str, Any]:
    """The chip, showing a player's cover in place of its glyph while it has one (`art_on`): HA's picture, fetched for
    the panel at the chip's size (camera_feed.py), clipped to the circle. One widget more than the chip. `blank`: an
    empty link (the feed has no picture from the camera) shows the glyph too. `link`: what the
    image shows, where that is not `src` as it is."""
    chip = _chip(toned=toned)
    cover = {
        "type": "image",
        "src": link or {"$": src},
        "alt": {
            "param": "name"
        },  # the placeholder draws it while the cover loads: the player's name, not an English word
        "fit": "cover",
        "radius": CLASSES["chip"]["border-radius"],
    }
    cover |= {
        "width": "fill",
        "height": "fill",
        "hidden": f"{{{on} == 0 || {src} == '' || {_OLD}}}" if blank else f"{{{on} == 0}}",
    } | ({"age": "pic_age"} if blank else {})
    shown = f"{{{on} == 1 && {src} != '' && {_FRESH}}}" if blank else f"{{{on} == 1}}"
    glyph = {**chip["children"][0], "hidden": shown}
    return {**chip, "children": [glyph, cover]}


# A camera (HA-170): its picture in a frame over the name and the state, or, where there is no room for a frame, in the
# chip's place; a tap opens it full screen where that shows more (`camera_opens`), else the tile is its `_still` twin,
# with no tap and no pressed look. The frame shows the reason (`why`) while there is no picture (`pic_on` 0).
def _why(since: str) -> list[dict[str, Any]]:
    """Why there is no picture: when the last new one came (`since`, camera_feed.async_bind), else `why`."""
    line = {"type": "label", "class": "state", "width": "fill", "text-align": "center"}
    return [
        line | {"text": f"{{{since}}}", "hidden": f"{{{since} == ''}}"},
        line | {"text": "{why}", "hidden": f"{{{since} != ''}}"},
    ]


# No link while the full-screen picture covers the tile: a hidden image is still fetched and keeps its frame, one with
# no link does neither. The panel loads four pictures at a time, so the full-screen one takes the tile's place.
_UNCOVERED = "{sheet == 1 ? '' : pic}"


def _camera_frame() -> dict[str, Any]:
    picture = {
        "type": "image",
        "src": _UNCOVERED,
        "alt": {"param": "name"},  # the placeholder draws it while the first frame loads: the camera's name
        "fit": "cover",
        "radius": RADIUS,
        "width": "fill",
        "height": "fill",
        "age": "pic_age",
        # No link: the feed has had no picture from the camera for a while. Old: the panel had no answer from the feed.
        "hidden": f"{{pic_on == 0 || pic == '' || {_OLD}}}",
    }
    reason = {
        "type": "col",
        "width": "fill",
        "height": "fill",
        "align": "center",
        "justify": "center",
        "gap": "1mm",
        "hidden": f"{{pic_on == 1 && pic != '' && {_FRESH}}}",
        "style": {"background-color": "surface-2", "border-radius": RADIUS},
        "children": [{"type": "label", "class": "glyph", "text": icons.glyph("camera")}, *_why("pic_since")],
    }
    return {"type": "col", "width": "fill", "height": "fill", "children": [picture, reason]}


def _camera_wide() -> dict[str, Any]:
    """The picture beside the name, as high as the row leaves it, with the reason's camera glyph in its place."""
    frame = _camera_frame()
    picture, reason = frame["children"]
    return {**frame, "width": "16mm", "children": [picture, {**reason, "children": reason["children"][:1]}]}


COMPONENTS: dict[str, dict[str, Any]] = {
    "camera_card": {
        "params": _NAMED,
        "root": _tile(_camera_frame(), _texts(), tall=True, gap="1mm", on={"tap": _OPEN}),
    },
    "camera_chip": {
        "params": _NAMED,
        "root": _tile(_art("pic", "pic_on", toned=False, blank=True, link=_UNCOVERED), _texts(), on={"tap": _OPEN}),
    },
    "camera_wide": {"params": _NAMED, "root": _tile(_camera_wide(), _texts(), on={"tap": _OPEN})},
    # Tappable: a tap asks for the opposite of `on` (the panel sends !checked as the value).
    "tile": {"params": _NAMED, "root": _tile(_chip(), _texts(), **_TAP)},
    "action": {"params": _NAMED, "root": _tile(_chip(toned=False), _texts(state=False), on={"tap": "tap"})},
    "info": {"params": _NAMED, "root": _tile(_chip(), _texts())},
    "readout": {"params": _NAMED, "root": _tile(_chip(toned=False), _texts())},
    # A tap opens the tile's sheet.
    "opener": {"params": _NAMED, "root": _tile(_chip(), _texts(), on={"tap": _OPEN})},
    # Locked (`on` 1), a tap asks first; unlocked, the tap's action locks.
    "guard": {
        "params": _NAMED,
        "root": _tile(_chip(), _texts(), on={"tap": {"set": {"sheet": "{on}"}, "emit": "tap"}}),
    },
    "dimmer": _dimmer(),
    "dimmer_more": _dimmer(opens=True),
    "setting": {"params": {**_NAMED, **_RANGE}, "root": _featured(_chip(toned=False), _rail("lvl"))},
    "trend": {
        "params": {**_NAMED, **_RANGE},
        "root": _tile(
            _chip(toned=False),
            _texts(reading=True),
            {
                "type": "line",
                "class": "trace",
                "width": f"{SLIDER_SHARE:.0%}",
                "height": "fill",
                "poc-trend": {"value": {"$": "val"}, "count": 24, "min": {"param": "lo"}, "max": {"param": "hi"}},
            },
        ),
    },
    "blind": {
        # Not `tilt`: a bare parameter name in an expr reads the parameter, not the state key.
        "params": {**_NAMED, **_RANGE, "fill": "fill", "pos_text": None, "tilt_text": None},
        "root": _featured(
            _chip(),
            _row({**_CAPTION, "text": {"param": "pos_text"}}, _rail("lvl", {"param": "fill"}), width="fill"),
            _row({**_CAPTION, "text": {"param": "tilt_text"}}, _rail("tilt", {"param": "fill"}), width="fill"),
            **_TAP,
        ),
    },
    # On a dashboard card (HA-110), Home Assistant's own arrangement: the name, then rows of controls across the card.
    # The name and the icon open Home Assistant's dialog; what moves something is a key, a switch or a slider, and only
    # a light's or a switch's icon acts, as it does there.
    "card_tile": {
        "params": {**_NAMED, "narrow": 0},
        "root": _tile(_by_pressed_chip({**_texts(), "id": "head", **_MORE}), _SWITCH),
    },
    "card_dimmer": {
        "params": {**_NAMED, **_RANGE, "fill": "fill", "rail": "rail", "narrow": 0, "live": 0},
        "root": _featured(
            None,
            _card_rail("lvl", {"param": "fill"}, rail={"param": "rail"}),
            bottom=_LEVEL,
            end=(_SWITCH,),
            **_MORE,
        ),
    },
    "card_blind": {"params": {**_NAMED, "no_halt": 0}, "root": _featured(_chip(), _SHUTTER, **_MORE)},
    "card_blind_rail": {
        "params": {**_NAMED, **_RANGE, "no_halt": 0},
        "root": _featured(
            _chip(),
            _SHUTTER,
            _card_rail("lvl", "fill_shade", closes=True, rail="rail_shade"),
            bottom=_POSITION,
            **_MORE,
        ),
    },
    "card_climate": {"params": _CARD_CLIMATE, "root": _featured(_chip(), _TARGET, _ENDS, _ENDS_NARROW, **_MORE)},
    "card_climate_modes": {
        "params": _CARD_CLIMATE,
        "root": _featured(
            _chip(),
            _TARGET,
            _ENDS,
            _ENDS_NARROW,
            _row(
                _mode(0, off=True),
                *(_mode(i) for i in range(CARD_MODES)),
                _mark("modes", "dots-horizontal", "more", width="fill", hidden="{more == 0}"),
                width="fill",
            ),
            **_MORE,
        ),
    },
    "card_media": {"params": _NAMED, "root": _featured(_art(), _PLAYER, **_MORE)},
    "card_media_volume": {
        "params": {**_NAMED, **_RANGE},
        "root": _featured(
            _art(),
            _PLAYER,
            _row({**_VOLUME, "class": "glyph"}, _card_rail("vol", "fill"), width="fill"),
            **_MORE,
        ),
    },
    # A 2x1 blind: position and tilt side by side in one feature row, so tilt survives two rows of room.
    "blind_pair": {
        "params": {**_NAMED, **_RANGE, "fill": "fill", "pos_text": None, "tilt_text": None},
        "root": _featured(
            _chip(),
            _row(
                {**_CAPTION, "text": {"param": "pos_text"}},
                _rail("lvl", {"param": "fill"}),
                {**_CAPTION, "text": {"param": "tilt_text"}},
                _rail("tilt", {"param": "fill"}),
                width="fill",
            ),
            **_TAP,
        ),
    },
    "thermostat": _thermostat(),
    # Where no keys fit beside or below the name: the setpoint read here, set in the sheet a tap opens.
    "thermostat_more": _thermostat(on={"tap": _OPEN}),
    "climate": {
        "params": _CLIMATE,
        "root": _featured(_chip(opens=True), _row(_setpoint("-"), _SP, _setpoint("+"), width="fill")),
    },
    # Read-only: what is playing, one row.
    "playing": {"params": _NAMED, "root": _tile(_art(), _texts(top=_TITLE))},
    # A 1x1 player: its cover, what plays, and play/pause; a tap on the tile turns it on or off.
    "media_compact": {
        "params": _NAMED,
        "root": _tile(_art(), _texts(top=_TITLE), _key("pp", "{pp}", "pp"), **_TAP),
    },
    "media": {"params": _NAMED, "root": _featured(_art(), _TRANSPORT, top=_TITLE)},
    "media_tall": {
        "params": {**_NAMED, **_RANGE},
        # The volume says what it is: the speaker's glyph before the slider.
        "root": _featured(_art(), _TRANSPORT, _row(_VOLUME, _rail("vol"), width="fill"), top=_TITLE),
    },
    "vacuum": {
        "params": _NAMED,
        "root": _featured(
            _chip(), _keys(_key("go", "play", "go"), _key("stop", "pause", "stop"), _key("dock", "house", "dock"))
        ),
    },
    "timer": {
        "params": _NAMED,
        "root": _featured(_chip(), _keys(_key("pp", "{pp}", "pp"), _key("cancel", "x", "cancel"))),
    },
    # A value that leads the tile: a sensor's, the weather's temperature (its name and sky above), the time.
    "reading": {"params": _NAMED | _PARTED, "root": _tile(_chip(toned=False), _texts(reading=True, wraps=True))},
    "reading_toned": {"params": _NAMED | _PARTED, "root": _tile(_chip(), _texts(reading=True, wraps=True))},
    "weather": {
        "params": _NAMED,
        "root": _tile(_chip(icon="{sky}", toned=False), _texts(top=_TITLE, reading=True)),
    },
    # The weather now over the coming days (HA-44), a 2x2 weather tile: below it where the glass shows three rows,
    # else beside it, so the bars keep their height.
    "week": {
        "params": {**_NAMED, "shown": forecasts.MAX_DAYS},
        "root": _tile(
            _row(
                # A round face's height is the days' (a chip is millimetres, the text pixels).
                {**_chip(icon="{sky}", toned=False), "when": {"round": {"hidden": True}}},
                _texts(top=_TITLE, reading=True),
                width="fill",
            ),
            _WEEK,
            tall=True,
            gap="1mm",
        ),
    },
    "week_side": {
        "params": {**_NAMED, "shown": forecasts.MAX_DAYS},
        "root": _tile(
            {
                "type": "col",
                "width": f"{WEEK['now_mm']:g}mm",
                "height": "fill",
                "gap": "0.5mm",
                "children": [
                    _chip(icon="{sky}", toned=False),
                    {**_texts(top=_TITLE, reading=True), "justify": "start"},
                ],
            },
            {**_WEEK, "gap": f"{DAY_GAP}mm"},
            align="stretch",
        ),
    },
    # A sensor's last 24 hours (HA-49): a finger on the graph shows that hour in the header until it lifts.
    "history": {
        "params": {**_NAMED, "now": "Now"},
        "root": _tile(_HISTORY_HEAD, _HISTORY_GRAPH, _HISTORY_AXIS, _HISTORY_STATS, tall=True, gap="1mm"),
    },
    # The same card with its hours drawn as another chart (HA-49 `chart`).
    **{
        f"history_{chart}": {"params": {**_NAMED, "now": "Now"}, "root": _history_chart(chart)}
        for chart in _CHART_GRAPHS
    },
    "sun_arc": {
        "params": _NAMED,
        "root": _tile(
            _row(
                {**_chip(toned=False), "when": {"round": {"hidden": True}}},
                _texts(),
                width="fill",
            ),
            _SUN_GRAPH,
            _SUN_TIMES,
            tall=True,
            gap="1mm",
        ),
    },
    **{
        f"todo_{rows}{'t' if tap else ''}": {"params": _NAMED, "root": _todo_node(rows, tap)}
        for rows in TODO_ROWS
        for tap in (False, True)
    },
    "robot_card": {"params": {**_NAMED, "l_battery": "", "lean": 0}, "root": _robot_node(False)},
    "robot_card_keys": {
        "params": {**_NAMED, "l_battery": "", "lean": 0, **{f"no_{n}": 0 for n, _ in _ROBOT_KEYS}},
        "root": _robot_node(True),
    },
    "alarm_card": {"params": {**_NAMED, "l_by": "", "lean": 0}, "root": _alarm_node("read")},
    "alarm_card_keys": {
        "params": {
            **_NAMED,
            **{f"l_{n}": "" for n in ("by", "arm_home", "arm_away", "disarm")},
            "lean": 0,
            "no_arm_home": 0,
            "no_arm_away": 0,
        },
        "root": _alarm_node("keys"),
    },
    "alarm_card_code": {"params": {**_NAMED, "l_by": "", "lean": 0, "note": ""}, "root": _alarm_node("code")},
    "agenda": {
        "params": {**_NAMED, "shown": AGENDA_ROWS},
        "root": _tile(
            _row(
                {**_chip(toned=False), "when": {"round": {"hidden": True}}},  # a round face's chip is its height
                _texts(state=False),
                width="fill",
            ),
            _AGENDA,
            tall=True,
            gap="1mm",
        ),
    },
    # A person (HA-72): the zone over how far from home they are and since when; a small face drops the time.
    "presence": {
        "params": _NAMED,
        "root": _tile(_chip(), _PRESENCE),
    },
    "energy_today": {
        "params": {**_NAMED, **{f"l_{p}": "" for p in energy_day.PARTS}},
        "root": _tile(
            _row({**_chip(toned=False), "when": {"round": {"hidden": True}}}, _texts(state=False), width="fill"),
            {
                "type": "row",
                "columns": 2,
                "gap": "1mm",
                "width": "fill",
                "height": "fill",
                "when": {"compact": {"columns": 1}},
                "children": [_energy_cell(p) for p in energy_day.PARTS],
            },
            tall=True,
            gap="1mm",
        ),
    },
    "clock_time": {
        "params": _NAMED,
        "root": _tile(
            _chip(toned=False),
            {
                "type": "col",
                "width": "fill",
                "justify": "center",
                "gap": "0.5mm",
                "children": [
                    {**_HHMM, "hidden": "{g.time.valid == 0}"},
                    {"type": "label", "class": "big", "width": "fill", "text": "--:--", "hidden": _SYNCED},
                ],
            },
        ),
    },
    "clock": {
        "params": _NAMED,
        "root": _tile(
            _chip(toned=False),
            {
                "type": "col",
                "width": "fill",
                "justify": "center",
                "gap": "0.5mm",
                "children": [
                    {**_HHMM, "hidden": "{g.time.valid == 0}"},
                    {"type": "label", "class": "big", "width": "fill", "text": "--:--", "hidden": _SYNCED},
                    {"type": "label", "class": "state", "width": "fill", "text": _TXT},
                ],
            },
        ),
    },
}
CLOCK_GLOBALS = {"g.time.hour": 0, "g.time.minute": 0, "g.time.valid": 0}


def _large_clock() -> dict[str, Any]:
    """The time in seven-segment digits as large as its tile, read across a dark bedroom (HA-47): each segment of a
    `shapes` group (UI-59) is placed in % of it, and hidden while its digit does not light it."""
    value = "(g.time.valid == 0 ? 10 : {})"  # dashes until the panel's clock has the time
    digits = ("floor(g.time.hour / 10)", "g.time.hour % 10", "floor(g.time.minute / 10)", "g.time.minute % 10")
    lit = ("abcdef", "bc", "abdeg", "abcdg", "bcfg", "acdfg", "acdefg", "abc", "abcdefg", "abcdfg", "g")  # 10: a dash
    at = {"a": (10, 6), "b": (18, 28), "c": (18, 72), "d": (10, 94), "e": (2, 72), "f": (2, 28), "g": (10, 50)}
    kids = [{"type": "box", "class": "seg_dot", "at": [50, y]} for y in (30, 70)]
    for digit, x0 in zip(digits, (0, 26, 54, 80), strict=True):
        for seg, (x, y) in at.items():
            on = sum(1 << d for d, segs in enumerate(lit) if seg in segs)
            hidden = calc(f"floor({on} / pow(2, {value.format(digit)})) % 2 == 0")
            kids.append(
                {"type": "box", "class": f"seg_{'h' if seg in 'adg' else 'v'}", "at": [x0 + x, y], "hidden": hidden}
            )
    return {"type": "shapes", "width": "fill", "height": "fill", "children": kids, "when": {"round": {"height": "45%"}}}


_SEG = {"background-color": "fg", "border-radius": "50mm"}  # a radius past half its width: a pill
SEG_CLASSES = {
    "seg_h": {**_SEG, "width": "14%", "height": "12%"},
    "seg_v": {**_SEG, "width": "4%", "height": "38%"},
    "seg_dot": {**_SEG, "width": "4%", "height": "12%"},
}
COMPONENTS["clock_large"] = {
    "params": {},
    "root": {"type": "col", "class": "tile", "width": "fill", "height": "fill", "children": [_large_clock()]},
}
# A script's tiles (HA-25): as their namesakes, drawn running (RUN_LOOKS). A boolean field's tap flips `on` on the
# panel and reports it, as HA has no state for a field to read back.
COMPONENTS |= {
    "run": COMPONENTS["action"],
    "run_setting": COMPONENTS["setting"],
    "run_opener": COMPONENTS["opener"],
    "run_switch": {
        "params": _NAMED,
        "root": _tile(
            _chip(toned=False), _texts(), checked=_LIT, on={"tap": {"set": {"on": "{1 - on}"}, "emit": "on"}}
        ),
    },
}


# Every featured tile's one-row variant, `<name>_row` (spec.py picks it where a glass has two columns).
ROWS: dict[str, str] = {}
for _name, _c in list(COMPONENTS.items()):
    _root = _c["root"]
    if _root["type"] == "col" and _root.get("class") == "tile" and _root["children"][0].get("type") == "row":
        _head, *_features = _root["children"]
        COMPONENTS[f"{_name}_row"] = {**_c, "root": _tile(_head, *(_narrow(f) for f in _features))}
        ROWS[_name] = f"{_name}_row"
# The width a row's keys take beside the name (9 mm keys, 2 mm apart, `_SP` 12 mm); a slider takes 45 % of the tile.
BESIDE_MM = {"climate": 34.0, "media": 35.0, "vacuum": 35.0, "timer": 22.0}
NAME_MIN_MM = 10.0  # beside its keys, a name narrower than this is cut to a letter or two: the tile goes plain
CHIP_MM = float(CLASSES["chip"]["width"].removesuffix("mm"))
TILE_PAD_MM = float(CLASSES["tile"]["padding"].removesuffix("mm"))
# Two sliders can't sit beside a name: a blind keeps its feature row below it; nor can a week.
_CARD = [n for n in ROWS if n.startswith("card_")]  # a dashboard card's features are always across it, never beside
for _name in ("blind", "blind_pair", "week", "week_side", *_CARD):
    COMPONENTS.pop(f"{_name}_row", None)
    ROWS.pop(_name, None)
# In a cell taller than its parts a stacked tile keeps them in its middle, as a one-row tile does.
for _c in COMPONENTS.values():
    _root = _c["root"]
    if _root["type"] == "col" and not any(c.get("height") == "fill" for c in _root["children"]):
        _root.setdefault("justify", "center")
RUN_COMPONENTS = frozenset(n for c in ("run", "run_setting", "run_opener", "run_switch") for n in (c, ROWS.get(c)) if n)


def _round(component: dict[str, Any]) -> dict[str, Any] | None:  # @req HA-47
    """A one-row tile as a bedside page's round key (HA-47): its icon circle, taking the tile's tap and `checked`;
    the document's `round_key` class sizes it."""
    root = component["root"]
    chip = root["children"][0]
    if root["type"] != "row" or root.get("class") != "tile" or chip.get("class", [None])[:1] != ["chip"]:
        return None
    tap = {k: root[k] for k in ("on", "checked") if k in root}
    return {**component, "root": {**chip, "class": ["chip", "round_key", *chip["class"][1:]], **tap}}


def _unopened(v: Any) -> Any:
    """A camera's component without its full-screen picture: no tap, and its own picture always linked."""
    if isinstance(v, list):
        return [_unopened(x) for x in v]
    if not isinstance(v, dict):
        return read("pic") if v == _UNCOVERED else v
    return {k: _unopened(x) for k, x in v.items() if k != "on"}


STILL = "_still"
COMPONENTS |= {f"{n}{STILL}": _unopened(COMPONENTS[n]) for n in ("camera_card", "camera_chip", "camera_wide")}

# Every one-row tile's round key, `<name>_round`.
ROUNDS: dict[str, str] = {}
for _name, _c in list(COMPONENTS.items()):
    if (_r := _round(_c)) is not None:
        COMPONENTS[f"{_name}_round"] = _r
        ROUNDS[_name] = f"{_name}_round"


def _chipped(v: Any) -> bool:
    if isinstance(v, list):
        return any(_chipped(x) for x in v)
    if not isinstance(v, dict):
        return False
    return (isinstance(v.get("class"), list) and v["class"][:1] == ["chip"]) or any(_chipped(x) for x in v.values())


# A component with a chip, which draws the wait (waited), and the library tile: an instance reads its `busy`.
WAIT_READERS = frozenset([*(n for n, c in COMPONENTS.items() if _chipped(c)), PREFIX + "tile"])


def wait_keys(node: Any) -> list[str]:
    """The `busy` key of every instance in `node` that draws the wait (WAIT_READERS) on a panel with `while`; a tile
    with no wait leaves it unsent (panel.py waits only where the state holds it)."""
    if isinstance(node, list):
        return [k for x in node for k in wait_keys(x)]
    if not isinstance(node, dict):
        return []
    own = [f"{node['id']}.busy"] if node.get("type") in WAIT_READERS and isinstance(node.get("id"), str) else []
    return own + [k for x in node.values() for k in wait_keys(x)]


# --- sheets ----------------------------------------------------------------------------------


def _press(nid: str, text: str, tap: Any, cls: Any = "key") -> dict[str, Any]:
    return {"type": "button", "id": nid, "class": cls, "width": "fill", "text": text, "on": {"tap": tap}}


# A layer's root paints the sheet: the panel's sheet is transparent over a `bg` scrim. A `muted` line holds Lc 42+ on
# the scrim in every theme, mode and look, on RGB565; the corners are a tile's. A sheet over the whole glass is a page.
SHEET_EDGE = {"background-color": "surface-1", "border-width": 1, "border-color": "muted", "border-radius": RADIUS}
SHEET_FILL = {"background-color": "bg"}
SHEET_PAD_MM, SHEET_GAP_MM, SHEET_KEY_MM = 1.5, 1.0, 9.0  # its padding, the gap between its parts, its close key


def _sheet(b: Build, title: Any, *body: dict[str, Any], anchor: str = "bottom") -> Tile:
    """A layer shown while `<tid>.sheet` >= 1, closed by its own button; its state starts closed.

    `title` is a text, or a node to head the sheet with.
    """
    k = b.key("sheet")
    if b.card:  # Home Assistant's own dialog takes its place: a card is too low for one
        return Tile({}, state={k: 0})
    close = _key(f"{b.tid}s_x", "x", {"set": {k: 0}})
    if isinstance(title, str):
        title = {"type": "label", "class": "name", "width": "fill", "text": title}
    layer = {
        "id": f"{b.tid}s",
        "anchor": anchor,
        "dismiss": "button",
        "hidden": check(k, "<", 1),
        "root": {
            "type": "col",
            "width": "fill",
            "padding": f"{SHEET_PAD_MM:g}mm",
            "gap": f"{SHEET_GAP_MM:g}mm",
            "children": [_row(title, close, width="fill"), *body],
            **({"height": "fill", "style": SHEET_FILL} if anchor == "fill" else {"style": SHEET_EDGE}),
        },
    }
    return Tile({}, layers=[layer], state={k: 0})


def _choices(b: Build, labels: list[str], verb: str, selected: str | None, pick: bool = False) -> dict[str, Any]:
    """Keys in a grid, one per choice; a tap closes the sheet and emits `<tid>.<verb><i>` (`pick`: and sets
    `selected` to it, where nothing reads the choice back)."""
    k = b.key("sheet")
    keys = []
    for i, label in enumerate(labels):
        done = {k: 0, **({selected: i} if pick and selected else {})}
        key = _press(f"{b.tid}s_{i}", label, {"set": done, "emit": b.key(f"{verb}{i}")})
        if selected:
            key["checked"] = check(selected, "==", i)
        keys.append(key)
    return {"type": "row", "width": "fill", "columns": 3, "gap": "1.5mm", "scroll": "y", "children": keys}


def _add(tile: Tile, *parts: Tile) -> Tile:
    """`tile` with the bindings, actions, sheets and local state of `parts`."""
    for p in parts:
        tile.bindings |= p.bindings
        tile.actions |= p.actions
        tile.layers += p.layers
        tile.state |= p.state
    return tile


def _option_sheet(
    b: Build,
    options: list[str],
    labels: dict[str, str],
    service: str,
    field_name: str,
    head: dict[str, Any] | None = None,
    pick: bool = True,
) -> Tile:
    """Pick one of `options`, the current one checked, each a service call; `head` above them; none unless `pick`."""
    e = b.entity.entity_id
    options = options[:MAX_OPTIONS] if pick else []
    shown = [labels.get(o, o) for o in options]
    body = [*([head] if head else []), *([_choices(b, shown, "o", b.key("sel"))] if pick else [])]
    sheet = _sheet(b, b.name, *body)
    if not pick:
        return sheet
    sel = {"entity_id": e, "map": {o: i for i, o in enumerate(options)}, "as": "number", "default": -1}
    sheet.bindings[b.key("sel")] = sel
    for i, o in enumerate(options):
        sheet.actions[b.key(f"o{i}")] = _call(b, service, **{field_name: o})
    return sheet


# --- per kind ------------------------------------------------------------------------------


def _jinja_map(mapping: dict[str, str], expr: str) -> str:
    """A template expression: `expr` through `mapping`, itself where the mapping has no entry."""
    return f"{json.dumps(mapping, ensure_ascii=False)}.get({expr}, {expr})"


def _state_text(b: Build) -> dict[str, Any]:
    """The state in words; unavailable, unknown and an entity gone in HA's words."""  # @req HA-11
    return {
        "entity_id": b.entity.entity_id,
        "as": "string",
        "map": {**b.state_labels, "unavailable": b.texts["unavailable"], "unknown": b.texts["unknown"]},
        "default": b.texts["not_found"],
    }


def _lit(b: Build, state: str) -> dict[str, Any]:
    return {"entity_id": b.entity.entity_id, "map": {state: 1}, "as": "number", "default": 0}


def library_tile(kind: str, b: Build, t: Tile, params: set[str]) -> None:
    """`t` drawn by the `ha` library's `tile` instead (FMT-5), where it can have exactly our tile's look and text.

    A switch-like tile: one row, its tap flipping the entity, lit by the one state our tile tones. `params` are
    the library tile's own: it must take the state text (`note`, our localized `txt`), clamp the name
    (`lines`) and draw the wait (`busy`), or our tile stays. The library emits `toggle` where our tile emits `tap`."""
    e = b.entity
    lit_state = TOGGLE_DOMAINS.get(e.domain, ("on",))[0]
    tones = TONE.get(e.domain) or {}
    if kind != "toggle" or t.node.get("type") != "tile" or t.layers or t.rows != 1 or b.tap != "toggle":
        return
    if set(tones) != {lit_state} or not {"note", "lines", "busy"} <= params:
        return
    keep = {k: v for k, v in t.node.items() if k not in ("type", "name", "icon", "lines")}
    t.node = {
        "type": PREFIX + "tile",
        **keep,
        "name": b.name,
        "icon": b.icon,
        "note": read(b.key("txt")),  # a top-level instance's params read the global scope: name the key in full
        "lines": t.node.get("lines", 1),
        "busy": read(b.key("busy")),  # the wait for the tap's answer (waits.py): the library's tile draws it too
        "tone": tones[lit_state],  # a token: the library fills its circle with it, lit, as our `tone_` classes do
    }
    t.bindings = {b.key(k): t.bindings[b.key(k)] for k in ("on", "txt")}
    t.actions = {b.key("toggle"): t.actions.pop(b.key("tap"))}
    t.state = {}


def _instance(b: Build, component: str, **params: Any) -> dict[str, Any]:
    return {"type": component, "id": b.tid, "name": b.name, "icon": b.icon, **params}


def _tone(b: Build) -> Tile:
    """`tone`: the entity's state as 1 + its index in TONES, 0 for none."""
    tones = TONE.get(b.entity.domain)
    if not tones:
        return Tile({}, state={b.key("tone"): 0})
    shades = {s: TONES.index(t) + 1 for s, t in tones.items()}
    return Tile({}, {b.key("tone"): {"entity_id": b.entity.entity_id, "map": shades, "as": "number", "default": 0}})


def _pct(b: Build, expr: str) -> str:
    """A template printing `expr` as a percentage, spaced as HA's language spaces it."""
    return b.texts["percent"].replace("{n}", f"{{{{ {expr} }}}}")


def _num(b: Build, expr: str) -> str:
    """A template expression: a number at one decimal at most, with the language's decimal mark."""
    return f"('%g' | format(({expr}) | float(0) | round(1))) | replace('.', {b.texts['decimal']!r})"


def _tap(b: Build, default: list[dict[str, Any]]) -> dict[str, Any]:
    """The tap's actions: the spec's own sequence, else the tile's default."""
    return {b.key("tap"): b.tap if isinstance(b.tap, list) else default}


def _call(b: Build, service: str, **data: Any) -> list[dict[str, Any]]:
    step: dict[str, Any] = {"action": service, "target": {"entity_id": b.entity.entity_id}}
    if data:
        step["data"] = data
    return [step]


def _level(
    b: Build, key: str, attribute: str, service: str, field_name: str, bounds: tuple[str, str] | None = None
) -> Tile:
    """`key` following `attribute` (0..100), and the drag's service call, clamped to the `bounds` attributes."""
    e = b.entity.entity_id
    now = f"(state_attr('{e}', '{attribute}') | float(0)) | round | int"
    # No value (an emulator, an old panel): keep the current level rather than send 0.
    value = f"value | int({now})"
    if (step := b.entity.attributes.get("percentage_step")) and attribute == "percentage" and 1 < step < 100:
        # A fan's speeds: the nearest (0, off, at the left end), not 1 % of a three-speed fan.
        value = f"((({value}) / {step}) | round * {step}) | round | int"
    if bounds:
        lo, hi = (b.entity.attributes.get(name) for name in bounds)
        value = f"[[{value}, {int(lo if lo is not None else 0)}] | max, {int(hi if hi is not None else 100)}] | min"
    action = _call(b, service, **{field_name: f"{{{{ {value} }}}}"})
    return Tile({}, {b.key(key): {"template": f"{{{{ {now} }}}}"}}, {b.key(key): action})


def toggle(b: Build, span: int) -> Tile:
    e = b.entity
    lit_state, on_svc, off_svc = TOGGLE_DOMAINS.get(e.domain, ("on", "turn_on", "turn_off"))
    bindings = {b.key("on"): _lit(b, lit_state), b.key("txt"): _state_text(b)}
    if b.tap == "none":
        return _add(Tile(_instance(b, "info"), bindings), _tone(b))
    # No value: flip the current state, as a tap on an unchecked tile would.
    want_on = f"value | int(0 if is_state('{e.entity_id}', '{lit_state}') else 1)"
    service = f"{e.domain}.{{{{ '{on_svc}' if ({want_on}) else '{off_svc}' }}}}"
    if e.domain in STOPS and _supports(e, STOP):  # a moving cover or valve stops, as HA's own toggle does
        moving = f"states('{e.entity_id}') in ('opening', 'closing')"
        service = (
            f"{e.domain}.{{{{ '{STOPS[e.domain]}' if {moving} else ('{on_svc}' if ({want_on}) else '{off_svc}') }}}}"
        )
    actions = _tap(b, [{"action": service, "target": {"entity_id": e.entity_id}}])
    return _add(Tile(_instance(b, "tile"), bindings, actions), _tone(b))


def _from_data(kind: str, b: Build) -> Tile:
    from . import tile_kinds  # noqa: PLC0415

    return tile_kinds.build(kind, b)


def _listed(x: Any) -> Any:
    return x if isinstance(x, list | tuple) else [x]


def _as(t: Tile, component: str, *parts: Tile, **params: Any) -> Tile:
    """`t` as an instance of `component`, with `parts` added."""
    t.node = {**t.node, "type": component, **params}
    return _add(t, *parts)


def _controls(b: Build) -> bool:
    """Asked for more than the 1x1 tile's own tap: its feature, below the name row."""
    return b.wide and b.tap == "toggle" and b.touch


def light(b: Build, span: int) -> Tile:
    if not b.card:
        return _from_data("light", b)
    t = toggle(b, span)
    e = b.entity.entity_id
    t.bindings[b.key("txt")] = {
        "template": _known(
            b,
            f"{{% set s = states('{e}') %}}"
            f"{{% if s == 'on' and state_attr('{e}', 'brightness') %}}"
            + _pct(b, f"((state_attr('{e}', 'brightness') | int(0)) / 2.55) | round | int")
            + f"{{% else %}}{{{{ {_jinja_map(b.state_labels, 's')} }}}}{{% endif %}}",
        )
    }
    if not b.wide or b.tap == "none" or not b.touch:
        return t
    now = f"((state_attr('{e}', 'brightness') | int(0)) / 2.55) | round | int"
    # No value: keep the current brightness; 0 would switch the light off.
    keep = f"((state_attr('{e}', 'brightness') or 255) / 2.55) | round | int"
    level = Tile(
        {},
        {b.key("lvl"): {"template": f"{{{{ {now} if is_state('{e}', 'on') else 0 }}}}"}},
        {b.key("lvl"): _call(b, "light.turn_on", brightness_pct=f"{{{{ value | int({keep}) }}}}")},
    )
    if not _part(b, "brightness"):  # an on/off light drew a bar too: every drag only switched it
        return t
    modes = set(b.entity.attributes.get("supported_color_modes") or [])
    colour = _part(b, "color")
    temps, hues = colour and "color_temp" in modes, colour and bool(modes & set(COLOUR_MODES[1:]))
    t.rows = 2
    if not (temps or hues):
        return _as(t, "dimmer", level, fill="fill_light")
    return _as(t, "dimmer_more", level, _colour_card(b, temps, hues), fill="fill_light")


def _colour_card(b: Build, temps: bool, hues: bool) -> Tile:
    """Whites by colour temperature and full-saturation hues, each a light.turn_on."""
    labels: list[str] = []
    calls: list[dict[str, Any]] = []
    if temps:
        labels += [b.texts["warm"], b.texts["neutral"], b.texts["cool"]]
        calls += [{"color_temp_kelvin": k} for k in KELVIN]
    if hues:
        labels += [""] * len(HUES)
        calls += [{"hs_color": [h, 100]} for h in HUES]
    choices = _choices(b, labels, "c", None)
    for key, data in zip(choices["children"], calls, strict=True):
        if "hs_color" in data:
            key["style"] = {"background-color": _hue_hex(data["hs_color"][0])}
    sheet = _sheet(b, b.name, choices)
    for i, data in enumerate(calls):
        sheet.actions[b.key(f"c{i}")] = _call(b, "light.turn_on", **data)
    return sheet


def _hue_hex(hue: float) -> str:
    """Full saturation and value: the swatch's colour."""
    c = [max(0.0, min(1.0, abs((hue / 60 + k) % 6 - 3) - 1)) for k in (0, 4, 2)]
    return "#" + "".join(f"{round(x * 255):02x}" for x in c)


def leveled(b: Build, span: int) -> Tile:
    """A fan, humidifier, valve or any toggle: the toggle, and its level bar where the entity has one (LEVELS)."""
    t = toggle(b, span)
    if not _controls(b) or not _leveled(b.entity):
        return t
    attribute, service, field_name, _bit, bounds = LEVELS[b.entity.domain]
    if b.entity.domain in LEVEL_TEXT:  # nothing else reads its level out: the state says it, as a cover's does
        e, level = b.entity.entity_id, f"state_attr('{b.entity.entity_id}', '{attribute}')"
        t.bindings[b.key("txt")] = {
            "template": _known(
                b,
                f"{{% set s = states('{e}') %}}{{{{ {_jinja_map(b.state_labels, 's')} }}}}"
                f"{{% if s not in ('off', 'closed') and {level} is not none %}} · " + _pct(b, level) + "{% endif %}",
            )
        }
    t.rows = 2
    return _as(t, "dimmer", _level(b, "lvl", attribute, service, field_name, bounds))


_COVER_RAILS = (  # (attribute, service, field, the supported_features bit that service needs)
    ("current_position", "cover.set_cover_position", "position", 4),
    ("current_tilt_position", "cover.set_cover_tilt_position", "tilt_position", 128),
)


COVER_KEYS, COVER_STOP = (1, 2), 8  # OPEN and CLOSE, and STOP, of CoverEntityFeature


def _shutter(b: Build, t: Tile) -> Tile:
    """A blind on a card: its keys, each doing what it shows whatever the blind does now, and its position."""
    e = b.entity
    slides = b.size == "2x2" and e.attributes.get("current_position") is not None and _supports(e, 4)
    if slides:
        t = _as(t, "card_blind_rail", _level(b, "lvl", *_COVER_RAILS[0][:3]))
        t.state[b.key("pct")] = _pct_sign(b)
        t.bindings[b.key("word")] = _state_text(b)
    else:
        t = _as(t, "card_blind")
    if t.node["icon"] == "mdi:blinds":  # Home Assistant's own symbol for one: slats, not a roller
        t.node["icon"] = "mdi:blinds-horizontal"
    if _supports(e, COVER_STOP):
        t.actions[b.key("halt")] = _call(b, "cover.stop_cover")
    else:
        t.node["no_halt"] = 1
    t.actions |= {
        b.key("raise"): _call(b, "cover.open_cover"),
        b.key("lower"): _call(b, "cover.close_cover"),
    }
    t.rows = 3 if slides else 2
    return t


def _pct_sign(b: Build) -> str:
    """What follows a number that is a share, as Home Assistant's language writes it."""
    return b.texts["percent"].partition("{n}")[2]


def on_card(b: Build, t: Tile) -> Tile:
    """A tile that is all one switch, as a dashboard card has it: a switch of its own, and a name that opens details."""
    kind = t.node.get("type")
    if b.tap != "toggle" or kind not in ("tile", "dimmer", "dimmer_more"):
        return t
    t.node |= {"type": "card_tile" if kind == "tile" else "card_dimmer", "narrow": int(b.width_mm < CARD_SWITCH_MM)}
    if kind != "tile":
        t.node["rail"] = str(t.node.get("fill", "fill")).replace("fill", "rail")
    if kind != "tile" and b.entity.domain == "light":
        t.node["live"] = 1
        t.state[b.key("pct")] = _pct_sign(b)
    return t


CARD_ENDS_MM = 66.0  # narrower than this, both ends of a range and four modes' names would be cut
CARD_SWITCH_MM = 45.0  # narrower than this, a switch beside the name would leave no name: the icon alone switches


def cover(b: Build, span: int) -> Tile:
    t = toggle(b, span)
    e = b.entity.entity_id
    pos = f"state_attr('{e}', 'current_position')"
    t.bindings[b.key("txt")] = {
        "template": _known(
            b,
            f"{{% set s = states('{e}') %}}{{{{ {_jinja_map(b.state_labels, 's')} }}}}"
            f"{{% if s != 'closed' and {pos} is not none %}} · " + _pct(b, pos) + "{% endif %}",
        )
    }
    if b.card and _controls(b) and all(_supports(b.entity, bit) for bit in COVER_KEYS):
        return _shutter(b, t)
    rails = [r[:3] for r in _COVER_RAILS if b.entity.attributes.get(r[0]) is not None and _supports(b.entity, r[3])]
    if not rails or not _controls(b):
        return t
    if len(rails) == 1 or b.size == "1x1" or b.rows_fit < 2:  # one row of room: position, beside its name
        t.rows = 2
        return _as(t, "dimmer", _level(b, "lvl", *rails[0]), fill="fill_shade")
    if b.size == "2x1":  # both rails in one feature row: tilt stays where a 2x2 doesn't fit
        t = _as(t, "blind_pair", _level(b, "lvl", *rails[0]), _level(b, "tilt", *rails[1]), fill="fill_shade")
        t.node |= {"pos_text": b.texts["position"], "tilt_text": b.texts["tilt"]}
        t.rows = 2
        return t
    t = _as(t, "blind", _level(b, "lvl", *rails[0]), _level(b, "tilt", *rails[1]), fill="fill_shade")
    t.node |= {"pos_text": b.texts["position"], "tilt_text": b.texts["tilt"]}
    t.rows = 3
    return t


def lock(b: Build, span: int) -> Tile:
    e = b.entity.entity_id
    t = toggle(b, span)
    if b.tap != "toggle" or b.card:  # a card's lock asks in Home Assistant's own dialog (card.py)
        return t
    # Home Assistant asks before a lock moves (asking.py), so the tile does not ask too. Only a door whose latch opens
    # as well has a sheet: it chooses between the two, and its tap while locked only opened it.  @req HA-306
    latched = _supports(b.entity, LOCK_OPEN)
    unlocked = {"condition": "template", "value_template": f"{{{{ not is_state('{e}', 'locked') }}}}"}
    step = {"if": [unlocked], "then": _call(b, "lock.lock")}
    t.actions[b.key("tap")] = [step if latched else {**step, "else": _call(b, "lock.unlock")}]
    if not latched:
        return t
    t = _as(t, "guard")
    ask = b.texts["unlock_ask"].format(name=b.name)
    k = b.key("sheet")
    cancel = _press(f"{b.tid}s_n", b.texts["cancel"], {"set": {k: 0}})
    unlock = _press(f"{b.tid}s_y", b.texts["unlock"], {"set": {k: 0}, "emit": b.key("unlock")})
    latch = _press(f"{b.tid}s_o", b.texts["open_lock"], {"set": {k: 0}, "emit": b.key("open")})
    sheet = _sheet(b, ask, _row(cancel, unlock, latch, width="fill"), anchor="center")
    sheet.actions[b.key("unlock")] = _call(b, "lock.unlock")
    sheet.actions[b.key("open")] = _call(b, "lock.open")
    return _add(t, sheet)


def button(b: Build, span: int) -> Tile:
    e = b.entity
    if b.script:
        return script(b, span)
    service = f"{e.domain}.{BUTTON_DOMAINS.get(e.domain, 'turn_on')}"
    return Tile(_instance(b, "action"), {}, _tap(b, [{"action": service, "target": {"entity_id": e.entity_id}}]))


def _is_num(x: Any) -> bool:
    return isinstance(x, int | float) and not isinstance(x, bool)


def field_control(field: Any) -> tuple[str, dict[str, Any]] | None:
    """The control a script field's selector asks for: ("number", {lo, hi, step}), ("boolean", {}) or ("select",
    {options, labels}); None where no control fits it."""  # @req HA-25
    sel = field.get("selector") if isinstance(field, dict) else None
    if not isinstance(sel, dict) or len(sel) != 1:
        return None
    kind, conf = next(iter(sel.items()))
    conf = conf if isinstance(conf, dict) else {}
    if kind == "number":
        lo, hi, step = conf.get("min", 0), conf.get("max", 100), conf.get("step")
        step = step if _is_num(step) and step > 0 else 1  # HA's `step: any` too
        return ("number", {"lo": lo, "hi": hi, "step": step}) if _is_num(lo) and _is_num(hi) and hi > lo else None
    if kind == "boolean":
        return ("boolean", {})
    if kind == "select":
        opts = [o if isinstance(o, dict) else {"value": o, "label": o} for o in conf.get("options") or []]
        opts = [o for o in opts if isinstance(o.get("value"), str)][:MAX_OPTIONS]
        labels = [str(o.get("label") or o["value"]) for o in opts]
        return ("select", {"options": [o["value"] for o in opts], "labels": labels}) if opts else None
    return None


def _run(b: Build, **value: Any) -> list[dict[str, Any]]:
    """The script's own service: it waits for the run's end, so a script that fails fails the call (HA-23)."""
    data = {**(b.opts.get("data") or {}), **value}
    return [{"action": b.script["service"], **({"data": data} if data else {})}] if b.script else []


def script(b: Build, span: int) -> Tile:
    """A script by its own service: a button, or the control its `field`'s selector asks for (HA-25). `run` is 1
    while it runs; a boolean or select control keeps what it last sent, as HA has no state for a field."""
    name = b.opts.get("field")
    field = ((b.script or {}).get("fields") or {}).get(name)
    control = field_control(field) if b.tap == "toggle" and b.touch else None
    running = {b.key("run"): _lit(b, "on")}
    if control is None:
        return Tile(_instance(b, "run"), running, _tap(b, _run(b)))
    kind, c = control
    default = field.get("default")
    state: dict[str, Any] = {b.key("txt"): str(field.get("name") or name)}
    if kind == "number":
        num = default if _is_num(default) else c["lo"]
        state[b.key("lvl")] = start = min(max(num, c["lo"]), c["hi"])
        actions = {b.key("lvl"): _run(b, **{name: f"{{{{ value | float({start}) }}}}"})}
        node = _instance(b, "run_setting", lo=c["lo"], hi=c["hi"], step=c["step"])
        return Tile(node, running, actions, rows=2, state=state)
    if kind == "boolean":
        state[b.key("on")] = 1 if default is True else 0
        actions = {b.key("on"): _run(b, **{name: "{{ (value | int(0)) == 1 }}"})}
        return Tile(_instance(b, "run_switch"), running, actions, state=state)
    state[b.key("sel")] = c["options"].index(default) if default in c["options"] else -1
    sheet = _sheet(b, b.name, _choices(b, c["labels"], "o", b.key("sel"), pick=True))
    for i, option in enumerate(c["options"]):  # the key's `set` writes two keys, and the panel emits once for each
        sheet.actions[b.key(f"o{i}")] = [only_from(b.key("sel"), _run(b, **{name: option}))]
    return _add(Tile(_instance(b, "run_opener"), running, state=state), _tone(b), sheet)


def _numeric(e: Entity) -> bool:
    return e.domain in ("sensor", "number", "input_number", "counter") or "unit_of_measurement" in e.attributes


def _range(b: Build) -> tuple[float, float] | None:
    """A sensor trend's scale: the spec's `min`/`max`, else 0..100 for a percentage."""
    lo, hi = b.opts.get("min"), b.opts.get("max")
    if lo is None and hi is None and b.entity.attributes.get("unit_of_measurement") == "%":
        lo, hi = 0, 100
    return (lo, hi) if lo is not None and hi is not None and hi > lo else None


def _known(b: Build, body: str) -> str:
    """A template reading `body`; with no value, HA's words for why, an entity gone included (HA-11)."""
    e, texts = b.entity.entity_id, b.texts
    return (
        f"{{% if has_value('{e}') %}}{body}{{% elif is_state('{e}', 'unavailable') %}}{texts['unavailable']}"
        f"{{% elif is_state('{e}', 'unknown') %}}{texts['unknown']}{{% else %}}{texts['not_found']}{{% endif %}}"
    )


# A unit's own larger steps: a reading of a million or more moves up them before it takes a k, M, G or T.
UNIT_LADDERS = (("W", "kW", "MW", "GW", "TW"), ("Wh", "kWh", "MWh", "GWh", "TWh"), ("B", "kB", "MB", "GB", "TB"))
FIT_BIG = 1_000_000  # from here a reading is shown at 4 significant digits, so it keeps its unit on a tile
FIT_SMALL = 0.00001  # below this (not 0) as 1,23e-06: more zeros would not fit


def fitted(e: str, dec: str, plain: str | None = None) -> str:
    """A template showing `e`'s number as HA rounds it, but a huge or tiny one short enough to keep its unit."""
    ladders = json.dumps([list(step) for step in UNIT_LADDERS])
    big = (
        f"{{% set n = namespace(v=v, u=u, s='') %}}{{% for l in {ladders} if u in l %}}"
        "{% for _ in range(4) if (n.v | abs) >= 1000 and l.index(n.u) < (l | length) - 1 %}"
        "{% set n.v = n.v / 1000 %}{% set n.u = l[l.index(n.u) + 1] %}{% endfor %}{% endfor %}"
        "{% for p in ['k', 'M', 'G', 'T'] if (n.v | abs) >= 1000 %}{% set n.v = n.v / 1000 %}{% set n.s = p %}"
        f"{{% endfor %}}{{{{ ('%.4g' | format(n.v)) | replace('.', {dec!r}) }}}}{{{{ n.s }}}}"
        "{{ ' ' ~ n.u if n.u else '' }}"
    )
    small = f"{{{{ ('%.2e' | format(v)) | replace('.', {dec!r}) }}}}{{{{ ' ' ~ u if u else '' }}}}"
    # A number entity's own decimals (`plain`), else HA's rounding of the state.
    usual = (
        f"(({plain}) | string | replace('.', {dec!r})) ~ (' ' ~ u if u else '')"
        if plain
        else f"states('{e}', rounded=True, with_unit=True) | replace('.', {dec!r})"
    )
    return (
        f"{{% set v = states('{e}') | float(none) %}}{{% set u = state_attr('{e}', 'unit_of_measurement') or '' %}}"
        f"{{% if v is not none and (v | abs) >= {FIT_BIG} %}}{big}"
        f"{{% elif v is not none and v != 0 and (v | abs) < {FIT_SMALL:.5f} %}}{small}"
        f"{{% else %}}{{{{ {usual} }}}}{{% endif %}}"
    )


def step_decimals(step: Any) -> int | None:
    """The decimals a number entity's `step` shows, as HA's frontend writes its value; None without a step."""
    if isinstance(step, bool) or not isinstance(step, int | float) or step <= 0:
        return None
    text = f"{step:f}".rstrip("0")
    return len(text.split(".")[1]) if "." in text else 0


def _stepped(b: Build) -> str | None:
    """A number or input_number at its step's decimals (HA keeps 30.0 for a step of 1); None for any other."""
    if b.entity.domain not in ("number", "input_number"):
        return None
    if (decimals := step_decimals(b.entity.attributes.get("step", 1))) is None:
        return None
    value = f"states('{b.entity.entity_id}') | float(0)"
    return f"({value}) | round | int" if decimals == 0 else f"'%.{decimals}f' | format({value})"


def _reading(b: Build) -> dict[str, Any]:
    e = b.entity.entity_id
    dec = b.texts["decimal"]
    plain = _stepped(b)
    if b.entity.attributes.get("unit_of_measurement") == "%":
        value = plain or f"states('{e}', rounded=True)"
        return {"template": _known(b, _pct(b, f"({value}) | string | replace('.', {dec!r})"))}
    if _numeric(b.entity):
        return {"template": _known(b, fitted(e, dec, plain))}
    return _state_text(b)


def _big_fits(b: Build) -> bool:
    """Whether the tile holds a name over a big value (or a time over its date): two rows high, or one on a glass of
    dots enough for them (HA-240: at 96 dpi the name's top and the date's foot were cut off)."""
    return int(b.size[-1]) > 1 or ROW_INNER_MM * b.dpi / 25.4 >= READING_PX


def sensor(b: Build, span: int) -> Tile:
    e = b.entity
    bindings = {b.key("txt"): _reading(b)}
    if isinstance(b.tap, list):
        bindings[b.key("on")] = _lit(b, "on")
        return _add(Tile(_instance(b, "tile"), bindings, _tap(b, [])), _tone(b))
    if _part(b, "agenda"):
        return _agenda(b)
    if span > 1 and _part(b, "presence"):
        return _add(_presence(b, bindings), _tone(b))
    if _part(b, "arc"):
        return _sun(b, bindings)
    if _part(b, "list"):
        return _todo(b)
    if _robot_card(b):
        return _robot(b)
    if not b.card and e.domain not in ("number", "input_number", "media_player"):
        return _from_data("sensor", b)
    if _part(b, "history"):
        return _history(b, bindings)
    scale = _range(b) if _numeric(e) and b.wide and span > 1 else None
    if scale:
        bindings[b.key("val")] = {"entity_id": e.entity_id, "as": "number", "default": scale[0]}
        return Tile(_instance(b, "trend", lo=scale[0], hi=scale[1]), bindings)
    if _numeric(e):
        if e.domain in TONE:
            return _add(Tile(_instance(b, "reading_toned"), bindings), _tone(b))
        return Tile(_instance(b, "reading" if _big_fits(b) else "readout"), bindings)
    if e.domain in TONE:
        return _add(Tile(_instance(b, "info"), bindings), _tone(b))
    return Tile(_instance(b, "readout"), bindings)


def _robot_card(b: Build) -> bool:
    return b.entity.domain in robot.KEYS and _part(b, "robot")


def _robot(b: Build) -> Tile:
    """A vacuum's or lawn mower's 2x2 tile: its state and battery, and keys for what it can do (the domain's own
    services, a key for the state it is in calling nothing).  @req HA-75"""
    e, supported = b.entity.entity_id, int(b.entity.attributes.get("supported_features") or 0)
    bindings = {b.key(p): {"vacuum": e, "part": p, "default": forecasts.DASH} for p in robot.PARTS}
    rows = 3 if b.rows_fit >= 3 else 2
    offered = [k for k in robot.KEYS[b.entity.domain] if supported & k[2]]
    if not (offered and b.touch and b.tap == "toggle"):
        return _add(
            Tile(_instance(b, "robot_card", l_battery=b.texts["battery"], lean=0), bindings, rows=rows), _tone(b)
        )
    actions = {}
    for name, service, _, states in offered:
        guard = {"condition": "template", "value_template": f"{{{{ not is_state('{e}', {list(states)}) }}}}"}
        actions[b.key(name)] = [
            {"if": [guard], "then": [{"action": f"{b.entity.domain}.{service}", "target": {"entity_id": e}}]}
        ]
    params = {
        "l_battery": b.texts["battery"],
        "lean": int(rows == 2),
        **{f"no_{n}": int(not any(o[0] == n for o in offered)) for n, _ in _ROBOT_KEYS},
    }
    return _add(Tile(_instance(b, "robot_card_keys", **params), bindings, actions, rows=rows), _tone(b))


def _history(b: Build, bindings: dict[str, Any]) -> Tile:
    """A numeric sensor's 2x2 tile: its last 24 hours, scrubbed by a finger on the panel alone.  @req HA-49"""
    e = b.entity
    source = {
        "history": e.entity_id,
        "unit": e.attributes.get("unit_of_measurement") or "",
        "decimal": b.texts["decimal"],
    }
    chart = b.opts.get("chart") or histories.CHARTS[0]
    for part in (*histories.CARD, *histories.CHART_PARTS.get(chart, ())):
        bindings[b.key(part)] = {**source, "part": part, "default": histories.empty(part)}
    state = {b.key("hr"): -1, b.key("scrub"): 0}
    shape = "history" if chart == histories.CHARTS[0] else f"history_{chart}"
    return Tile(_instance(b, shape, now=b.texts["now"]), bindings, state=state, rows=3 if b.rows_fit >= 3 else 2)


def _presence(b: Build, bindings: dict[str, Any]) -> Tile:
    """A person's wide tile: the zone, the distance from home and since when, never a coordinate.  @req HA-72"""
    for part, key in (("distance", "dist"), ("since", "since")):
        bindings[b.key(key)] = {"person": b.entity.entity_id, "part": part, "default": ""}
    return Tile(_instance(b, "presence"), bindings)


def _sun(b: Build, bindings: dict[str, Any]) -> Tile:
    """The sun's 2x2 tile: today's arc, rise and set, computed from the house's place.  @req HA-71"""
    for part in ("rise", "set", "length", "arc", "now"):
        bindings[b.key(part)] = {"sun": b.entity.entity_id, "part": part, "default": daylight.empty(part)}
    return Tile(_instance(b, "sun_arc"), bindings, rows=3 if b.rows_fit >= 3 else 2)


def _todo(b: Build) -> Tile:
    """A to-do list's 2x2 tile: its items, a tap on one completing it or reopening it in Home Assistant.  @req HA-70"""
    rows = 3 if b.rows_fit >= 3 else 2
    shown = TODO_ROWS[1] if rows == 3 else TODO_ROWS[0]
    tap = bool(
        b.touch and b.tap == "toggle" and int(b.entity.attributes.get("supported_features") or 0) & todos.UPDATE_ITEM
    )
    source = {"todo": b.entity.entity_id, "count": shown}
    bindings = {b.key(p): {**source, "part": p, "default": todos.empty(p, shown)} for p in todos.PARTS}
    actions = {b.key(f"r{k}"): _complete(b, k) for k in range(shown)} if tap else {}
    return Tile(_instance(b, f"todo_{shown}{'t' if tap else ''}"), bindings, actions, rows=rows)


def _complete(b: Build, k: int) -> list[dict[str, Any]]:
    """Row k's tap: the item the glass shows there (its uid, from the panel's own state) set to the status the glass
    shows the opposite of, so two taps never undo each other; an empty row does nothing."""
    ids, done = f"(state.get('{b.key('ids')}') or [])", f"(state.get('{b.key('done')}') or [])"
    shown = f"{{{{ {ids} | length > {k} and {ids}[{k}] != '' }}}}"
    status = f"{{{{ 'needs_action' if {done}[{k}] | default(0) == 1 else 'completed' }}}}"
    step = {
        "action": "todo.update_item",
        "target": {"entity_id": b.entity.entity_id},
        "data": {"item": f"{{{{ {ids}[{k}] }}}}", "status": status},
    }
    return [{"if": [{"condition": "template", "value_template": shown}], "then": [step]}]


def _agenda(b: Build) -> Tile:
    """A calendar's 2x2 tile: its coming events, as many rows as the glass shows.  @req HA-69"""
    rows = 3 if b.rows_fit >= 3 else 2
    shown = 5 if rows == 3 else 2
    default = agendas.empty("titles", shown)
    source = {"calendar": b.entity.entity_id, "count": shown, "within_hours": agendas.DEFAULT_HOURS}
    bindings = {b.key(p): {**source, "part": p, "default": default} for p in ("titles", "starts")}
    return Tile(_instance(b, "agenda", shown=shown), bindings, rows=rows)


_ENERGY_LABELS = {
    "grid": "energy_from_grid",
    "solar": "energy_solar",
    "home": "energy_home",
    "export": "energy_to_grid",
}


def energy_today(b: Build, span: int) -> Tile:
    """The home's energy since midnight: four kWh texts, read from the Energy preferences.  @req HA-73"""
    source = {"energy": "zone.home"}
    bindings = {b.key(p): {**source, "part": p, "default": forecasts.DASH} for p in energy_day.PARTS}
    labels = {f"l_{p}": b.texts[k] for p, k in _ENERGY_LABELS.items()}
    return Tile(_instance(b, "energy_today", **labels), bindings, rows=3 if b.rows_fit >= 3 else 2)


def number(b: Build, span: int) -> Tile:
    e = b.entity.entity_id
    attrs = b.entity.attributes
    lo, hi = attrs.get("min", 0), attrs.get("max", 100)
    if b.tap != "toggle" or not b.touch or not hi > lo or b.plain:
        return sensor(b, span)
    keep = f"states('{e}') | float({lo})"
    return Tile(
        _instance(b, "setting", lo=lo, hi=hi, step=attrs.get("step", 1)),
        {b.key("txt"): _reading(b), b.key("lvl"): {"entity_id": e, "as": "number", "default": lo}},
        {b.key("lvl"): _call(b, f"{b.entity.domain}.set_value", value=f"{{{{ value | float({keep}) }}}}")},
        rows=2,
    )


def select(b: Build, span: int) -> Tile:
    options = [str(o) for o in b.entity.attributes.get("options") or []]
    if b.tap != "toggle" or not options:
        return sensor(b, span)
    t = Tile(_instance(b, "opener"), {b.key("txt"): _state_text(b)})
    names = b.entity.state_names  # an option in HA's words, as its own select card names it
    return _add(t, _tone(b), _option_sheet(b, options, names, f"{b.entity.domain}.select_option", "option"))


def climate(b: Build, span: int) -> Tile:
    if not b.card:
        return _from_data("climate", b)
    e = b.entity.entity_id
    attrs = b.entity.attributes
    step = attrs.get("target_temp_step") or (1 if b.temp_unit == "°F" else 0.5)
    current = f"state_attr('{e}', 'current_temperature')"
    domain = b.entity.domain if b.entity.domain in THERMOSTATS else "climate"
    modes_attribute, mode_service, mode_field = THERMOSTATS[domain]
    labels = b.labels(domain, None)
    mode = _jinja_map(labels, f"states('{e}')")
    lo, hi = attrs.get("min_temp", 7), attrs.get("max_temp", 35)
    plain = (b.plain or b.page) and b.touch
    shape = "thermostat_more" if plain else "climate" if b.touch else "thermostat"
    node = _instance(b, shape, step=step)
    node |= {"lo": lo, "hi": hi}
    t = Tile(
        node,
        {
            b.key("sp"): {
                "entity_id": e,
                "attribute": "temperature",
                "as": "number",
                "default": attrs.get("temperature") or 20,
            },
            b.key("txt"): {
                "template": _known(
                    b,
                    f"{{{{ {mode} }}}}{{% if {current} is not none %}} · {{{{ {_num(b, current)} }}}} {b.temp_unit}"
                    "{% endif %}",
                )
            },
        },
        {
            b.key("sp"): _call(
                b,
                f"{domain}.set_temperature",
                temperature=f"{{{{ value | float(state_attr('{e}', 'temperature') | float(20)) }}}}",
            )
        },
        rows=2 if b.touch and not plain else 1,
    )
    t = _add(t, _tone(b))
    modes = [str(m) for m in attrs.get(modes_attribute) or []]
    service = f"{domain}.{mode_service}"
    if plain:  # the tap opens the sheet, and the setpoint's keys are there
        keys = _sp_keys(b, lo, hi, step)
        t = _add(t, _option_sheet(b, modes, labels, service, mode_field, keys, len(modes) > 1))
        return _climate_page(b, t, modes, labels, step) if b.page else t
    if b.card:
        _on_card_target(b, t, step)
        modes = sorted(modes, key=lambda m: MODE_ORDER.index(m) if m in MODE_ORDER else len(MODE_ORDER))
    if b.touch and not b.card:  # its keys too: a small screen has no room for them on the tile
        return _add(t, _option_sheet(b, modes, labels, service, mode_field, _sp_keys(b, lo, hi, step), len(modes) > 1))
    if len(modes) < 2:
        return t
    t = _add(t, _option_sheet(b, modes, labels, service, mode_field))
    if b.card and b.size == "2x2":
        most = CARD_MODES - int(b.width_mm < CARD_ENDS_MM)
        more = len(modes) > most
        t.node |= {"type": "card_climate_modes", "modes": most - 1 if more else len(modes), "more": int(more)}
        t.node["has_off"] = int(modes[0] == "off")
        t.node |= {f"m{i}": labels.get(m, m) for i, m in enumerate(modes[: t.node["modes"]])}
        t.rows = 3
    return t


TARGET_RANGE = 2  # of ClimateEntityFeature


def _on_card_target(b: Build, t: Tile, step: float) -> None:
    """The target as the thermostat has it now: one temperature, the two it keeps between, or none."""
    e, k = b.entity.entity_id, b.key
    one, low, high = (f"state_attr('{e}', '{a}')" for a in ("temperature", "target_temp_low", "target_temp_high"))
    texts = b.texts
    t.node |= {"type": "card_climate", "label": texts["target"]}
    t.node |= {"l_low": texts["heats_to"], "l_high": texts["cools_to"], "narrow": int(b.width_mm < CARD_ENDS_MM)}
    # A water heater has both attributes too, and no service that sets them.
    ranged = b.entity.domain == "climate" and _supports(b.entity, TARGET_RANGE)
    ends = f"{low} is not none and {high} is not none" if ranged else "false"
    t.bindings[k("two")] = {"template": f"{{{{ 1 if {ends} else 0 }}}}", "as": "number", "default": 0}
    lo, hi = t.node["lo"], t.node["hi"]
    for key, attribute, end in (("low", "target_temp_low", lo), ("high", "target_temp_high", hi)):
        t.bindings[k(key)] = {"entity_id": e, "attribute": attribute, "as": "number", "default": end}
        if not ranged:
            continue
        # Home Assistant takes both ends in one call; the other stays what it is.
        both = ("target_temp_low", "target_temp_high")
        sent = {a: f"{{{{ state_attr('{e}', '{a}') | float({end}) }}}}" for a in both}
        sent[attribute] = f"{{{{ value | float(state_attr('{e}', '{attribute}') | float({end})) }}}}"
        t.actions[k(key)] = _call(b, "climate.set_temperature", **sent)
    t.state[k("unit")] = f" {b.temp_unit}"  # text beyond ASCII in an expression is a value it reads
    t.node["digits"] = 0 if float(step).is_integer() else 1
    t.bindings[k("one")] = {"template": f"{{{{ 0 if {one} is none else 1 }}}}", "as": "number", "default": 0}
    t.bindings[k("aim")] = {
        "template": f"{{% if {ends} %}}{{{{ {_num(b, low)} }}}}–"
        f"{{{{ {_num(b, high)} }}}} {b.temp_unit}{{% else %}}–{{% endif %}}",
    }


MODE_KEY_MM = 16.0  # a thermostat page's mode key: room for "Heat/Cool"


def _climate_page(b: Build, t: Tile, modes: list[str], labels: dict[str, str], step: float) -> Tile:  # @req HA-46
    """A thermostat filling the glass (HA-46): the room's temperature large, the setpoint under it, a key per mode
    (the plain tile's sheet answers them); a tap on the temperature opens that sheet, where the setpoint's keys are."""
    e, k = b.entity.entity_id, b.key
    now = f"state_attr('{e}', 'current_temperature')"
    t.bindings[k("now")] = {"template": _known(b, f"{{% if {now} is not none %}}{{{{ {_num(b, now)} }}}}{{% endif %}}")}
    label = {"type": "label", "class": "state"}
    reading = _row(
        {"type": "label", "style": {"font": "display", "color": "fg"}, "text": read(k("now"))},
        {"type": "label", "class": "big", "text": b.temp_unit},
        id=f"{b.tid}_now",
        align="start",
        width="hug",
        on={"tap": {"set": {k("sheet"): 1}}},
    )
    target = _row(
        {**label, "text": b.texts["target"]},
        {**label, "text": tenths(k("sp"), b.texts["decimal"], step)},
        {**label, "text": b.temp_unit},
        width="hug",
        gap="1mm",
    )
    kids = [{"type": "label", "class": "name", "text": b.name}, reading, target]
    if len(shown := modes[:MAX_OPTIONS]) > 1:  # the sheet's `sel` and `o<i>` are there only then
        # A key per mode where each gets MODE_KEY_MM in one row (less the tile's padding); else one key saying the mode,
        # opening the sheet that holds them all: a cut or stacked row pushed the reading off a round face.
        if (b.width_mm - 3 - 1.5 * (len(shown) - 1)) / len(shown) >= MODE_KEY_MM:
            keys = [
                _press(f"{b.tid}_m{i}", labels.get(m, m), k(f"o{i}")) | {"checked": check(k("sel"), "==", i)}
                for i, m in enumerate(shown)
            ]
            kids.append({"type": "row", "width": "fill", "gap": "1.5mm", "children": keys})
        else:
            t.bindings[k("mode")] = _state_text(b)  # a thermostat's state is its mode
            key = _press(f"{b.tid}_mode", read(k("mode")), {"set": {k("sheet"): 1}})
            kids.append(key | {"when": {"round": {"hidden": True}}})  # no room: the temperature opens the sheet too
    t.node = _tile(*kids, tall=True, id=b.tid, align="center", justify="center", gap="1.5mm")
    return t


def _js(x: float) -> str:
    """A number as the editor's compiler prints it: 16 for 16.0, else Python's shortest repr, which is JavaScript's."""
    return str(int(x)) if float(x).is_integer() else repr(float(x))


def _sp_keys(b: Build, lo: float, hi: float, step: float) -> dict[str, Any]:
    """The setpoint between its keys in the tile's sheet: a layer is outside the instance, its keys named whole."""
    sp = b.key("sp")

    def key(op: str) -> dict[str, Any]:
        nid, glyph = ("dn", "minus") if op == "-" else ("up", "plus")
        to = calc(f"clamp({sp} {op} {_js(step)}, {_js(lo)}, {_js(hi)})")
        return _key(f"{b.tid}s_{nid}", glyph, {"set": {sp: to}, "emit": sp})

    text = tenths(sp, b.texts["decimal"], step)
    value = {"type": "label", "class": "big", "width": "fill", "text-align": "center", "text": text}
    return _row(key("-"), value, key("+"), width="fill")


def _now_playing(b: Build) -> dict[str, Any]:
    """Track title and artist while playing or paused; the player's name and state otherwise."""
    e = b.entity.entity_id
    state = _jinja_map(b.state_labels, "s")
    face = f"regex_replace('[^{icons.FACE}]', '') | regex_replace('{icons.GAP_LEFT}', '') | trim"
    on = f"{{% set s = states('{e}') %}}{{% set on = s in ('playing', 'paused') %}}"
    title, artist = f"state_attr('{e}', 'media_title')", f"state_attr('{e}', 'media_artist')"
    return {
        b.key("title"): {"template": f"{on}{{{{ ((on and {title}) or {b.name!r}) | {face} }}}}"},
        b.key("txt"): {"template": _known(b, f"{on}{{{{ ((on and {artist}) or {state}) | {face} }}}}")},
    }


def _playing(b: Build) -> dict[str, Any]:
    """What a card's player plays, under its name as on Home Assistant's own tile; else its state."""
    e = b.entity.entity_id
    face = f"regex_replace('[^{icons.FACE}]', '') | regex_replace('{icons.GAP_LEFT}', '') | trim"
    said = f"[state_attr('{e}', 'media_title'), state_attr('{e}', 'media_artist')] | select | join(' · ')"
    on = f"{{% set s = states('{e}') %}}{{% set on = s in ('playing', 'paused') %}}"
    return {
        "template": _known(b, f"{on}{{{{ ((on and {said}) or {_jinja_map(b.state_labels, 's')}) | {face} }}}}"),
    }


def _keyed(states: tuple[str, ...], running: tuple[str, ...]) -> dict[str, str]:
    """The play/pause key's glyph by state: pause while `running`, else play."""
    return {s: icons.glyph("pause" if s in running else "play") for s in states}


# Every state the play/pause key reads, as its glyph: a binding passes a state its map lacks through as text.
MEDIA_KEYS = _keyed(("playing", "buffering", "paused", "idle", "on", "off", "standby"), ("playing", "buffering"))
TIMER_KEYS = _keyed(("active", "paused", "idle"), ("active",))


def _picture_style(b: Build) -> tuple[str, str]:
    """The spec's `fit` and `object-position` for this tile's picture; the components draw `cover`, from the middle."""
    return b.opts.get("fit") or "cover", b.opts.get("object-position") or "center"


def _picture_binding(b: Build) -> dict[str, str]:
    """A picture binding's `fit`: none where the spec chose, as the image element says it then."""
    return {"fit": "cover"} if _picture_style(b) == ("cover", "center") else {}


def _fitted(b: Build, tile: Tile) -> Tile:
    """The tile's instance with the spec's choice for its picture, which `pictured` puts on the image element."""
    if _picture_style(b) != ("cover", "center"):
        tile.node["art_fit"], tile.node["art_position"] = _picture_style(b)
    return tile


def _split(key: str) -> str:
    """A number at `digits` decimals (0 or 1) with the language's mark."""
    ten = f"round(abs({key}) * 10)"
    return (
        f"{{{key} < 0 ? '-' : ''}}{{digits > 0 ? floor({ten} / 10) : round(abs({key}))}}"
        f"{{digits > 0 ? '{MARK}' : ''}}{{digits > 0 ? {ten} % 10 : ''}}"
    )


def _shortest(key: str) -> str:
    """A number at the decimals it has, two at most, with the language's mark: 21, 21,5 or 21,25."""
    size = f"round(abs({key}) * 100)"
    part = f"{size} % 100"
    return (
        f"{{{key} < 0 ? '-' : ''}}{{floor({size} / 100)}}{{{part} > 0 ? '{MARK}' : ''}}"
        f"{{{part} > 0 ? pad({part} / ({size} % 10 > 0 ? 1 : 10), {size} % 10 > 0 ? 2 : 1) : ''}}"
    )


# The setpoint texts of the components, as a language with another decimal mark reads them. The panel changes these
# numbers itself, so no text from Home Assistant can carry the mark. The panel reads a text of 253 letters at most
# and draws a longer one as it is written; `pad` counts for its whole brace, on both sides of a choice.  @req HA-310
MARK = "<mark>"
MARKED = {
    "{sp}": _shortest("sp"),
    "{sp}°": f"{_shortest('sp')}°",
    "{fixed(low, digits)}{unit}": f"{_split('low')}{{unit}}",
    "{fixed(high, digits)}{unit}": f"{_split('high')}{{unit}}",
    _ONE_TARGET: "{one > 0 && sp < 0 ? '-' : ''}"
    "{one == 0 ? aim : digits > 0 ? floor(round(abs(sp) * 10) / 10) : round(abs(sp))}"
    f"{{one * digits > 0 ? '{MARK}' : ''}}{{one * digits > 0 ? round(abs(sp) * 10) % 10 : ''}}{{one > 0 ? unit : ''}}",
}


def marked(document: dict[str, Any], mark: str) -> dict[str, Any]:
    """`document` with its own components' setpoints written with the language's decimal mark; as it is for a point."""

    def said(v: Any) -> Any:
        if isinstance(v, list):
            return [said(x) for x in v]
        if not isinstance(v, dict):
            return v
        out = {k: said(x) for k, x in v.items()}
        if isinstance(text := out.get("text"), str) and text in MARKED:
            out["text"] = MARKED[text].replace(MARK, mark)
        return out

    if mark == "." or "components" not in document:
        return document
    # Our own components alone: a library's may use the same names for something else.
    return {**document, "components": {k: said(c) if k in COMPONENTS else c for k, c in document["components"].items()}}


def pictured(components: dict[str, Any], nodes: list[dict[str, Any]]) -> dict[str, Any]:
    """`components`, those an instance among `nodes` chose a picture's sitting for taking it as parameters: their
    image elements' `fit` and `object-position`."""
    chosen = {n.get("type") for n in nodes if "art_fit" in n}

    def fit(v: Any) -> Any:
        if isinstance(v, list):
            return [fit(x) for x in v]
        if not isinstance(v, dict):
            return v
        out = {k: fit(x) for k, x in v.items()}
        if out.get("type") == "image" and out.get("fit") == "cover":
            out |= {"fit": {"param": "art_fit"}, "object-position": {"param": "art_position"}}
        return out

    extra = {"art_fit": "cover", "art_position": "center"}
    return {
        k: {**c, "params": {**c.get("params", {}), **extra}, "root": fit(c["root"])} if k in chosen else c
        for k, c in components.items()
    }


def _cover(b: Build, mm: float) -> dict[str, Any]:
    """The player's artwork (`art`, a link to it at `mm` on this glass) and whether it has one now (`art_on`)."""
    e = b.entity.entity_id
    px = round(mm * b.dpi / 25.4)
    has = f"state_attr('{e}', 'entity_picture') and states('{e}') in ('playing', 'paused')"
    return {
        b.key("art"): {"camera": e, "width": px, "height": px, **_picture_binding(b)},
        b.key("art_on"): {"template": f"{{{{ 1 if {has} else 0 }}}}", "as": "number"},
    }


# --- a camera ------------------------------------------------------------------------------

# s between a tile's pictures at the least: a glance, up to four on a page, and a battery camera wakes once for each
CAMERA_PACE = 5.0
CAMERA_FULL_PACE = (
    1.0  # s, the full-screen picture: someone is watching it (the feed waits 4x a slow camera's own time)
)
CAMERA_LINE_PX = 18  # a `label` line: its 14 px font and the leading under it (inferred, as the fonts are the panel's)
CAMERA_WIDE_MM = 16.0  # the picture beside the name on a 2x1 tile, 16:9 in the row's height
CAMERA_COMPONENTS = {"1x1": "camera_chip", "2x1": "camera_wide", "2x2": "camera_card"}
CAMERA_SHAPE = (16, 9)  # what a camera's picture is taken to be when a screen is compiled
CAMERA_LARGER = 1.3  # full screen is worth a tap from this many times the tile's picture
# ... or where the tile cuts off more than this share of it. A tile that fills a landscape glass cuts 12 to 19 %, and
# full screen then shows the same picture in the same size; the next arrangement of a page cuts 24 % and more.
CAMERA_CUT = 0.20


def _camera_why(b: Build, sends: bool = False) -> str:
    """The words for there being no picture: offline, or no such camera; empty while it has one. `sends`: also the
    words for a camera that is there and sends nothing the feed can make a picture of, which the panel shows when
    the camera's link is empty (camera_feed.async_bind)."""
    e, texts = b.entity.entity_id, b.texts
    rest = f"{{% else %}}{texts['no_picture_sent']}" if sends else ""
    return (
        f"{{% if is_state('{e}', 'unavailable') %}}{texts['no_picture_offline']}"
        f"{{% elif states('{e}') == 'unknown' %}}{texts['no_picture_missing']}{rest}{{% endif %}}"
    )


def picture_box(size: str, width_mm: float, height_mm: float, dpi: int) -> tuple[int, int]:
    """The camera's picture in pixels in a tile of this size, as the tile draws it: the feed answers at this box.

    1x1 the chip; 2x1 a 16 mm picture beside the name; wider, the tile's inside less the name and the state."""
    px = dpi / 25.4
    pad = TILE_PAD_MM
    if size == "1x1":
        return round(CHIP_MM * px), round(CHIP_MM * px)
    if size == "2x1":
        return round(CAMERA_WIDE_MM * px), round((height_mm - 2 * pad) * px)
    texts = 2 * CAMERA_LINE_PX + round(0.5 * px)  # the name over the state, with the gap between
    return round((width_mm - 2 * pad) * px), max(1, round((height_mm - 2 * pad) * px) - texts - round(1.0 * px))


def full_box(glass_mm: tuple[float, float], dpi: int) -> tuple[float, float]:
    """The room of the full-screen picture in pixels: the glass less the sheet's padding, its close key and the gap."""
    px = dpi / 25.4
    return (glass_mm[0] - 2 * SHEET_PAD_MM) * px, (glass_mm[1] - 2 * SHEET_PAD_MM - SHEET_KEY_MM - SHEET_GAP_MM) * px


def camera_opens(box: tuple[float, float], full: tuple[float, float], fit: str) -> bool:  # @req HA-170
    """Whether the full-screen picture shows more than the tile's: clearly larger, or parts the tile cuts off. The
    camera's proportions are not known when a screen is compiled: they are taken as 16:9."""
    wide, high = CAMERA_SHAPE
    whole = min(full[0] / wide, full[1] / high)
    if fit == "fill":  # stretched to the box: larger in either direction
        return max(whole * wide / box[0], whole * high / box[1]) >= CAMERA_LARGER
    across, down = box[0] / wide, box[1] / high
    drawn = min(across, down) if fit == "contain" else max(across, down)
    cut = 0.0 if fit == "contain" else 1 - min(across, down) / drawn
    return whole / drawn >= CAMERA_LARGER or cut > CAMERA_CUT


def settle_camera(t: Tile, width_mm: float, height_mm: float, glass_mm: tuple[float, float], dpi: int) -> None:
    """A placed camera tile, now that its size on the glass is known: without its full-screen picture where that shows
    no more than the tile does. Any other tile, and a camera's on a dashboard card, stays."""
    component, tid = t.node.get("type"), t.node.get("id")
    size = {v: k for k, v in CAMERA_COMPONENTS.items()}.get(component)
    if size is None or not t.layers:
        return
    if camera_opens(
        picture_box(size, width_mm, height_mm, dpi), full_box(glass_mm, dpi), t.node.get("art_fit", "cover")
    ):
        return
    t.node = t.node | {"type": f"{component}{STILL}"}
    t.layers = []
    t.bindings = {k: v for k, v in t.bindings.items() if k != f"{tid}.big"}
    t.state = {k: v for k, v in t.state.items() if k not in (f"{tid}.sheet", f"{tid}.big_since", f"{tid}.big_age")}


def camera(b: Build, span: int) -> Tile:
    """A camera: its picture in the tile, kept to what a panel can carry, and the same full screen on a tap, which
    closes it too (`settle_camera` takes it away where it shows no more)."""
    e = b.entity.entity_id
    rows = 1 if b.size != "2x2" else 3 if b.rows_fit >= 3 else 2
    width, height = picture_box(b.size, b.width_mm, b.room_mm or rows * b.row_mm + (rows - 1) * b.gap_mm, b.dpi)
    gone = f"states('{e}') in ('unavailable', 'unknown')"
    word = _jinja_map(b.state_labels, "s")
    why = _camera_why(b)
    bindings = {
        b.key("pic"): {"camera": e, "width": width, "height": height, **_picture_binding(b), "pace": CAMERA_PACE},
        # Not the camera's `entity_picture`: Home Assistant gives every camera one, so it says nothing about a picture.
        b.key("pic_on"): {"template": f"{{{{ 0 if {gone} else 1 }}}}", "as": "number"},
        b.key("why"): {"template": _camera_why(b, sends=True), "as": "string", "default": ""},
        b.key("txt"): {
            "template": f"{{% set s = states('{e}') %}}{{% if {gone} %}}{why}{{% else %}}{{{{ {word} }}}}{{% endif %}}",
            "as": "string",
        },
    }
    component = CAMERA_COMPONENTS[b.size] + ("" if b.touch else STILL)
    tile = _fitted(
        b, Tile(_instance(b, component), bindings, rows=rows, state={b.key("pic_since"): "", b.key("pic_age"): -1})
    )
    if b.card:  # a dashboard card opens Home Assistant's own dialog
        tile.state[b.key("sheet")] = 0
    if b.card or not b.touch:
        return tile
    full = {"camera": e, "fit": "contain", "pace": CAMERA_FULL_PACE}  # no box: the panel's glass
    link, since, age = b.key("big"), b.key("big_since"), b.key("big_age")
    picture = {"type": "image", "src": read(link), "alt": b.name, "fit": "contain", "width": "fill", "height": "fill"}
    line = {"type": "label", "class": "name", "width": "fill", "text-align": "center"}
    said = [  # as the tile's `_why`: full screen never shows an old picture as if it were of now (HA-170)
        line | {"text": read(since), "hidden": check(since, "==", "")},
        line | {"text": read(b.key("why")), "hidden": check(since, "!=", "")},
    ]
    gone_col = {"type": "col", "width": "fill", "height": "fill", "align": "center", "justify": "center", "gap": "2mm"}
    glyph = {"type": "label", "class": "glyph", "text": icons.glyph("camera")}
    missing = gone_col | {"children": [glyph, *said]}
    missing["hidden"] = f"{{{cmp(link, '!=', '')} && {cmp(age, '<=', PICTURE_STAND_SECONDS)}}}"
    picture |= {"age": age, "hidden": f"{{{cmp(link, '==', '')} || {cmp(age, '>', PICTURE_STAND_SECONDS)}}}"}
    # A tap on it, or on why there is none, closes it as the X does. A tap is a press that landed here and was
    # lifted: the one that opened the sheet landed on the tile, the one that closes it is over before the tile is back.
    shown = {"type": "col", "id": f"{b.tid}s_pic", "width": "fill", "height": "fill"}
    shown |= {"class": "head", "on": {"tap": {"set": {b.key("sheet"): 0}}}}
    shown["children"] = [picture, missing]
    sheet = _sheet(b, b.name, shown, anchor="fill")
    sheet.bindings[link] = full
    sheet.state |= {since: "", age: -1}
    return _add(tile, sheet)


def media(b: Build, span: int) -> Tile:
    if not b.touch:
        playing = _fitted(b, Tile(_instance(b, "playing"), _now_playing(b) | _cover(b, CHIP_MM)))
        return _add(playing, _tone(b))
    e = b.entity.entity_id
    target = {"entity_id": e}
    pp = {"entity_id": e, "map": MEDIA_KEYS, "as": "string", "default": icons.glyph("play")}
    play = [{"action": "media_player.media_play_pause", "target": target}]
    if not b.wide:
        t = toggle(b, span)
        if b.plain or t.node["type"] != "tile":  # a bedside key, or no tap: the plain tile
            return t
        t.bindings |= _now_playing(b) | _cover(b, CHIP_MM) | {b.key("pp"): pp}
        t.actions[b.key("pp")] = play
        return _fitted(b, _as(t, "media_compact"))
    tall = b.size == "2x2"
    bindings = {**_now_playing(b), **_cover(b, CHIP_MM), b.key("pp"): pp}
    actions = {
        b.key("prev"): [{"action": "media_player.media_previous_track", "target": target}],
        b.key("pp"): play,
        b.key("next"): [{"action": "media_player.media_next_track", "target": target}],
    }
    if tall:
        volume = f"state_attr('{e}', 'volume_level') | float(0)"
        bindings[b.key("vol")] = {"template": f"{{{{ (({volume}) * 100) | round | int }}}}"}
        actions[b.key("vol")] = [
            {
                "action": "media_player.volume_set",
                "target": target,
                "data": {"volume_level": "{{ (value | float(0)) / 100 }}"},
            }
        ]
    form = ("card_media_volume" if tall else "card_media") if b.card else "media_tall" if tall else "media"
    if b.card:
        bindings[b.key("txt")] = _playing(b)
        del bindings[b.key("title")]
    t = _fitted(b, Tile(_instance(b, form), bindings, actions, rows=3 if tall else 2))
    return _add(t, _tone(b))


def vacuum(b: Build, span: int) -> Tile:
    if _robot_card(b):
        return _robot(b)
    t = toggle(b, span)
    if not _controls(b):
        return t
    t.rows = 2
    t = _as(t, "vacuum")
    t.actions = {
        b.key("go"): _call(b, "vacuum.start"),
        b.key("stop"): _call(b, "vacuum.pause"),
        b.key("dock"): _call(b, "vacuum.return_to_base"),
    }
    return t


def timer(b: Build, span: int) -> Tile:
    e = b.entity.entity_id
    t = toggle(b, span)
    ends = f"as_timestamp(state_attr('{e}', 'finishes_at'), 0)"
    minutes = f"{{{{ [0, (({ends} - as_timestamp(now())) / 60) | round(0, 'ceil') | int] | max }}}}"
    left = b.texts["min_left"].replace("{n}", minutes)
    paused = _jinja_map(b.state_labels, "s")
    # now() makes HA render this again every minute; seconds would need a clock on the panel.
    t.bindings[b.key("txt")] = {
        "template": _known(
            b,
            f"{{% set s = states('{e}') %}}{{% if s == 'active' %}}{left}"
            f"{{% elif s == 'paused' %}}{{{{ {paused} }}}} · {{{{ state_attr('{e}', 'remaining') }}}}"
            f"{{% else %}}{{{{ {paused} }}}}{{% endif %}}",
        )
    }
    if not _controls(b):
        return t
    t.rows = 2
    t = _as(t, "timer")
    t.bindings[b.key("pp")] = {
        "entity_id": e,
        "map": TIMER_KEYS,
        "as": "string",
        "default": icons.glyph("play"),
    }
    t.actions = {
        b.key("pp"): _call(b, f"timer.{{{{ 'pause' if is_state('{e}', 'active') else 'start' }}}}"),
        b.key("cancel"): _call(b, "timer.cancel"),
    }
    return t


# alarm_control_panel's supported_features bits (AlarmControlPanelEntityFeature) and their services.
_ARM = ((1, "arm_home", "alarm_arm_home"), (2, "arm_away", "alarm_arm_away"), (4, "arm_night", "alarm_arm_night"))


def alarm(b: Build, span: int) -> Tile:
    if _part(b, "status"):  # asked for only: a 2x2 alarm was the keypad tile
        return _alarm_card(b)
    attrs = b.entity.attributes
    t = sensor(b, span)
    if b.tap != "toggle":
        return t
    t = _as(t, "opener")
    k = b.key("sheet")
    features = attrs.get("supported_features")
    arms = [(name, svc) for bit, name, svc in _ARM if features is None or int(features) & bit]
    verbs = [("disarm", "alarm_disarm"), *arms]
    coded = attrs.get("code_format") is not None
    # With a code, the sheet key carries it: 1, then a digit per key (so leading zeros count),
    # negated on a mode's tap so the one emitted number is the code and the sheet closes.
    submit = {k: calc(f"0 - {k}")} if coded else {k: 0}
    modes = [_press(f"{b.tid}s_{name}", b.texts[name], {"set": submit, "emit": b.key(name)}) for name, _ in verbs]
    code = "{{ ((value | int(0)) | abs | string)[1:] }}"
    for name, svc in verbs:
        t.actions[b.key(name)] = _call(b, f"alarm_control_panel.{svc}", **({"code": code} if coded else {}))
    if not coded:
        return _add(t, _sheet(b, b.name, _row(*modes, width="fill")))
    dots, keys = _keypad(b)
    return _add(t, _sheet(b, dots, keys, _row(*modes, width="fill"), anchor="fill"))


def _alarm_card(b: Build) -> Tile:
    """An alarm panel's 2x2 tile: its state and who changed it. With `write: true` (and a touch glass) keys arm and
    disarm it, with no code field; an alarm that asks for a code gets a line saying so instead.  @req HA-74"""
    e, attrs = b.entity.entity_id, b.entity.attributes
    bindings = {b.key(p): {"alarm": e, "part": p, "default": forecasts.DASH} for p in alarm_panel.PARTS}
    rows = 3 if b.rows_fit >= 3 else 2
    params: dict[str, Any] = {"l_by": b.texts["changed_by"], "lean": int(rows == 2)}
    actions: dict[str, Any] = {}
    component = "alarm_card"
    if b.opts.get("write") is True and b.touch and b.tap == "toggle":
        if attrs.get("code_format") is not None:
            component, params["note"] = "alarm_card_code", b.texts["alarm_code"]
        else:
            component = "alarm_card_keys"
            supported = attrs.get("supported_features")
            arms = [v for bit, v in zip((1, 2), ALARM_VERBS, strict=True) if supported is None or int(supported) & bit]
            params |= {f"l_{n}": b.texts[n] for n, _, _ in (*ALARM_VERBS, ALARM_DISARM)}
            params |= {f"no_{n}": int(all(n != a[0] for a in arms)) for n, _, _ in ALARM_VERBS}
            for name, service, state in (*arms, ALARM_DISARM):
                guard = {"condition": "template", "value_template": f"{{{{ not is_state('{e}', '{state}') }}}}"}
                step = {"action": f"alarm_control_panel.{service}", "target": {"entity_id": e}}
                actions[b.key(name)] = [{"if": [guard], "then": [step]}]
    return _add(Tile(_instance(b, component, **params), bindings, actions, rows=rows), _tone(b))


def _keypad(b: Build) -> tuple[dict[str, Any], dict[str, Any]]:
    """Six masked dots, and ten digits with a backspace: all on the panel, no round trip."""
    k = b.key("sheet")
    dots = [{"type": "box", "class": "dot", "hidden": calc(f"{k} < {10 ** (i + 1)}")} for i in range(CODE_DIGITS)]
    full = 10**CODE_DIGITS
    keys = [
        _press(f"{b.tid}s_{d}", str(d), {"set": {k: calc(f"{k} < {full} ? {k} * 10 + {d} : {k}")}})
        for d in (1, 2, 3, 4, 5, 6, 7, 8, 9, 0)
    ]
    back = {"set": {k: calc(f"{k} >= 10 ? floor({k} / 10) : 1")}}
    keys.append(_press(f"{b.tid}s_bs", icons.glyph("arrow-left"), back, ["key", "glyph_key"]))
    grid = {"type": "row", "width": "fill", "columns": 6, "gap": "1mm", "children": keys}
    return _row(*dots, justify="center", width="fill", height="7mm"), grid


def date_template(fmt: str, weekdays: str, months: str) -> str:
    """A Jinja template for `fmt` whose day and month names are HA's language's (the glass texts), not strftime's,
    which are always English in HA's Python: `%a` and `%b` from the texts' lists, the rest strftime's numbers."""
    parts: list[str] = []
    for part in re.split(r"(%a|%b)", fmt):
        if part == "%a":
            parts.append(f"{weekdays.split()!r}[now().weekday()]")
        elif part == "%b":
            parts.append(f"{months.split()!r}[now().month - 1]")
        elif part:
            parts.append(f"now().strftime({part!r})")
    return "{{ " + " ~ ".join(parts) + " }}"


def clock(b: Build, span: int) -> Tile:
    """The time is the panel's own (_HHMM); the date a template, sent only when the day turns over. A one-row tile on a
    glass too coarse for both shows the time alone (HA-240)."""
    if b.size == "2x2":
        return Tile({"type": "clock_large", "id": b.tid}, rows=2)
    if not _big_fits(b):
        return Tile(_instance(b, "clock_time"))
    date = date_template(b.texts["date_format"], b.texts["weekdays"], b.texts["months"])
    return Tile(_instance(b, "clock"), {b.key("txt"): {"template": date}})


def page(b: Build, span: int) -> Tile:
    """A tile that shows another page; the compiler fills in which, once pages are laid out."""
    return Tile(_instance(b, "action"), goto=int(b.opts["page"]))


def weather(b: Build, span: int) -> Tile:
    e = b.entity.entity_id
    if b.icon.startswith("mdi:"):
        glyphs = {k: f"mdi:{v}" for k, v in icons.WEATHER_MDI.items()}
    else:
        glyphs = {k: icons.glyph(v) for k, v in icons.WEATHER_ICON.items()}
    unit = f"state_attr('{e}', 'temperature_unit') or {b.temp_unit!r}"
    temp = f"state_attr('{e}', 'temperature')"
    nc = b.texts["not_connected"]
    bindings = {
        # Not `icon`: inside the component that names its parameter, which an engine may read instead (drawn "\ue540").
        b.key("sky"): {"entity_id": e, "map": glyphs, "as": "string", "default": glyphs["partlycloudy"]},
        # The name and the sky above; the temperature below, large (an entity gone reads "Not connected").
        b.key("title"): {
            "template": f"{{{{ {b.name!r} }}}}{{% if has_value({e!r}) %}} · "
            f"{{{{ {_jinja_map(b.state_labels, f'states({e!r})')} }}}}{{% endif %}}"
        },
        b.key("txt"): {
            "template": _known(
                b,
                f"{{% if {temp} is not none %}}{{{{ {_num(b, temp)} }}}} {{{{ {unit} }}}}{{% else %}}{nc}{{% endif %}}",
            )
        },
    }
    if not _part(b, "forecast"):
        return Tile(_instance(b, "weather"), bindings)
    # As many days as the tile's width holds; their arrays from the daily forecast (forecast.py).  @req HA-44
    gap = DAY_GAP * b.dpi / 25.4

    def days(beside: bool) -> int:  # beside the weather now, the row's 2 mm gap too
        inner = b.width_mm - 2 * WEEK["pad_mm"] - (WEEK["now_mm"] + 2 if beside else 0)
        return max(0, min(forecasts.MAX_DAYS, int((inner * b.dpi / 25.4 + gap) // (WEEK["day_px"] + gap))))

    # Below the weather now where the glass shows three rows, or where beside it would hold fewer than three days.
    below = b.rows_fit >= 3 or days(True) < 3
    n = max(1, days(not below))
    week = {"forecast": e, "days": n}
    if b.page:  # a focus page: the whole glass, its days across the full width @req HA-44
        n, below = max(1, days(False)), True
        week = {"forecast": e, "days": n}
    for part in forecasts.PARTS:
        bindings[b.key(part)] = {**week, "part": part, "default": forecasts.empty(part, n)}
    bindings[b.key("days")]["names"] = [b.texts["today"], *b.texts["weekdays"].split()]
    bindings[b.key("glyphs")]["map"] = glyphs
    if b.page:
        return _weather_page(b, bindings, n)
    return Tile(_instance(b, "week" if below else "week_side", shown=n), bindings, rows=3 if below else 2)


def _weather_page(b: Build, bindings: dict[str, Any], n: int) -> Tile:
    """The weather filling the glass (HA-44): its sky and name, the temperature as large as the display face goes, the
    humidity and wind under it, and the days across the whole width."""
    e, k = b.entity.entity_id, b.key
    humidity, wind = f"state_attr('{e}', 'humidity')", f"state_attr('{e}', 'wind_speed')"
    bindings[k("detail")] = {
        "template": f"{{% if {humidity} is not none %}}{{{{ {humidity} | round(0) | int }}}} %   {{% endif %}}"
        f"{{% if {wind} is not none %}}{{{{ {wind} | round(0) | int }}}} "
        f"{{{{ state_attr('{e}', 'wind_speed_unit') or '' }}}}"
        "{% endif %}",
        "default": "",
    }
    head = _row(
        _chip(icon=read(k("sky")), toned=False),
        {
            "type": "label",
            "class": "name",
            "width": "fill",
            "max-lines": 1,
            "text-overflow": "ellipsis",
            "text": read(k("title")),
        },
        width="fill",
    )
    # The number in the display face, its unit beside it in `big` as on the thermostat's page: the face is digits.
    temp = f"state_attr('{e}', 'temperature')"
    del bindings[k("txt")]  # the tile's "14 °C" line; the page reads `now` and `unit`
    bindings[k("now")] = {"template": _known(b, f"{{% if {temp} is not none %}}{{{{ {_num(b, temp)} }}}}{{% endif %}}")}
    bindings[k("unit")] = {
        "template": f"{{% if has_value('{e}') and {temp} is not none %}}"
        f"{{{{ state_attr('{e}', 'temperature_unit') or {b.temp_unit!r} }}}}{{% endif %}}"
    }
    reading = _row(
        {"type": "label", "style": {"font": "display", "color": "fg"}, "text": read(k("now"))}
        | {"when": {"round": {"style": {"font": "title", "color": "fg"}}}},
        {"type": "label", "class": "big", "text": read(k("unit"))},
        align="start",
        width="hug",
        gap="0.5mm",
    )
    detail = {"type": "label", "class": "state", "text": read(k("detail"))}
    head["when"] = {"round": {"hidden": True}}  # its height is the days'
    node = _tile(head, reading, detail, barless(_bound(_WEEK, b, n)), tall=True, id=b.tid, align="center", gap="1.5mm")
    return Tile(node | {"when": {**node.get("when", {}), "round": {"gap": 0}}}, bindings)


def barless(node: Any) -> Any:
    """A week whose bars a round face hides: its column has no height left for a scale (HA-99)."""
    if isinstance(node, list):
        return [barless(v) for v in node]
    if isinstance(node, dict):
        out = {k: barless(v) for k, v in node.items()}
        return out | {"when": {"round": {"hidden": True}}} if _bar(node) else out
    return node


def _bar(node: Any) -> bool:
    """Whether `node` is a day's bar track: a box holding the bar, which is as tall as the day's `tall`."""
    kids = node.get("children", []) if isinstance(node, dict) else []
    return any(isinstance(c, dict) and c.get("height") == "{tall * 1%}" for c in kids)


def _bound(node: Any, b: Build, shown: int) -> Any:
    """A component's week written into a tile: the repeat reads the tile's part keys, its `shown` a number."""
    if isinstance(node, list):
        return [_bound(v, b, shown) for v in node]
    if not isinstance(node, dict):
        return node
    out = {
        k: f"{{i >= {shown}}}" if v == "{i >= shown}" else _bound(v, b, shown)
        for k, v in node.items()
        if k != "binding"
    }
    if "binding" in node:  # only the repeat's own names map to the parts: a child's `has` is the day's, not the array
        out["binding"] = {n: {**v, "$": b.key(v["$"])} for n, v in node["binding"].items()}
    return {k: out[k] for k in node if k in out}


BUILDERS: dict[str, Callable[[Build, int], Tile]] = {
    "light": light,
    "toggle": leveled,
    "button": button,
    "sensor": sensor,
    "climate": climate,
    "media": media,
    "weather": weather,
    "select": select,
    "number": number,
    "cover": cover,
    "fan": leveled,
    "vacuum": vacuum,
    "timer": timer,
    "alarm": alarm,
    "lock": lock,
    "clock": clock,
    "energy_today": energy_today,
    "page": page,
    "camera": camera,
}
