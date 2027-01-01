"""Screen spec: pages of tiles of entities, compiled into a LumiLang document for one panel's glass.

    title: Kitchen                  # optional; the page title of a one-page screen
    header: status | title | none   # optional; the line over the grid: the panel's time (default), the title, nothing
    theme: ha | ha_dark | ha_light | panel | seed | custom:<id>   # optional; the panel's look otherwise
    look: standard | material | glass   # optional; how every tile, sheet and the page are drawn (styles.py)
    tiles: [light.kitchen, climate.kitchen, {entity: media_player.kitchen, size: 2x2}]
    # or pages: [{title: Lights, tiles: [...]}, {title: Climate, tiles: [...]}]
    # or area: this | <area id>    # the room's devices, read from HA's registries at each compile
    exposed_to: conversation       # optional, with area: only the room's entities exposed to that assistant
    empty: No devices here yet     # optional; shown when there are no tiles

A tile is an entity id, or {entity, tile, size, at, name, icon, tap, min, max} where `at` is its [column, row] cell on a
grid page (unplaced or taken: the first free cell), tap is `toggle`,
`none` or an action sequence and min/max scale a sensor's trend; `tile: lumilang` takes a raw LumiLang
`node` with its own `bindings`/`actions`, `tile: clock` shows the time, `tile: page` with `page: n`
shows the spec's nth page, `tile: energy` (2x2 or 3x3) the home's power flow from HA's Energy preferences.
A page that would not fit a panel's widget budget (about 100 on a C3) is split; every page then goes in one
document, the page shown a local state key the panel turns itself.
Only when the pages together exceed the budget is each page its own document, sent as it is turned to.
A panel without touch gets every tile read-only and its pages in turn.
"""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field, replace
from functools import partial
import logging
import math
import re
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import document as documents, energy, history as histories, icons, legacy, styles, theme as looks, vector_icons
from .calls import scripts as script_services
from .camera_feed import FITS
from .const import DOMAIN, TEXTS_CATEGORY
from .display import Display
from .library import (
    CAPS as LIB_CAPS,
    LIBRARY,
    PREFIX as LIB_PREFIX,
    Library,
    LibraryError,
    async_load as async_load_library,
)
from .lumilang import count_nodes, dead_parts
from .outlines import async_outlines
from .own_picture import bindings_of, rewritten
from .stamps import STATE_STAMP_CAP
from .tiles import (
    ALIASES,
    BESIDE_MM,
    BUILDERS,
    CARD_WEAR,
    CHART_CLASSES,
    CHART_COMPONENTS,
    CHIP_MM,
    CLASSES,
    COMPONENTS,
    GLYPH_EM,
    KINDS,
    LABEL_PX,
    NAME_EM,
    NAME_MIN_MM,
    NAME_TWO_LINES_PX,
    NO_ENTITY,
    ROUNDS,
    ROWS,
    SIZES,
    SLIDER_SHARE,
    TEXTS,
    WAIT_KINDS,
    WHILE_CAP,
    WHILE_CLASSES,
    Build,
    Entity,
    Tile,
    as_mdi,
    barless,
    default_kind,
    default_size,
    library_tile,
    marked,
    on_card,
    pictured,
    settle_camera,
    wait_keys,
    waited,
)
from .values import calc, pick as pick_value, read
from .wiring import as_tile, kind_for

_LOGGER = logging.getLogger(__name__)

TAPS = ("toggle", "none")
# What a tile may show beyond its name and state; a tile that lists none shows all it has.
FEATURES = (
    "brightness",
    "color",
    "position",
    "tilt",
    "setpoint",
    "mode",
    "volume",
    "source",
    "speed",
    "forecast",
    "history",
    "agenda",
    "presence",
    "arc",
    "list",
    "robot",
    "status",
)
HOLDS = ("more_info", "none")
# The tiles that are a picture to read: they keep their height on a round face.
CARDS = (
    "week",
    "history",
    *CHART_COMPONENTS,
    "agenda",
    "sun_arc",
    "robot_card",
    "energy_today",
    "alarm_card",
    "alarm_card_code",
    "camera_card",
    "camera_card_still",
    *(f"todo_{r}{t}" for r in (2, 5) for t in ("", "t")),
)
WHILE_CONDITIONS = ("state", "$", "expr")


def _while_entry(entry: Any) -> dict[str, Any]:
    """A `while` look as display-fleet UI-66 writes it: one condition, then the look and its timing."""
    if not isinstance(entry, dict) or sum(k in entry for k in WHILE_CONDITIONS) != 1:
        raise vol.Invalid("a while entry has exactly one of state, $ or expr")
    return entry


PAD, GAP, ROW_H = 2.0, 2.0, 12.0
# The line over the grid: the panel's own time, the page's title, or nothing; it and the page dots each sit in a band
# inside the glass's padding where that is deeper, so neither takes a row (a 3.5" holds three). The dots' band is a
# caption line and BAND_INSET above and below it; the header's one line of the largest HEAD_FONTS role that leaves the
# grid the rows the dots' band would (title on a 3.5", body on a 7").
HEADERS = ("status", "title", "none")
BAND_INSET = 0.75  # mm
HEAD_FONTS = (("title", 22), ("body", 17))  # role, px
# mm: the room a page title is given around its line (half above, half below), the most first
TITLE_AIRS = (2 * 2.0, 2.0)
SCROLL_LANE = 2.5  # mm: a horizontal scroller's bar and its clearance (display-fleet lumilang_layout.inc apply_scroll)
TILE_PAD = 1.5  # mm: the `tile` class's padding
EDGE_ZONE = 4.0  # mm: a touch glass's edge swipe-in zone (TOUCH.md, UI-57); no slider starts inside it
TILE_MIN_W = 32.0  # mm: a 7.5 mm icon, 2 mm, a name worth reading, 3 mm of padding
CARD_PAD = 1.0  # mm: a dashboard card's edge is no glass edge, so nothing swipes in from it  @req HA-110
CARD_COLUMNS = 2  # a card's tile is as wide as the card, or half of it
CARD_ROW, CARD_GAP = 56, 8  # px: Home Assistant's own grid rows, which a card's height is counted in
CARD_ROW_MIN = CHIP_MM + 2 * TILE_PAD  # mm: a card's row holds a tile's icon, as high as its two lines of text
CARD_FRAME = 8  # px: a theme's frame around the card takes up to this much of that height
FOCUS_W = 24.0  # mm: a column narrower than this shows one tile per page, stacked (a round watch face)
MAX_COLUMNS = 6
MAX_DOTS = 8  # past it the dots become "3 / 9"
CAPTION_PX = 12  # the `caption` role: the count's font, and the header's where no larger one fits
HEADER_CLASS = {"status": {"font": "caption", "color": "fg"}}  # its font the grid's `head`
PAGE_DOTS = {
    "page_dot": {"background-color": "surface-3", "border-radius": "0.75mm", "width": "1.5mm", "height": "1.5mm"},
    "page_dot_on": {"background-color": "fg", "border-radius": "0.75mm", "width": "1.5mm", "height": "1.5mm"},
}
SIZED_ICONS = frozenset(vector_icons.sized(COMPONENTS))  # the tiles' own symbols drawn at another size than 24 px
PAGE_VERBS = ("page.next", "page.prev", "page.show")
# The panel firmware's own verbs (restart, Wi-Fi, OTA, navigation): Home Assistant implements none of them, so a
# `sys.` emit is dropped and counted, never fired as an event or run as an action (display-fleet SEC-20).
SYSTEM_PREFIX = "sys."
PAGE_KEY = "page"  # the local state key a document of every page shows its page by
# The page shown: `page` floored. HA's push carries a fraction no earlier push had, so the panel always takes it over a
# local tap's (a server value replaces a local one only when it changed, display-fleet UI-57); taps write whole pages.
SHOWN = f"floor({PAGE_KEY})"
# What a document of every page may cost the panel (display-fleet research/page-navigation.md §3): the pool its widgets
# are charged, hidden pages included (#1445), and the values of its parsed tree, 8 B each in internal RAM (#1448).
POOL_BYTES = 84_800  # ~86.9 KB of the 96 KB pool free, less LUMILANG_POOL_RESERVE
CHROME_BYTES = 640  # a page's chrome (bands, header, grid, dots) charged per widget at a button's 640 B
CHROME = {"status": 10, "title": 5, "none": 4}  # root, two bands, content; the time's row and five labels, or the title
TREE_VALUES = {True: 1_600, False: 800}  # 13 KB above the reserve on an S3 (nodes > 100); a C3's, unmeasured, half
# lumilang_budget.inc node_bytes(): a widget's pool, by type; any other type is charged the most
NODE_BYTES = {"spacer": 384, "row": 416, "col": 416, "box": 416, "shapes": 416, "label": 512, "button": 640}
NODE_BYTES |= {"bar": 704, "arc": 736, "toggle": 800, "slider": 804, "scale": 896}
ROTATE_S = 10  # a panel without touch shows each page this long
MAX_SHEETS = 3  # lumilangcheck refuses a document of more than 4 layers; one stays free for an alert
LAYER_WIDGETS = 3  # a sheet's holder, scrim and sheet: the panel charges every layer, shown or not
AREA_THIS = "this"
# How a page lays its tiles out: `grid` pages by what the glass shows at once, `scroll` is one scrolling grid,
# `carousel` one strip that snaps to a tile, `focus` one tile a page, `hero` a 2x2 first tile across the glass above a
# grid, `list` one scrolling column, `split` the first tile as tall as the page beside a grid, `sections` one scrolling
# grid in groups under headings, `bedside` the panel's own time over up to three round keys (docs/ux/layouts.md).
# `flow` is the design saved as one LumiLang document for every touch screen (document.py), for all its pages.
# Unchosen is `grid`, and a round or narrow glass is `focus` whatever is chosen but `bedside`.
LAYOUTS = ("grid", "scroll", "carousel", "focus", "hero", "list", "split", "sections", "bedside", "flow")
SCROLLING = ("scroll", "carousel", "list", "sections")
FILLS = ("focus", "bedside")  # a page of these is one tile, or the time, filling the room: one cell
KEYS = ("light", "toggle", "button")  # on a focus page, one key the size of the glass whatever their size  @req HA-46
# A bedside page (HA-47): its time is seven-segment digits in `shapes` groups (UI-59), each segment placed in % of its
# group: one group three times as wide as tall, or, where that is larger, the hours over the minutes in two groups
# 1.5 times as wide as tall. Under it, as many round keys as fit, at most BEDSIDE_KEYS.
BEDSIDE_KEYS = 3
READS = ("alarm", "sensor", "weather", "climate", "camera")  # a round key's line is their state; any other's, its name
KEY_MM = (7.0, 14.0)  # a round key's diameter, over TOUCH.md's floor; past the top it takes the time's room
CLOCK_ASPECT, PAIR_ASPECT = 3, 1.5
DIGITS = ("abcdef", "bc", "abdeg", "abcdg", "bcfg", "acdfg", "acdefg", "abc", "abcdefg", "abcdfg", "g")  # 10: a dash
SEG = {"background-color": "fg", "border-radius": "50mm"}  # a radius past half its width: a pill
CLOCK_GLOBALS = {"g.time.hour": 0, "g.time.minute": 0, "g.time.valid": 0}
_VALID = "g.time.valid == 0 ? 10 : "  # dashes until the panel's clock has the time
CLOCK_DIGITS = {  # each digit's value, from the panel's own clock (UI-89, HA-40)
    "h1": calc(_VALID + "floor(g.time.hour / 10)"),
    "h2": calc(_VALID + "g.time.hour % 10"),
    "m1": calc(_VALID + "floor(g.time.minute / 10)"),
    "m2": calc(_VALID + "g.time.minute % 10"),
}


def _segment_classes(prefix: str, width: int) -> dict[str, dict[str, Any]]:
    """A group's segments for digits `width` % of it wide: a fifth of that thick and 12 % of the group tall, a level one
    seven tenths of the digit (a thickness and two gaps short of it)."""
    return {
        f"{prefix}_h": {**SEG, "width": f"{width * 7 // 10}%", "height": "12%"},
        f"{prefix}_v": {**SEG, "width": f"{width // 5}%", "height": "38%"},
    }


SEG_CLASSES = {**_segment_classes("seg", 20), **_segment_classes("pair", 40)}
SEG_CLASSES["seg_dot"] = {**SEG, "width": "4%", "height": "12%"}


def _clock(prefix: str, width: int, digits: dict[str, Any], starts: tuple[int, ...]) -> dict[str, Any]:
    """A `shapes` group of digits `width` % of it wide starting at `starts` %, each segment hidden while its digit's
    value does not light it."""
    mid, t = width // 2, width // 10  # a digit's middle; half a segment's thickness
    at = {"a": (mid, 6), "b": (width - t, 28), "c": (width - t, 72), "d": (mid, 94), "e": (t, 72), "f": (t, 28)}
    at["g"] = (mid, 50)
    kids = []
    for digit, x0 in zip(digits, starts, strict=True):
        for seg, (x, y) in at.items():
            lit = sum(1 << d for d, segs in enumerate(DIGITS) if seg in segs)
            hidden = calc(f"floor({lit} / pow(2, {digit})) % 2 == 0")
            cls = f"{prefix}_{'h' if seg in 'adg' else 'v'}"
            kids.append({"type": "box", "class": cls, "at": [x0 + x, y], "hidden": hidden})
    return {"type": "shapes", "binding": digits, "children": kids}


CLOCK = _clock("seg", 20, CLOCK_DIGITS, (0, 26, 54, 80))
CLOCK["children"] += [{"type": "box", "class": "seg_dot", "at": [50, y]} for y in (30, 70)]
HOURS, MINUTES = (
    _clock("pair", 40, {k: CLOCK_DIGITS[k] for k in pair}, (0, 60)) for pair in (("h1", "h2"), ("m1", "m2"))
)
# A sections page's groups, by entity domain, in the order a group's first tile has; the rest is `other`. Each group's
# heading is the glass text `section_<group>`.
SECTIONS = {
    "light": "lights",
    **dict.fromkeys(("switch", "input_boolean", "fan", "humidifier", "siren", "automation"), "switches"),
    **dict.fromkeys(("climate", "water_heater"), "climate"),
    **dict.fromkeys(("cover", "valve"), "covers"),
    **dict.fromkeys(("lock", "alarm_control_panel"), "security"),
    "media_player": "media",
    **dict.fromkeys(("scene", "script", "button", "input_button"), "scenes"),
    **dict.fromkeys(("sensor", "binary_sensor", "weather", "person", "device_tracker", "camera"), "sensors"),
}
SECTION_H = 5.0  # mm: a section's heading line
GRID_ROWS = 16  # display-fleet lumilang/SPEC.md: a `columns` grid of more rows is laid out as one row
HEAD_RESERVE = 1_024  # B of pool a sections screen keeps back for a heading it repeats (a label, its cell, its text)
# A room's screen: these domains, in this order; the rest of a room stays off it.
ROOM_ORDER = (
    "light",
    "switch",
    "fan",
    "climate",
    "humidifier",
    "cover",
    "valve",
    "lock",
    "media_player",
    "scene",
    "script",
    "sensor",
    "binary_sensor",
)


def _tile_complete(tile: dict[str, Any]) -> dict[str, Any]:
    kind = tile.get("tile")
    if kind == "lumilang" and not isinstance(tile.get("node"), dict):
        raise vol.Invalid("a lumilang tile needs a node")
    if kind == "lumilang":
        node, named = rewritten(tile["node"], tile.get("bindings"))
        if added := bindings_of(named):  # one named by its short name stays: nothing here can look it up
            tile = {**tile, "node": node, "bindings": {**added, **(tile.get("bindings") or {})}}
    if kind == "page" and "page" not in tile:
        raise vol.Invalid("a page tile needs a page")
    if kind not in NO_ENTITY and "entity" not in tile:
        raise vol.Invalid("a tile needs an entity")
    size = tile.get("size")
    if size and kind == "energy_today" and size != "2x2":
        raise vol.Invalid(f"today's energy is a 2x2 tile, not {size}")
    if size and (size not in energy.SIZES if kind == "energy" else size not in SIZES):
        raise vol.Invalid(f"an energy tile is {' or '.join(energy.SIZES)}, and no other tile is {size}")
    return tile


TILE_SCHEMA = vol.Any(
    vol.All(cv.entity_id, lambda e: {"entity": e}),
    vol.All(
        vol.Schema(
            {
                vol.Optional("entity"): cv.entity_id,
                vol.Optional("tile"): vol.In(KINDS + tuple(ALIASES)),
                vol.Optional("size"): vol.In((*SIZES, *energy.SIZES)),
                vol.Optional("at"): vol.All([vol.All(vol.Coerce(int), vol.Range(min=0))], vol.Length(min=2, max=2)),
                vol.Optional("name"): cv.string,
                vol.Optional("icon"): cv.string,
                vol.Optional("tap"): vol.Any(vol.In(TAPS), [dict]),
                vol.Optional("hold"): vol.Any(vol.In(HOLDS), [dict], {vol.Required("page"): vol.Coerce(int)}),
                vol.Optional("features"): [vol.In(FEATURES)],
                vol.Optional("while"): [_while_entry],
                vol.Optional("page"): vol.All(vol.Coerce(int), vol.Range(min=1)),
                # A camera's or a player's picture, written on its image element (CSS object-fit, object-position).
                vol.Optional("fit"): vol.In(FITS),  # @req HA-170
                vol.Optional("object-position"): cv.string,
                vol.Optional("min"): vol.Coerce(float),
                vol.Optional("max"): vol.Coerce(float),
                vol.Optional("chart"): vol.In(histories.CHARTS),  # how a history card draws its hours  @req HA-49
                # an expert's explicit switch: the entity drives this tile although it does not fit it.  @req HA-5
                vol.Optional("write"): bool,  # an alarm panel's keys arm and disarm; off unless true  @req HA-74
                vol.Optional("override"): bool,
                vol.Optional("uid"): cv.string,  # the entity's registry unique id; `entity` caches its id  @req HA-5
                vol.Optional("node"): dict,
                vol.Optional("rows"): vol.All(int, vol.Range(min=1, max=12)),  # a drawn tile's, beside others
                vol.Optional("bindings"): dict,
                vol.Optional("actions"): dict,
                # A tile of a screen an AI drew: where it came from, for "Change with AI" (format 4).  @req HA-174
                vol.Optional("made"): {
                    vol.Required("draft"): vol.Match(r"^d[0-9a-f]{16}$"),
                    vol.Optional("at"): cv.string,
                },
                vol.Optional("field"): cv.string,  # the script field its control drives  @req HA-25
                vol.Optional("data"): dict,  # the script's other fields, as constants  @req HA-25
            }
        ),
        _tile_complete,
    ),
)
PAGE_SCHEMA = vol.Schema(
    {
        vol.Optional("title"): cv.string,
        vol.Optional("layout"): vol.In(LAYOUTS),
        vol.Optional("fill"): bool,  # a grid page's tiles grow over the cells it leaves free
        vol.Required("tiles"): [TILE_SCHEMA],
    }
)


PART_SCHEMA = vol.Schema(
    {
        vol.Required("tile"): TILE_SCHEMA,
        **{vol.Required(k): dict for k in ("bindings", "actions", "state")},
        **{vol.Required(k): int for k in ("rows", "low")},
        vol.Required("size"): cv.string,
        vol.Required("span"): int,
        vol.Required("room"): dict,  # the heights its page gives it
        vol.Required("facts"): vol.Any(None, list),
        vol.Required("mark"): cv.string,
    }
)
SCREEN_SCHEMA = vol.Schema({vol.Optional("title"): cv.string})


def _one_source(spec: dict[str, Any]) -> dict[str, Any]:
    saved = sum(k in spec for k in documents.OWN)
    if saved not in (0, len(documents.OWN)) or sum(k in spec for k in ("tiles", "pages", "area")) not in (
        {0, 1} if saved else {1}
    ):
        raise vol.Invalid("a spec has one of tiles, pages or area, or a document with its parts, screens and places")
    if saved:
        documents.check(spec)
    return spec


def _raw_tiles_in_values(spec: Any) -> Any:
    """A raw LumiLang tile's node holds value strings: one with an old read form is refused, where it is and how to
    rewrite it (a stored design's were taken once, on load, designs.py format 3)."""
    paged = isinstance(spec, dict) and isinstance(spec.get("pages"), list)
    for p, page in enumerate(spec["pages"] if paged else [spec]):
        tiles = page.get("tiles") if isinstance(page, dict) else None
        for t, tile in enumerate(tiles if isinstance(tiles, list) else []):
            raw = isinstance(tile, dict) and tile.get("tile") == "lumilang" and isinstance(tile.get("node"), dict)
            if raw and (left := legacy.old_forms(tile["node"])):
                more = f" and {len(left) - 1} more" if len(left) > 1 else ""
                raise vol.Invalid(
                    f"a lumilang tile's node holds old value forms at {left[0]}{more}: write them as value strings "
                    "(LumiLang's valuemigrate tool does)",
                    path=["pages", p, "tiles", t, "node"] if paged else ["tiles", t, "node"],
                )
    return spec


SPEC_SCHEMA = vol.All(
    _raw_tiles_in_values,
    vol.Schema(
        {
            vol.Optional("title"): cv.string,
            vol.Optional("theme"): vol.Any(vol.In(looks.THEMES), vol.Match(looks.CUSTOM_LOOK)),
            vol.Optional("look"): vol.In(styles.STYLES),
            vol.Optional("layout"): vol.In(LAYOUTS),
            vol.Optional("header"): vol.In(HEADERS),
            vol.Optional("tiles"): [TILE_SCHEMA],
            vol.Optional("pages"): vol.All([PAGE_SCHEMA], vol.Length(min=1)),
            vol.Optional("area"): cv.string,
            # A design saved as its document: what each tile in it is fed by and does, and its pages.  @req HA-311
            vol.Optional("document"): dict,
            vol.Optional("parts"): {cv.string: PART_SCHEMA},
            vol.Optional("screens"): vol.All([SCREEN_SCHEMA], vol.Length(min=1)),
            vol.Optional("places"): {cv.string: {cv.string: dict}},
            vol.Optional("frame"): cv.string,
            vol.Optional("grouped"): True,  # of a document: its tiles in groups under headings, as `sections` has them
            vol.Optional("empty"): cv.string,
            # Somebody else made these tiles: of the web addresses their pictures name, only these are used. @req HA-287
            vol.Optional("pictures"): [cv.string],
            vol.Optional("exposed_to"): vol.Any(None, cv.string),
            # The `ha` library it was saved with (display-fleet HA-10): it compiles with that copy until updated.
            vol.Optional("library"): {
                vol.Required("version"): cv.string,
                vol.Required("sha256"): vol.Match(r"^[0-9a-f]{64}$"),
            },
        }
    ),
    _one_source,
)


# Libraries designs were saved with, by sha256, once loaded (display-fleet HA-10).
LIBRARIES: HassKey[dict[str, Library]] = HassKey(f"{DOMAIN}_libraries")


class SpecError(ValueError):
    """A spec that cannot be compiled for this panel."""


@dataclass
class Context:
    """What the compiler reads from HA: entities as they are now, state names and glass texts in HA's language."""

    entities: dict[str, Entity] = field(default_factory=dict)
    translations: dict[str, str] = field(default_factory=dict)
    temp_unit: str = "°C"
    texts: dict[str, str] = field(default_factory=lambda: dict(TEXTS))
    library: Library | None = None  # the pinned `ha` library, once loaded (FMT-5); None: every tile is this one's
    scripts: dict[str, dict[str, Any]] = field(default_factory=dict)  # a script's {service, fields} (calls.py)
    energy: energy.Setup | None = None  # HA's Energy preferences' power sensors, where a tile shows them (HA-45)
    outlines: dict[str, str] = field(default_factory=dict)  # `mdi:` names the panel lacks or resizes (HA-280)

    def entity(self, entity_id: str) -> Entity:
        if entity_id in self.entities:
            return self.entities[entity_id]
        return Entity(entity_id, entity_id.split(".", 1)[1].replace("_", " ").capitalize())

    def labels(self, domain: str, device_class: str | None) -> dict[str, str]:
        out: dict[str, str] = {}
        for group in ("_", device_class):
            prefix = f"component.{domain}.entity_component.{group}.state."
            out |= {k.removeprefix(prefix): v for k, v in self.translations.items() if k.startswith(prefix)}
        return out


def entity_ids(spec: dict[str, Any]) -> set[str]:
    """Every entity a (validated) spec names."""
    return {t["entity"] for p in _pages(spec) for t in p["tiles"] if "entity" in t}


async def async_texts(hass: HomeAssistant) -> dict[str, str]:
    """The glass texts in HA's language: strings.json's `config_panel.panel`, English where a language lacks one."""
    found = await async_get_translations(hass, hass.config.language, TEXTS_CATEGORY, {DOMAIN})
    prefix = f"component.{DOMAIN}.{TEXTS_CATEGORY}.panel."
    return TEXTS | {k.removeprefix(prefix): v for k, v in found.items() if k.startswith(prefix)}


async def async_context(hass: HomeAssistant, spec: dict[str, Any], texts: dict[str, str] | None = None) -> Context:
    """What `compile_spec` reads from HA for a spec (validated here: raises vol.Invalid)."""
    valid = SPEC_SCHEMA(spec)
    ids = entity_ids(valid)
    domains = {e.split(".", 1)[0] for e in ids}
    translations = await async_get_translations(hass, hass.config.language, "entity_component", domains)
    entities = {}
    for entity_id in ids:
        if (st := hass.states.get(entity_id)) is not None:
            entities[entity_id] = Entity.of(st)
    await _async_state_names(hass, entities)
    _devices_of(hass, entities)
    texts = texts or await async_texts(hass)
    # str(): the unit is an enum, whose repr would land in the templates.
    unit, scripts = str(hass.config.units.temperature_unit), script_services(hass, ids)
    lib = await async_library_for(hass, spec.get("library"))
    shows_energy = any(t.get("tile") == "energy" for p in _pages(valid) for t in p["tiles"])
    setup = await energy.async_setup_of(hass) if shows_energy else None  # @req HA-45
    named = {icons.mdi_name(e.icon) for e in entities.values()} | vector_icons.names_in(valid) | SIZED_ICONS
    named |= {icons.mdi_name(t.get("icon")) for p in _pages(valid) for t in p["tiles"]}
    drawn = await async_outlines(hass, named - {""})
    return Context(entities, translations, unit, texts, lib, scripts, setup, drawn)


def _devices_of(hass: HomeAssistant, entities: dict[str, Entity]) -> None:
    """Each entity's device and its name as a person sees it (HA-211): what splits "Workshop printer Nozzle
    temperature" into the device's name and the entity's own."""
    registry, devices = er.async_get(hass), dr.async_get(hass)
    for entity_id, entity in entities.items():
        entry = registry.async_get(entity_id)
        if entry is not None and entry.device_id and (device := devices.async_get(entry.device_id)) is not None:
            entity.device_id = device.id
            entity.device = device.name_by_user or device.name
        if entry is not None:
            entity.made_for = [dict(entry.capabilities or {}), entry.supported_features]


async def _async_state_names(hass: HomeAssistant, entities: dict[str, Entity]) -> None:
    """Each entity's own state names in HA's language: a select's options, a sensor's enum (its translation_key)."""
    registry = er.async_get(hass)
    keyed = {
        entity_id: (entry.platform, entry.translation_key)
        for entity_id in entities
        if (entry := registry.async_get(entity_id)) is not None and entry.translation_key
    }
    if not keyed:
        return
    platforms = {platform for platform, _ in keyed.values()}
    translations = await async_get_translations(hass, hass.config.language, "entity", platforms)
    for entity_id, (platform, translation_key) in keyed.items():
        prefix = f"component.{platform}.entity.{entity_id.split('.', 1)[0]}.{translation_key}.state."
        names = {k.removeprefix(prefix): v for k, v in translations.items() if k.startswith(prefix)}
        entities[entity_id] = replace(entities[entity_id], state_names=names)


async def async_library_for(hass: HomeAssistant, pin: dict[str, str] | None) -> Library | None:
    """The library a spec was saved with: the one in use when it is that, else its kept copy (`.storage`, from an
    earlier install), else the one in use."""  # @req HA-10
    current = hass.data.get(LIBRARY)
    if not pin or (current and current.sha256 == pin["sha256"]):
        return current
    kept = hass.data.setdefault(LIBRARIES, {})
    if pin["sha256"] not in kept:
        try:
            kept[pin["sha256"]] = await async_load_library(hass, pin["version"], pin["sha256"])
        except LibraryError as err:
            _LOGGER.warning("the ha library %s a design was saved with is not to be had: %s", pin["version"], err)
            return current
    return kept[pin["sha256"]]


def ours(hass: HomeAssistant, e: er.RegistryEntry, device: dr.DeviceEntry | None) -> bool:
    """A panel's own entity: this integration's, or on a device of one of its entries. Never a tile candidate."""
    if e.platform == DOMAIN:
        return True
    entries = (hass.config_entries.async_get_entry(i) for i in device_entry_ids(device)) if device else ()
    return any(c is not None and c.domain == DOMAIN for c in entries)


def device_entry_ids(device: dr.DeviceEntry) -> set[str]:
    """The config entries a device belongs to. Home Assistant 2026.9 keeps one (`config_entry_id`) and deprecates the
    set (`config_entries`, a warning in the log from 2026.12, gone in 2027.10); 2026.2 has only the set."""
    one = getattr(device, "config_entry_id", None)
    return {one} if isinstance(one, str) else set(device.config_entries)


def candidate(hass: HomeAssistant, e: er.RegistryEntry | None, device: dr.DeviceEntry | None = None) -> bool:
    """Whether an entity may be offered or put on a tile: hidden, disabled, config and panels' own left out."""
    if e is None:
        return True
    if device is None and e.device_id:
        device = dr.async_get(hass).async_get(e.device_id)
    return not (e.disabled_by or e.hidden_by or e.entity_category or ours(hass, e, device))


def area_entities(hass: HomeAssistant, area_id: str) -> list[str]:
    """A room's entities for its screen: by ROOM_ORDER, then name; only `candidate`s."""
    devices = dr.async_get(hass)
    found = []
    for e in er.async_get(hass).entities.values():
        device = devices.async_get(e.device_id) if e.device_id else None
        if e.domain not in ROOM_ORDER or not candidate(hass, e, device):
            continue
        if (e.area_id or (device and device.area_id)) != area_id:
            continue
        st = hass.states.get(e.entity_id)
        name = (st and st.attributes.get("friendly_name")) or e.name or e.original_name or e.entity_id
        found.append((ROOM_ORDER.index(e.domain), str(name).casefold(), e.entity_id))
    return [entity_id for *_, entity_id in sorted(found)]


def expand(
    hass: HomeAssistant, spec: dict[str, Any], device_id: str | None, texts: dict[str, str] = TEXTS
) -> dict[str, Any]:
    """A spec with `area` turned into the room's tiles (validated here: raises vol.Invalid)."""
    spec = SPEC_SCHEMA(spec)
    if "area" not in spec:
        return spec
    rest = {k: v for k, v in spec.items() if k != "area"}
    area_id = spec["area"]
    if area_id == AREA_THIS:
        device = dr.async_get(hass).async_get(device_id) if device_id else None
        area_id = device.area_id if device else None
    area = ar.async_get(hass).async_get_area(area_id) if area_id else None
    if area is None:
        return {"empty": texts["no_room"], **rest, "tiles": []}
    empty = texts["empty_room"].format(area=area.name)
    ids = area_entities(hass, area.id)
    if "exposed_to" in spec:
        assistant = spec["exposed_to"]
        ids = [e for e in ids if assistant and async_should_expose(hass, assistant, e)]
    return {"title": area.name, "empty": empty, **rest, "tiles": [_wired(hass, e) for e in ids]}


def _wired(hass: HomeAssistant, entity_id: str) -> str | dict[str, Any]:
    """A room's entity as its tile: the kind wiring gives it where that is not its domain's default."""  # @req HA-5
    if (st := hass.states.get(entity_id)) is None:
        return entity_id
    tile = as_tile(entity := Entity.of(st), kind_for(entity))
    return tile if "tile" in tile else entity_id


def page_names(titles: list[str | None], fallback: str) -> list[str]:
    """Each spec page's name as a select offers it: its title, else `Page n`; a name taken already gets ` (n)`."""
    out: list[str] = []
    for n, title in enumerate(titles, 1):
        name = (title or "").strip() or fallback.replace("{n}", str(n))
        out.append(name if name not in out else f"{name} ({n})")
    return out


def _pages(spec: dict[str, Any]) -> list[dict[str, Any]]:
    if "pages" in spec:
        return spec["pages"]
    if "document" in spec and "tiles" not in spec:
        return documents.pages(spec)
    return [{"title": spec.get("title"), "tiles": spec.get("tiles", [])}]


def _line(dpi: int, px: int = CAPTION_PX) -> float:
    """One line of a `px` font at this dpi, mm: a caption's is the dots' count's."""
    return math.ceil(px * 1.25 / dpi * 25.4 * 10) / 10


@dataclass(frozen=True)
class Grid:
    """How a panel's glass divides into tile cells, in millimetres: `rows` share the room between the header's band
    (`top_mm`) and the dots' (`bottom_mm`), so a page's grid is the same whatever it holds."""

    columns: int
    column_mm: float
    pad_mm: float
    focus: bool = False
    rows: int = 1
    row_mm: float = ROW_H
    top_mm: float = 0.0
    bottom_mm: float = 0.0
    room_mm: float = 0.0  # between the bands
    px_mm: float = (
        0.0  # a pixel: a cell's tile is that much smaller, so rounding to pixels keeps its gaps and the glass
    )
    head: str = "caption"  # the header's font role

    @classmethod
    def for_display(cls, display: Display, header: str | None = None, titled: bool = False) -> Grid:
        w, h = display.mm
        pad = max(PAD, EDGE_ZONE - TILE_PAD) if display.touch else PAD
        if display.card:
            pad = CARD_PAD
        if display.shape == "round":
            # Only the inscribed square is usable on a round glass (TOUCH.md §13).
            pad = (min(w, h) - min(w, h) / math.sqrt(2)) / 2
        usable = w - 2 * pad
        columns = max(1, min(MAX_COLUMNS, int((usable + GAP) // (TILE_MIN_W + GAP))))
        if display.card:
            columns = CARD_COLUMNS if usable >= CARD_COLUMNS * FOCUS_W else 1
        focus = display.shape == "round" or usable < FOCUS_W
        band = _line(display.dpi) + 2 * BAND_INSET
        headed = (header or HEADERS[0]) != "none"
        top = max(pad, band) if headed else pad
        # The dots' band, kept whether or not a screen pages; a card of one screen has no dots to keep it for.
        bottom = max(pad, band) if display.touch and display.card != "one" else pad
        rows_in = lambda room: 1 if focus else max(1, int((room + GAP) // (ROW_H + GAP)))  # noqa: E731
        if display.card and not focus:  # a tile's rows are as low as Home Assistant's, so as many of them fit
            high = (display.h + CARD_FRAME + CARD_GAP) // (CARD_ROW + CARD_GAP)
            # but never so low, beside the header's band and the dots', that a tile's icon and texts are cut
            rows_in = lambda room: max(1, min(high, int((room + GAP) // (CARD_ROW_MIN + GAP))))  # noqa: E731
            if headed:  # the header keeps its size on every card
                top = max(pad, _line(display.dpi, HEAD_FONTS[0][1]))
        rows, head = rows_in(h - top - bottom), "caption"
        # A screen with a page title leaves air around the title's line, taken from what the rows leave over: as many
        # rows as before, so the room is only ever the slack, never a row's height   @req HA-212
        airs = TITLE_AIRS if titled and header == "title" and not display.card else ()
        fitted = False
        for air in (*airs, 0.0) if headed else ():
            for role, px in HEAD_FONTS:
                if rows_in(h - (deep := max(pad, _line(display.dpi, px) + air)) - bottom) == rows:
                    top, head, fitted = deep, role, True
                    break
            if fitted:
                break
        room = h - top - bottom
        row_mm = room if focus else (room - GAP * (rows - 1)) / rows
        cell = (usable - GAP * (columns - 1)) / columns
        return cls(columns, cell, pad, focus, rows, row_mm, top, bottom, room, 25.4 / display.dpi, head)

    def listed(self) -> Grid:
        """A list page's: one column as wide as the grid's columns together; a focus glass stays one."""
        return self if self.focus else replace(self, columns=1, column_mm=self.width(self.columns))

    def focused(self) -> Grid:
        """The grid of a page that shows one tile at a time: one column as wide as the glass allows."""
        if self.focus:
            return self
        return replace(self, columns=1, column_mm=self.width(self.columns), focus=True, rows=1, row_mm=self.room_mm)

    def lead(self) -> int:
        """A split page's first tile's columns: half the grid's; 0 where one column leaves nothing beside it."""
        return 0 if self.focus else self.columns // 2

    def beside(self) -> Grid:
        """The grid beside a split page's first tile: the columns it leaves."""
        return replace(self, columns=self.columns - self.lead())

    def tall(self, rows: int) -> float:
        return rows * self.row_mm + (rows - 1) * GAP

    def width(self, span: int) -> float:
        return span * self.column_mm + (span - 1) * GAP


def pick(asked: str | None, grid: Grid, display: Display) -> tuple[str, str | None]:
    """The layout a page gets on `display`, and why it is not the one asked for: `round`, `narrow` or `touch`."""
    if grid.focus and asked != "bedside":  # one tile a screen whatever else was asked, said to be lost
        why = "round" if display.shape == "round" else "narrow"
        return "focus", why if asked not in (None, "grid", "focus", documents.LAYOUT) else None
    if asked in SCROLLING and not display.touch:
        return "grid", "touch"  # nothing to drag: it pages, and rotates
    if asked == documents.LAYOUT and not display.touch:
        return "grid", None
    if asked == "split" and not grid.lead():
        return "grid", "narrow"  # one column: nothing goes beside the first tile
    return asked or "grid", None


def _mm(v: float) -> str:
    return f"{math.floor(v * 10) / 10:g}mm"


def _slug(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")[:24] or "screen"


# A drawn tile's least size on the glass, px at any density (its parts are px): a line of each font role, a widget's own
# height and the panel's gap between children, as the pinned renderer lays them out.  @req HA-171
DRAWN_LINE = {"caption": 15, "label": 16, "body": 20, "title": 26, "numeral": 46, "display": 63, "icon": 23}
DRAWN_HIGH = {"slider": 14, "bar": 14, "toggle": 28}
DRAWN_GAP = 11
ROWS_DRAWN = 12  # the most rows a drawn tile takes (TILE_SCHEMA `rows`)
DRAWN_MOST, DRAWN_DEEP, DRAWN_FAR = 512, 40, 100_000.0  # parts of one node, nodes deep and px it is reckoned with


def _length(value: Any, dpi: int) -> float | None:
    """A length a node writes: px as a number, or "7mm"; None for `fill`, `%` and `hug`."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        px = value
    elif isinstance(value, str) and value.endswith("mm"):
        try:
            px = float(value[:-2]) * dpi / 25.4
        except ValueError:
            return None
    else:
        return None
    return float(min(max(px, 0), DRAWN_FAR)) if px == px else None  # not NaN


# The dimmed copy of a key that locks while a machine works (draft.py `_locked`) takes the live key's place and size, so
# the two never take room together: only the live one counts.  @req HA-257
LOCK_COPY = re.compile(r"\{(\(.*\) \|\| )?\w+_works==0\}")


def _shown(node: Any, deep: int = 0) -> list[dict[str, Any]]:
    """A node's children that take room, a `repeat`'s written out: at most DRAWN_MOST, each the node itself again,
    never a copy. A document is not trusted: repeats in repeats would otherwise be billions of entries."""
    out: list[dict[str, Any]] = []
    kids = node.get("children")
    for kid in kids if isinstance(kids, list) else []:
        if len(out) >= DRAWN_MOST:
            break
        if not isinstance(kid, dict) or kid.get("hidden") is True:
            continue
        if isinstance(hid := kid.get("hidden"), str) and LOCK_COPY.fullmatch(hid):
            continue
        if kid.get("type") != "repeat":
            out.append(kid)
        elif deep < DRAWN_DEEP and (inner := _shown(kid, deep + 1)):
            count = kid.get("count")
            times = count if isinstance(count, int) else 1
            out += inner * max(0, min(times, 64, DRAWN_MOST // len(inner) + 1))
    return out[:DRAWN_MOST]


KEYS_MOST, MOMENTS_MOST = 4, 512  # the keys a node's parts are reckoned for, and parts times values of one key
# One plain question of a `hidden`: `page != 1`, `room == 'Hall'`, `busy`, `!busy`.
HIDDEN_ASKS = re.compile(r"(!?)([A-Za-z_][\w.]*)|([A-Za-z_][\w.]*)\s*([!=]=)\s*(-?\d+(?:\.\d+)?|'[^'{]*')")
# Where leaving out the brackets would change what a `hidden` says: a bracket beside anything but `||`, or a choice.
HIDDEN_DEEP = re.compile(r"[^|(\s]\s*\(|\)\s*[^|)\s]|\?")


def _shown_for(kid: dict[str, Any]) -> list[tuple[str, bool, set[Any]]]:
    """What must hold for a part to show, as (key, whether it is one of, these values). A `hidden` hides where any of
    its `||` holds, so each one alone says when the part cannot show; one that is not plain is left out, and the part
    then counts as it did."""
    cond = kid.get("hidden")
    if not isinstance(cond, str) or not (cond.startswith("{") and cond.endswith("}")) or HIDDEN_DEEP.search(cond[1:-1]):
        return []
    out: list[tuple[str, bool, set[Any]]] = []
    for term in re.sub(r"[()]", " ", cond[1:-1]).split("||"):
        asks = [HIDDEN_ASKS.fullmatch(part.strip()) for part in term.split("&&")]
        if len(asks) == 1 and asks[0] and (key := asks[0][2]):
            out.append((key, not asks[0][1], {0.0, "''"}))
        elif all(a and a[3] and a[3] == asks[0][3] for a in asks):
            values = {a[5] if a[5][0] == "'" else float(a[5]) for a in asks}
            if len(asks) == 1 or all(a[4] == "!=" for a in asks):  # `a != 1 && a != 2` hides all but the two
                out.append((asks[0][3], asks[0][4] == "!=", values))
    return out


def _moments(node: dict[str, Any], kids: list[dict[str, Any]]) -> list[list[list[dict[str, Any]]]]:
    """`kids` as they show together, for each key that chooses between them: one list for each of its values. Pages, or
    the views of one room or another, are never on the glass at once.  @req HA-171"""
    asks = {id(kid): _shown_for(kid) for kid in node["children"] if isinstance(kid, dict)} if kids else {}
    values: dict[str, set[Any]] = {}
    for of in asks.values():
        for key, one_of, these in of:
            if one_of:
                values.setdefault(key, set()).update(these)
    return [
        [
            [k for k in kids if all((v in these) == one_of for on, one_of, these in asks.get(id(k), ()) if on == key)]
            for v in [*values[key], None]
        ]
        for key in sorted(values)[:KEYS_MOST]
        if len(values[key]) * len(kids) <= MOMENTS_MOST
    ]


def _laid(
    node: dict[str, Any], kids: list[dict[str, Any]], of: dict[int, tuple[float, float]], dpi: int
) -> tuple[float, float]:
    """The size `kids` take beside each other as `node` lays them out, each of the size in `of`; its own without any."""
    sizes = [of[id(kid)] for kid in kids]
    gap = _length(node.get("gap"), dpi)
    gap = DRAWN_GAP if gap is None else gap
    wide = [w for w, _ in sizes]
    high = [h for _, h in sizes]
    kind, columns = node.get("type"), node.get("columns")
    if not kids:
        style = node.get("style") if isinstance(node.get("style"), dict) else {}
        font = style.get("font") or node.get("font")
        return 0.0, float(DRAWN_LINE.get(str(font), 20) if kind == "label" else DRAWN_HIGH.get(str(kind), 0))
    if kind == "row" and isinstance(columns, int) and columns > 0:
        lines = [sizes[i : i + columns] for i in range(0, len(sizes), columns)]
        w = max(sum(x for x, _ in line) + gap * (len(line) - 1) for line in lines)
        return w, sum(max(y for _, y in line) for line in lines) + gap * (len(lines) - 1)
    if kind == "row":
        return sum(wide) + gap * (len(kids) - 1), max(high)
    if kind == "col":
        return max(wide), sum(high) + gap * (len(kids) - 1)
    return max(wide), max(high)


def drawn_size(node: dict[str, Any], dpi: int, deep: int = 0) -> tuple[float, float]:
    """The width and height below which a drawn node's parts are cut, px: fixed sizes, lines of text and gaps (what
    fills or ellipsizes takes none)."""  # @req HA-171
    if deep > DRAWN_DEEP:
        return 0.0, 0.0
    kids = _shown(node, deep)
    of: dict[int, tuple[float, float]] = {}  # each distinct child once, however often a repeat shows it
    for kid in kids:
        if id(kid) not in of:
            of[id(kid)] = drawn_size(kid, dpi, deep + 1)
    w, h = _laid(node, kids, of, dpi)
    for moments in _moments(node, kids):  # no more than the largest of what shows together
        most = [_laid(node, some, of, dpi) for some in moments if some] or [(0.0, 0.0)]
        w, h = min(w, max(x for x, _ in most)), min(h, max(y for _, y in most))
    pad = _length(node.get("padding"), dpi) or 0.0
    w, h = w + 2 * pad, h + 2 * pad
    own_w, own_h = _length(node.get("width"), dpi), _length(node.get("height"), dpi)
    w = w if own_w is None else own_w
    h = h if own_h is None else own_h
    w, h = max(w, _length(node.get("min-width"), dpi) or 0.0), max(h, _length(node.get("min-height"), dpi) or 0.0)
    return min(w, DRAWN_FAR), min(h, DRAWN_FAR)


def drawn_cells(node: dict[str, Any], grid: Grid, dpi: int) -> tuple[int, int, bool]:
    """The rows and columns of `grid` a drawn node needs, and whether even the whole glass is too small for it (rows
    then past the grid's)."""  # @req HA-171
    w, h = drawn_size(node, dpi)
    ppm = dpi / 25.4
    span = 1 if grid.columns < 2 or w <= grid.column_mm * ppm else 2
    rows = 1
    while rows < ROWS_DRAWN and h > grid.tall(rows) * ppm:
        rows += 1
    return rows, span, rows > grid.rows or w > (span * grid.column_mm + (span - 1) * GAP) * ppm


def _apart(tiles: list[Tile]) -> None:
    """Refuse two tiles that use one name for different things. A screen has one value per key and one action list per
    verb, so the later drawing's would take the earlier's place: its value shown, and a tap acting on its device."""
    for what, of in (("value", lambda t: t.bindings), ("action", lambda t: t.actions)):
        seen: dict[str, Any] = {}
        for tile in tiles:
            for name, said in of(tile).items():
                if seen.setdefault(name, said) != said:  # @req HA-171
                    raise SpecError(
                        f'two drawings use the {what} name "{name}" for different things; put them in separate designs'
                    )


def _scrolled(node: dict[str, Any], high: float) -> None:
    """A drawing taller than the whole glass keeps its height and is swiped up to, in place."""  # @req HA-171
    inner = {"type": "col", "width": "fill", "height": math.ceil(high), "gap": 0, "children": node["children"]}
    if node.get("type") == "col":  # its own layout goes in with its parts
        inner |= {k: node[k] for k in ("align", "gap", "padding") if k in node}
    else:
        inner["children"] = [{k: v for k, v in node.items() if k not in ("id", "span")}]
    node.update(type="col", scroll="y", justify="start", children=[inner])


def _tile(
    tile: dict[str, Any],
    tid: str,
    grid: Grid | documents.Cell,
    ctx: Context,
    titles: list[str | None],
    touch: bool = True,
    mdi: bool = False,
    dpi: int = 160,
    rows_fit: int = 99,
    lib: set[
        str
    ] = frozenset(),  # the library `tile`'s params, when the panel draws it: a tile it draws the same may use it
    big: int = 0,  # a hero's or a split page's first tile: drawn 2x2 across this many columns
    room: float = 0.0,  # mm between the bands: what a focus page's energy tile fills
    plain: bool = False,  # its one-row form, whose tap does what it does: a bedside page's round key
    card: bool = False,  # on a dashboard card (HA-110)
) -> Tile:
    kind, fill = tile.get("tile"), 0.0
    if kind == "lumilang":
        node = dict(tile["node"])
        if grid.focus:  # the page is its cell: a node that does not fill it sits in the middle, inside a round face
            fills = {"width": "fill", "height": "fill"} if node.get("height") == "fill" else {}
            node = {"type": "col", "align": "center", "justify": "center", **fills, "children": [node]}
        elif "id" in node:  # its own name stays, inside the tile's
            node = {"type": "col", "width": "fill", "height": "fill", "gap": 0, "children": [node]}
        node["id"] = tid  # the tile the editor selects and moves  @req HA-171
        wide = tile.get("size", "1x1") != "1x1" or drawn_cells(tile["node"], grid, dpi)[1] > 1
        if wide and not grid.focus:
            node["span"] = min(2, grid.columns)
        return Tile(node, dict(tile.get("bindings") or {}), dict(tile.get("actions") or {}), rows=tile.get("rows", 1))
    if kind in NO_ENTITY:
        n = tile.get("page", 0)
        name = titles[n - 1] if 0 < n <= len(titles) else None
        name = name or (
            ctx.texts["page"].format(n=n)
            if kind == "page"
            else ctx.texts["energy_today"]
            if kind == "energy_today"
            else ""
        )
        icon = {"clock": "clock", "energy_today": "plug"}.get(kind, "arrow-right")
        entity = Entity(f"screen.{kind}", name, f"ph:{icon}")
        if kind == "energy":  # @req HA-45
            # It fills a focus page's room, and the room of a glass that shows one row.
            fill = room if grid.focus or rows_fit < 2 else 0.0
        make = partial(energy.tile, setup=ctx.energy, fill_mm=fill, dpi=dpi) if kind == "energy" else BUILDERS[kind]
    else:
        entity = ctx.entity(tile["entity"])
        kind = kind or default_kind(entity.domain)
        kind = ALIASES.get(kind, kind)
        make = BUILDERS[kind]
    size = asked = "2x2" if big else tile.get("size") or default_size(kind, entity)
    if grid.focus and kind in ("climate", "media", "camera"):
        size = "2x2"
    if grid.focus and kind in KEYS:
        size = "1x1"
    span = big or min(int(size[0]), grid.columns)
    b = Build(
        tid=tid,
        entity=entity,
        size=size,
        width_mm=grid.width(span),
        name=tile.get("name") or entity.name,
        icon=icons.pick_mdi(tile.get("icon") or entity.icon, entity.domain, entity.device_class, ctx.outlines)
        if mdi
        else icons.pick(tile.get("icon") or entity.icon, entity.domain, entity.device_class),
        tap=tile.get("tap", "toggle"),
        touch=touch,
        labels=ctx.labels,
        temp_unit=ctx.temp_unit,
        texts=ctx.texts,
        opts=tile,
        rows_fit=rows_fit,
        plain=plain,
        page=grid.focus and grid.column_mm >= FOCUS_W,
        script=ctx.scripts.get(entity.entity_id),
        dpi=dpi,
        room_mm=grid.room_mm if grid.focus else 0.0,
        row_mm=grid.row_mm,
        gap_mm=GAP,
        card=card,
    )
    built = make(b, span)
    short = False
    # A round face: nothing fits below the name, but a week, a history or an agenda, which have no key to press; on a
    # wider one, only keys that fit across the tile (the round 1.43" face holds two).
    narrow = grid.column_mm < FOCUS_W or _keys_mm(built.node) > b.width_mm - 2 * TILE_PAD
    if grid.focus and narrow and built.rows > 1 and built.node.get("type") not in CARDS:
        b.size, b.plain = "1x1", True
        built, short = make(b, span), True
    while not grid.focus:  # a focus page is one tile, as tall as the glass
        # Two columns (a 3.5"): a 2x1 featured tile puts its feature beside its name, one row tall; and any
        # two-row tile does, rather than lose its feature, where the glass shows fewer rows than it needs.
        one_row = touch and grid.columns == 2 and b.size == "2x1" and not card
        if (one_row or built.rows > rows_fit) and built.rows == 2 and built.node.get("type") in ROWS:
            if not _beside(built.node["type"], b.width_mm) and not b.plain:  # its keys would leave no name
                b.size, b.plain = "1x1", True
                built, short = make(b, span), True
                continue
            built.node["type"] = ROWS[built.node["type"]]
            built.rows, short = 1, short or not one_row
        if built.rows <= rows_fit or b.size == "1x1":
            break
        b.size = "2x1" if b.size == "2x2" else "1x1"  # still taller than a page: a size down
        built, short = make(b, span), True
    built.short, built.fitted = short, b.size
    if card:
        built = on_card(b, built)
    if span > 1:
        built.node["span"] = span
    built.node["height"] = "fill" if grid.focus else _mm(fill or grid.tall(built.rows))
    takes_lines = "lines" in COMPONENTS.get(built.node.get("type"), {}).get("params", {})
    rows = 2 if grid.focus else built.rows  # a focus cell is the page's height
    if takes_lines and _two_lines(rows, dpi, b.name, b.width_mm):
        built.node["lines"] = 2
    built.cut = _cut(b.name, _name_lines(built.node), b.width_mm, dpi)
    if lib and not grid.focus:
        library_tile(kind, b, built, lib)
    if touch and kind in WAIT_KINDS and not isinstance(b.tap, list):
        built.state[b.key("busy")] = 0  # the wait for the tap's answer (waits.py); no touch, or its own tap: none
    built.size = asked
    return built


FEATURE_MM = float(CLASSES["feature"]["width"].removesuffix("mm"))
TARGET_GAP_MM = 2.0  # between two keys, this compiler's own, wider than TOUCH.md's 0.2 mm


def _keys_mm(node: dict[str, Any]) -> float:
    """The widest row of feature keys in a tile, side by side with TOUCH.md's gap between them; a key a param of the
    instance hides (`{no_dock > 0}`) is not there."""
    params, widest = node, 0.0

    def walk(n: Any) -> None:
        nonlocal widest
        if isinstance(n, list):
            for v in n:
                walk(v)
            return
        if not isinstance(n, dict):
            return
        if n.get("type") == "row":
            kids = n.get("children", [])
            keys = [c for c in kids if isinstance(c, dict) and c.get("class") == "feature" and not hidden(c)]
            widest = max(widest, len(keys) * FEATURE_MM + max(0, len(keys) - 1) * TARGET_GAP_MM)
        walk(n.get("children"))

    def hidden(key: dict[str, Any]) -> bool:
        flag = re.fullmatch(r"\{(\w+) > 0\}", str(key.get("hidden", "")))
        return bool(flag) and float(params.get(flag.group(1)) or 0) > 0

    walk(COMPONENTS[node["type"]]["root"] if node.get("type") in COMPONENTS else node)
    return widest


def _beside(component: str, width_mm: float) -> bool:
    """Whether `component`'s feature fits beside its name in a tile `width_mm` wide, the name keeping NAME_MIN_MM."""
    inner = width_mm - 2 * TILE_PAD
    need = BESIDE_MM.get(component, SLIDER_SHARE * inner)
    return inner - CHIP_MM - 2 * GAP - need >= NAME_MIN_MM


def size_fits(tile: dict[str, Any], display: Display, ctx: Context, header: str | None = None) -> dict[str, int]:
    """Each size's rows for `tile` as asked, for the sizes taller than `display`'s grid rows: {size: rows it needs}.
    A size missing from the result fits (a glass without touch, one row, fits all)."""
    grid = Grid.for_display(display, header)
    if not display.touch or grid.focus or tile.get("tile") in ("lumilang", "page", "clock"):
        return {}
    tall: dict[str, int] = {}
    for size in SIZES:
        built = _tile({**tile, "size": size}, "t0", grid, ctx, [], True, False, display.dpi)
        if built.rows > grid.rows:
            tall[size] = built.rows
    return tall


def _two_lines(rows: int, dpi: int, name: str = "", width_mm: float = math.inf) -> bool:
    """Whether a tile's name may wrap: a tile taller than one row has the room; a one-row tile, where its
    height less the tile's padding holds two name lines and the state at this glass's dpi. Never where a word of
    `name` is wider than the name's line beside the chip: the engine would break inside it ("Ce/il…"), so the
    name keeps one line and ends in an ellipsis."""
    tall = rows > 1 or (ROW_H - 2 * TILE_PAD) * dpi / 25.4 >= NAME_TWO_LINES_PX
    line_px = (width_mm - 2 * TILE_PAD - CHIP_MM - GAP) * dpi / 25.4
    widest = max((len(word) for word in name.split()), default=0) * GLYPH_EM * LABEL_PX
    return tall and widest <= line_px


READING_TYPES = (
    "reading",
    "reading_toned",
)  # tiles.py: a sensor's tile, whose name wraps only to be read in full (HA-211)


def _name_lines(node: dict[str, Any]) -> int:
    """The lines the component of `node` gives its name: the `max-lines` of its `name` label, or the `lines` it was
    asked for where that is a parameter (a reading's name is one line, beside its big value)."""  # @req HA-211
    if (
        node.get("type") in READING_TYPES
    ):  # its second line is the room a short name wraps in, not one the whole name takes
        return 1
    comp = COMPONENTS.get(node.get("type")) or {}
    found: list[Any] = []

    def walk(n: Any) -> None:
        if isinstance(n, dict):
            if n.get("class") == "name" and n.get("type") == "label":
                found.append(n.get("max-lines", 1))
            for v in n.values():
                walk(v)
        elif isinstance(n, list):
            for v in n:
                walk(v)

    walk(comp.get("root"))
    lines = found[0] if found else 1
    if isinstance(lines, dict):  # {"param": "lines"}: the instance's, else the component's own default
        lines = node.get(lines["param"], (comp.get("params") or {}).get(lines["param"], 1))
    return lines if isinstance(lines, int) and lines > 0 else 1


def _cut(name: str, lines: int, width_mm: float, dpi: int) -> bool:
    """Whether `name` is longer than the `lines` it is given beside the chip in a tile `width_mm` wide: the glass
    would end it in an ellipsis. An estimate by the letters' average width (NAME_EM), the same on both compilers.
    """  # @req HA-211
    line_px = (width_mm - 2 * TILE_PAD - CHIP_MM - GAP) * dpi / 25.4
    return len(name) * NAME_EM * LABEL_PX > lines * line_px


def _own_names(
    page: list[dict[str, Any]], tiles_: list[Tile], ctx: Context, title: str | None, header: str
) -> tuple[dict[int, str], str | None]:
    """The names a page's tiles show, where a tile's own name stands for its full one (HA-211): {the tile's place: its
    own name}, and the title a page that has none is given (the one device its tiles all belong to).

    A tile whose name the person typed keeps it. Of the others that have a device, the tiles of one device on a page
    show the entity's own name when any of them is cut (the part that tells them apart is the part cut), and a lone
    tile that is cut does. Where own names would read alike, every tile of those devices keeps its full name. And the
    own name is used only where the device's name stands on the screen: in the page's title, under the header
    `title`; under any other header the full name stays."""
    found: dict[int, Entity] = {}
    for k, t in enumerate(page):
        typed = t.get("name") or t.get("node") or t.get("tile") in NO_ENTITY
        if t.get("entity") and not typed and (e := ctx.entity(t["entity"])).own:
            found[k] = e
    by_device: dict[str, list[int]] = {}
    for k, e in found.items():
        by_device.setdefault(e.device_id or "", []).append(k)
    chosen = {k: e.own for k, e in found.items() if any(tiles_[j].cut for j in by_device[e.device_id or ""]) and e.own}

    def label(k: int) -> str:
        t = page[k]
        return str(chosen.get(k) or t.get("name") or (ctx.entity(t["entity"]).name if t.get("entity") else "")).lower()

    while alike := {k for k in chosen if any(label(j) == label(k) for j in range(len(page)) if j != k)}:
        apart = {found[k].device_id for k in alike}  # one rule per device: all its tiles use the full name
        chosen = {k: v for k, v in chosen.items() if found[k].device_id not in apart}
    devices = {ctx.entity(t["entity"]).device_id if t.get("entity") else None for t in page}
    one = len(devices) == 1 and None not in devices and all(t.get("entity") for t in page)
    device = found[next(iter(chosen))].device if chosen and one else None
    shown = (title or device) if header == "title" else None  # no other header draws a page's title, typed or not
    standing = {k: v for k, v in chosen.items() if shown and (found[k].device or "").lower() in shown.lower()}
    return standing, shown if standing else title


def _span(tile: Tile) -> int:
    return int(tile.node.get("span", 1))


def _dense(tiles: list[Tile], columns: int) -> list[Tile]:
    """Spec order, except that a tile that fits a line's gap moves up into it (CSS grid's dense)."""
    out, pending, free = [], list(tiles), columns
    while pending:
        pick = next((t for t in pending if _span(t) <= free), None)
        if pick is None:
            free = columns
            continue
        pending.remove(pick)
        out.append(pick)
        free = free - _span(pick) or columns
    return out


def _stacked(component: dict[str, Any], page: bool = False) -> dict[str, Any]:
    """A one-row tile turned on its side for a narrow glass: icon over name over state, centred; `page`, a glass
    wider than a round face, its name in `title` (HA-46)."""
    if not page:
        component = {**component, "root": barless(component["root"])}  # a round face's: no height for a scale
    root = dict(component["root"])
    if root["type"] != "row":
        return component
    kids = []
    for kid in root["children"]:
        if kid.get("class") == "big":  # a setpoint beside the name: the state line and the sheet carry it
            continue
        if kid.get("class") is None and kid["type"] == "col":  # the name and state
            texts = [
                (x | {"text-align": "center"} if x["type"] == "label" else x | {"justify": "center"})  # a clock's HH:MM
                | ({"class": "big"} if page and x.get("class") == "name" else {})
                for x in kid["children"]
            ]
            kid = {**kid, "width": "fill", "children": texts}
        kids.append(kid)
    return {**component, "root": {**root, "type": "col", "justify": "center", "children": kids}}


def _still(v: Any) -> Any:
    """A tree with nothing to touch: no handlers, no drags, no buttons."""
    if isinstance(v, list):
        return [_still(x) for x in v if not (isinstance(x, dict) and x.get("type") == "button")]
    if isinstance(v, dict):
        return {k: _still(x) for k, x in v.items() if k not in ("on", "drag")}
    return v


def _read_only(tile: Tile) -> Tile:
    return Tile(_still(tile.node), tile.bindings, rows=tile.rows, state=tile.state, goto=tile.goto, size=tile.size)


@dataclass
class Lay:
    """What a page's arrangement needs besides its tiles: each split page's first tile, a sections page's headings."""

    leads: set[int] = field(default_factory=set)  # id() of a split page's first tile: as tall as the page
    heads: dict[int, str] = field(default_factory=dict)  # id() of a sections page's tile: its group
    names: dict[str, str] = field(default_factory=dict)  # a group's heading, in the glass's language
    bed: Bed | None = None  # a bedside page's measures on this glass
    header: str = HEADERS[0]  # what the header's band shows
    round: bool = False  # a round glass: the header's line centred
    captions: dict[int, Any] = field(default_factory=dict)  # id() of a round key: the line under it
    ats: dict[int, tuple[int, int]] = field(default_factory=dict)  # id() of a grid page's tile: the cell it asks for
    cells: dict[int, tuple[int, int]] = field(default_factory=dict)  # id() of a grid page's tile: the cell it got
    grown: dict[int, tuple[int, int]] = field(default_factory=dict)  # id() of a filled page's tile: its columns, rows
    filled: dict[int, Grid] = field(default_factory=dict)  # id() of a filled screen's first tile: the screen's grid


@dataclass(frozen=True)
class Bed:
    """A bedside page on one glass, in millimetres: the room inside its padding, its keys and the line under each."""

    width: float
    height: float
    key: float  # a round key's diameter
    keys: int  # the keys a screen holds
    caption: float  # the line under a key and the gap above it; 0 on a round face, where none fits

    @classmethod
    def for_display(cls, display: Display, grid: Grid) -> Bed:
        w, h = (v - 2 * grid.pad_mm for v in display.mm)
        key = max(KEY_MM[0], min(KEY_MM[1], (w - 2 * GAP) / BEDSIDE_KEYS, h * 0.3))
        keys = max(1, min(BEDSIDE_KEYS, int((w + GAP) // (key + GAP))))
        caption = 0.0 if display.shape == "round" else math.ceil(14 * 1.25 / display.dpi * 25.4 * 10) / 10 + 1
        return cls(w, h, key, keys, caption)

    def clock(self, keyed: bool) -> list[dict[str, Any]]:
        """The time as large as the room above the keys' row holds it: in one row, or the hours over the minutes."""
        room = self.height - (self.key + self.caption + GAP if keyed else 0)
        one = min(self.width / CLOCK_ASPECT, room)
        two = min(self.width / PAIR_ASPECT, (room - GAP) / 2)
        if two > one:
            box = {"width": _mm(two * PAIR_ASPECT), "height": _mm(two)}
            return [HOURS | box, MINUTES | box]
        return [CLOCK | {"width": _mm(one * CLOCK_ASPECT), "height": _mm(one)}]


def _heading(text: str, columns: int) -> dict[str, Any]:
    """A section's heading: a caption line across the grid, starting the group's lines."""
    node = {"type": "label", "class": "state", "height": _mm(SECTION_H), "text": text}
    return node | ({"span": columns} if columns > 1 else {})


def _round_key(
    tile: dict[str, Any],
    tid: str,
    bed: Bed,
    ctx: Context,
    titles: list[str | None],
    touch: bool,
    mdi: bool,
    dpi: int,
) -> tuple[Tile, Any]:
    """A bedside page's tile as a round key, and the line under it: its state where that is the news, else its name.
    A tile with no one-row form (a script's slider) stays itself."""
    width = bed.width / bed.keys
    built = _tile({**tile, "size": "1x1"}, tid, Grid(1, width, 0), ctx, titles, touch, mdi, dpi, plain=True)
    if (form := ROUNDS.get(built.node["type"])) is not None:
        built.node = {k: v for k, v in built.node.items() if k not in ("height", "lines")} | {"type": form}
    kind = tile.get("tile") or default_kind(str(tile.get("entity", "")).split(".")[0])
    return built, read(f"{tid}.txt") if ALIASES.get(kind, kind) in READS else built.node.get("name", "")


def _bedside(tiles: list[Tile], lay: Lay, grid_id: str) -> dict[str, Any]:
    """A bedside screen: the panel's own time, as large as its keys leave room for, over the keys."""  # @req HA-47
    bed = lay.bed
    assert bed is not None
    kids = bed.clock(bool(tiles))
    cells = []
    for t in tiles:
        line = {"type": "label", "class": "state", "width": "fill", "text-align": "center", "max-lines": 1}
        caption = [line | {"text-overflow": "ellipsis", "text": lay.captions[id(t)]}] if bed.caption else []
        cells.append({"type": "col", "width": "fill", "align": "center", "gap": "1mm", "children": [t.node, *caption]})
    if cells:
        kids.append({"type": "row", "width": "fill", "children": cells})
    return {"type": "col", "id": grid_id, "width": "fill", "height": "fill", "align": "center"} | {
        "justify": "center",
        "gap": _mm(GAP),
        "children": kids,
    }


def _starts(tiles: list[Tile], heads: dict[int, str]) -> set[int]:
    """The tiles of a sections page that begin a group on it, by id(): its first, and each after another group's."""
    out, before = set(), None
    for t in tiles:
        if (head := heads.get(id(t))) is not None and head != before:
            out.add(id(t))
        before = head
    return out


def _order(tiles: list[Tile], kind: str, grid: Grid, lay: Lay) -> list[Tile]:
    """A page's tiles as the panel lays them: in spec order on a strip or a focus page, a grid page's in its cells'
    reading order (as `_cells` leaves them); a split page's first, then the rest dense beside it; a sections page's
    dense group by group; else dense."""
    if kind in ("carousel", "grid") or grid.focus:
        return tiles
    if tiles and id(tiles[0]) in lay.leads:
        return [tiles[0], *_dense(tiles[1:], grid.beside().columns)]
    if kind == "sections":
        runs: list[list[Tile]] = []
        for t in tiles:
            if not runs or lay.heads.get(id(t)) != lay.heads.get(id(runs[-1][-1])):
                runs.append([])
            runs[-1].append(t)
        return [t for run in runs for t in _dense(run, grid.columns)]
    return _dense(tiles, grid.columns)


def _grouped(
    tiles: list[Tile], costs: list[tuple[int, int]], lay: Lay, columns: int
) -> tuple[list[Tile], list[tuple[int, int]]]:
    """A sections page's tiles group by group, each in the order its first tile has, spec order within; a group's
    first tile carries its heading's cost (a label and its cell)."""
    heads = lay.heads
    ranks: dict[str, int] = {}
    for t in tiles:
        ranks.setdefault(heads[id(t)], len(ranks))
    order = sorted(range(len(tiles)), key=lambda i: ranks[heads[id(tiles[i])]])
    out = [tiles[i] for i in order]
    firsts = _starts(out, heads)
    head = {h: (1, _pool(_heading(lay.names[h], columns), {}) + 64) for h in ranks}
    paid = [
        (c + head[heads[id(t)]][0], p + head[heads[id(t)]][1]) if id(t) in firsts else (c, p)
        for t, (c, p) in ((tiles[i], costs[i]) for i in order)
    ]
    return out, paid


def _fits(tiles: list[Tile], grid: Grid, room: float, kind: str = "grid", lay: Lay | None = None) -> bool:
    """Whether the tiles' lines fit `room` mm tall (a glass nothing scrolls must show every tile) and the panel's grid
    takes them: GRID_ROWS lines at most, a sections page's headings each one. A carousel is no grid. A split page's
    first tile is as tall as the page: the rest must fit beside it."""
    lay = lay or Lay()
    if kind == "carousel":
        return True
    if tiles and id(tiles[0]) in lay.leads:  # the rest dense beside it
        return _fits(tiles[1:], grid.beside(), room, "split")
    begins = _starts(tiles, lay.heads) if kind == "sections" else set()
    lines: list[float] = []
    free = 0
    for t in _order(tiles, kind, grid, lay):
        if id(t) in begins:
            lines.append(SECTION_H)
            free = 0
        if free < _span(t):
            lines.append(0.0)
            free = grid.columns
        lines[-1] = max(lines[-1], grid.tall(t.rows))
        free -= _span(t)
    # The grid's rows fill the room exactly: summing them must not lose the last to rounding (1e-6 mm).
    return len(lines) <= GRID_ROWS and sum(lines) + GAP * (len(lines) - 1) <= room + 1e-6


def _paginate(
    tiles: list[Tile],
    costs: list[tuple[int, int]],
    grid: Grid,
    room: float,
    budget: tuple[int, int],
    dense: bool = True,
    kind: str = "grid",
    lay: Lay | None = None,
) -> list[list[Tile]]:
    """Pages of `tiles` in spec order. `dense`: a later tile that fits a page's gap moves up into it, but only
    where that takes fewer pages than filling in order; order is kept otherwise. A page's first tile goes on it.
    A cost and the budget are (widgets, pool bytes): a page stays under both, as the panel's budget_check does."""
    in_order = _fill(tiles, costs, grid, room, budget, False, kind, lay)
    if not dense:
        return in_order
    packed = _fill(tiles, costs, grid, room, budget, True, kind, lay)
    return packed if len(packed) < len(in_order) else in_order


def _fill(
    tiles: list[Tile],
    costs: list[tuple[int, int]],
    grid: Grid,
    room: float,
    budget: tuple[int, int],
    skip: bool,
    kind: str = "grid",
    lay: Lay | None = None,
) -> list[list[Tile]]:
    """Pages filled in order; `skip`: a tile that doesn't fit is passed over for a later one that does."""
    pages: list[list[Tile]] = []
    rest = list(range(len(tiles)))
    while rest:
        chunk: list[Tile] = []
        nodes = pool = sheets = 0
        for i in list(rest):
            t = tiles[i]
            if chunk and (
                nodes + costs[i][0] > budget[0]
                or pool + costs[i][1] > budget[1]
                or sheets + len(t.layers) > MAX_SHEETS
                or not _fits([*chunk, t], grid, room, kind, lay)
            ):
                if skip:
                    continue
                break
            chunk.append(t)
            nodes += costs[i][0]
            pool += costs[i][1]
            sheets += len(t.layers)
            rest.remove(i)
        pages.append(chunk)
    return pages


def _cells(
    tiles: list[Tile], costs: list[tuple[int, int]], grid: Grid, budget: tuple[int, int], lay: Lay
) -> list[list[Tile]]:
    """A grid page's screens, each tile in a cell (`lay.cells`): one placed `at` a cell of the first screen that is
    free keeps it; the rest, in spec order, take the first screen with a free cell they fit, at its first such cell in
    reading order, else a new screen. A screen stays under the budget, as `_fill`'s do. Each screen's tiles in reading
    order."""  # @req HA-50
    cols, rows = grid.columns, grid.rows
    screens: list[tuple[list[Tile], set[tuple[int, int]], list[int]]] = [([], set(), [0, 0, 0])]

    def shape(t: Tile) -> tuple[int, int]:
        return min(_span(t), cols), min(t.rows, rows)

    def free(occ: set[tuple[int, int]], c: int, r: int, w: int, h: int) -> bool:
        return c + w <= cols and r + h <= rows and all((c + i, r + j) not in occ for i in range(w) for j in range(h))

    def room(screen: tuple[list[Tile], set[tuple[int, int]], list[int]], i: int) -> bool:
        held, _, (nodes, pool, sheets) = screen
        layers = len(tiles[i].layers)
        return not held or (
            nodes + costs[i][0] <= budget[0] and pool + costs[i][1] <= budget[1] and sheets + layers <= MAX_SHEETS
        )

    def take(screen: tuple[list[Tile], set[tuple[int, int]], list[int]], i: int, c: int, r: int) -> None:
        held, occ, spent = screen
        t = tiles[i]
        w, h = shape(t)
        occ.update((c + x, r + y) for x in range(w) for y in range(h))
        held.append(t)
        spent[0], spent[1], spent[2] = spent[0] + costs[i][0], spent[1] + costs[i][1], spent[2] + len(t.layers)
        lay.cells[id(t)] = (c, r)

    rest = []
    for i, t in enumerate(tiles):
        at = lay.ats.get(id(t))
        if at is not None and free(screens[0][1], *at, *shape(t)) and room(screens[0], i):
            take(screens[0], i, *at)
        else:
            rest.append(i)
    for i in rest:
        w, h = shape(tiles[i])
        for screen in screens:
            cells = ((c, r) for r in range(rows) for c in range(cols) if free(screen[1], c, r, w, h))
            if room(screen, i) and (cell := next(cells, None)) is not None:
                take(screen, i, *cell)
                break
        else:
            screens.append(([], set(), [0, 0, 0]))
            take(screens[-1], i, 0, 0)
    return [sorted(held, key=lambda t: lay.cells[id(t)][::-1]) for held, *_ in screens]


def _lone(spec: dict[str, Any]) -> bool:
    """The only tile, on a filled page: drawn as a focus page's, for a grid's tile has nothing to fill it with."""
    pages = _pages(spec)
    return len(pages) == 1 and bool(pages[0].get("fill")) and len(pages[0]["tiles"]) == 1


def _filled(tiles: list[Tile], grid: Grid, lay: Lay) -> None:
    """A filled screen: its rows are those its tiles take, sharing the room, and each tile grows right, then down, over
    the cells left free."""
    at = {id(t): lay.cells[id(t)] for t in tiles}
    size = {id(t): (min(_span(t), grid.columns), min(t.rows, grid.rows)) for t in tiles}
    rows = max(at[k][1] + size[k][1] for k in at)
    taken = {(at[k][0] + x, at[k][1] + y) for k in at for x in range(size[k][0]) for y in range(size[k][1])}
    for t in tiles:
        (col, row), (wide, high) = at[id(t)], size[id(t)]
        while col + wide < grid.columns and not any((col + wide, row + y) in taken for y in range(high)):
            taken |= {(col + wide, row + y) for y in range(high)}
            wide += 1
        while row + high < rows and not any((col + x, row + high) in taken for x in range(wide)):
            taken |= {(col + x, row + high) for x in range(wide)}
            high += 1
        lay.grown[id(t)] = (wide, high)
    share = (grid.room_mm - GAP * (rows - 1)) / rows
    lay.filled[id(tiles[0])] = replace(grid, rows=rows, row_mm=share)


def _seat_mm(t: Tile, kind: str, grid: Grid, lay: Lay, screen: list[Tile]) -> tuple[float, float]:
    """A placed tile's width and height on the glass, as `_content` draws it."""
    if id(t) in lay.leads:
        return grid.width(grid.lead() or 1), grid.room_mm
    if grid.focus:
        return grid.width(grid.columns), grid.room_mm
    if kind == "grid":
        grid = lay.filled.get(id(screen[0]), grid)
    columns, rows = lay.grown.get(id(t), (min(_span(t), grid.columns), t.rows))
    high = grid.tall(rows)
    return grid.width(columns), min(high, grid.room_mm - SCROLL_LANE) if kind == "carousel" else high


def _cost(tile: Tile, components: dict[str, Any] = COMPONENTS) -> int:
    sheets = sum(count_nodes(x["root"], {}) + LAYER_WIDGETS for x in tile.layers)
    return count_nodes(tile.node, components) + sheets


def _pool_cost(tile: Tile, components: dict[str, Any]) -> int:
    """The pool a tile charges the panel, its sheets included (as `_all_pages` charges them)."""
    return _pool(tile.node, components) + sum(_pool(x["root"], components) + 3 * 416 for x in tile.layers)


def compile_spec(
    spec: dict[str, Any],
    display: Display,
    ctx: Context,
    theme: str | None = None,
    page: int = 0,
    colours: dict[str, Any] | None = None,
    design_page: int | None = None,
    style: str | None = None,
    mode: str | None = None,
    titled: bool = False,
    given: list[str | None] | None = None,
) -> dict[str, Any]:
    """One page of a spec as a screen for `display`: document, bindings, state, actions, pages, tiles.

    `page` is a compiled page (what a swipe steps through); `design_page`, when given, a page of the spec, shown
    from its first compiled page: the public `page` of the services and of a page tile.

    `tiles` maps each entity tile's instance id to its entity, so an emit `t3.tap` names what was used.
    `rotate` (seconds) is set when a panel without touch should be shown its next page.

    `theme` is the panel's look, used where the spec names none; `colours`, a theme message, goes into
    the document as hex for a panel that cannot take the message (before UI-61). `style` is the panel's look
    (styles.py), used where the spec names none; `mode` the theme's light or dark, else `colours`' (else dark).
    """
    spec = SPEC_SCHEMA(spec)
    drawn = spec.get("look") or style or styles.STANDARD
    worn = "panel" if drawn != styles.STANDARD else spec.get("theme") or theme or looks.DEFAULT_THEME
    header = spec.get("header") or HEADERS[0]
    titled = titled or any(p.get("title") for p in _pages(spec))
    base = Grid.for_display(display, header, titled)
    if pick(spec.get("layout"), base, display)[0] == documents.LAYOUT:  # a page's own layout does not count
        screen = documents.show(spec, display, ctx, page, design_page)
        document = _dressed(screen["document"], spec, display, ctx, screen["bindings"], drawn, mode, colours, True)
        screen["document"] = looks.apply(document, worn, colours)
        screen["dead"] = _dead(screen["document"], list(enumerate(screen.pop("nodes"))), screen)
        return screen
    grids = {
        "grid": base,
        "scroll": base,
        "carousel": base,
        "focus": base.focused(),
        "hero": base,
        "list": base.listed(),
        "split": base,
        "sections": base,
        "bedside": base.focused(),
    }
    mdi = icons.mdi_capable(display.caps)
    walled = drawn == styles.GLASS and not display.paper  # e-paper has no backdrop
    budget = display.nodes - CHROME[header] - (styles.BACKDROP_NODES if walled else 0)
    room = base.room_mm
    typed = [p.get("title") for p in _pages(spec)]
    titles = list(given) if given else list(typed)  # `given`: a first pass's titles, the derived ones included
    # The `ha` library draws a tile only on a touch panel that announces what it needs (FMT-5).
    lib = ctx.library if ctx.library is not None and display.caps >= LIB_CAPS and display.touch else None
    components = COMPONENTS | ({LIB_PREFIX + k: c for k, c in lib.components.items()} if lib else {})
    lib_params = set((lib.components.get("tile") or {}).get("params") or {}) if lib else set()
    n = 0
    owner: dict[str, str] = {}
    index: dict[int, int] = {}  # id(Tile) -> the tile's place in the spec's flat order
    built: list[tuple[str | None, list[Tile], list[int], str]] = []
    lay = Lay(bed=(bed := Bed.for_display(display, base)), header=header, round=display.shape == "round")
    drawn_least: dict[int, dict[str, int]] = {}  # id(Tile) -> a drawing's least cells
    too_big: dict[int, str] = {}  # id(Tile) -> "scroll" or "cut": bigger than the whole glass
    for pi, p in enumerate(_pages(spec)):
        kind = pick(p.get("layout") or spec.get("layout"), base, display)[0]
        if kind == "grid" and _lone(spec) and not display.card:  # a card is as low as its tile needs
            kind = "focus"
        grid = grids[kind]
        tiles_, costs = [], []
        # A hero page's first tile: 2x2 across the whole width (HA-7). A split page's: as tall as the page, 2x2 on
        # its half where that is two columns or more, else a 1x1 in its one column (a two-column component would
        # not fit it); the rest built for the columns beside it.
        cells = []
        for k in range(len(p["tiles"])):
            lead = kind == "split" and k == 0
            big = grid.columns if kind == "hero" and k == 0 else grid.lead() if lead and grid.lead() > 1 else 0
            own = grid.beside() if kind == "split" and k else replace(grid, columns=1) if lead else grid
            cells.append((lead, big, own, {**p["tiles"][k], "size": "1x1"} if lead and not big else p["tiles"][k]))

        def build(k: int, name: str | None = None, first: int = n, cells: list[Any] = cells) -> Tile:
            _, big, own, asked = cells[k]
            return _tile(
                {**asked, "name": name} if name else asked,
                f"t{first + k}",
                own,
                ctx,
                titles,
                display.touch,
                mdi,
                display.dpi,
                base.rows,
                lib_params,
                big,
                room,
                card=bool(display.card),
            )

        made = [build(k) for k in range(len(cells))] if kind != "bedside" else []
        if (
            made and not display.card
        ):  # a cut name shows as the entity's own, the device's once as the title  @req HA-211
            chosen, titles[pi] = _own_names(p["tiles"], made, ctx, titles[pi], header)
            for k, name in chosen.items():
                made[k] = build(k, name)
        for k, t in enumerate(p["tiles"]):
            lead, _, own, _ = cells[k]
            if kind == "bedside":
                tile, caption = _round_key(t, f"t{n}", bed, ctx, titles, display.touch, mdi, display.dpi)
            else:
                tile = made[k]
            if not display.touch:
                tile = _read_only(tile)
            if t.get("tile") == "lumilang":
                need, span, cut = drawn_cells(t["node"], own, display.dpi)
                if not display.card and kind != "bedside":  # a card is Home Assistant's to size
                    drawn_least[id(tile)] = {"rows": need, "span": span}
                    tile.rows = max(tile.rows, need)  # never cut  @req HA-171
                    if cut:
                        too_big[id(tile)] = "scroll" if display.touch and need > own.rows else "cut"
                        if too_big[id(tile)] == "scroll":
                            _scrolled(tile.node, drawn_size(t["node"], display.dpi)[1])
                if kind not in SCROLLING:  # nothing scrolls: at most the glass's rows
                    tile.rows = min(tile.rows, own.rows)  # @req HA-160
            if kind == "bedside":
                lay.captions[id(tile)] = caption
            if lead:
                lay.leads.add(id(tile))
            if kind == "grid" and "at" in t:
                lay.ats[id(tile)] = (t["at"][0], t["at"][1])
            if kind == "sections":
                group = SECTIONS.get(str(t.get("entity") or "").split(".")[0], "other")
                lay.heads[id(tile)] = group
                lay.names[group] = ctx.texts.get(f"section_{group}") or TEXTS[f"section_{group}"]
            if "entity" in t:
                owner[f"t{n}"] = t["entity"]
            index[id(tile)] = n
            n += 1
            c = 1 if grid.focus else _cost(tile, components)
            if c > budget:
                raise SpecError(
                    f"tile {t.get('entity') or t.get('tile')} alone needs {c} widgets; this panel takes {budget}"
                )
            tiles_.append(tile)
            costs.append((c, 0 if grid.focus else _pool_cost(tile, components)))
        if kind == "sections":
            tiles_, costs = _grouped(tiles_, costs, lay, grid.columns)
        built.append((titles[pi], tiles_, costs, kind))

    # A page was given a title (HA-211): the screen is compiled again, with its air in the grid (HA-212).
    if given is None and header == "title" and any(titles) and (not titled or titles != typed):
        # The second pass knows every page's title from the start, so a page tile names its page as the header does.
        return compile_spec(spec, display, ctx, theme, page, colours, design_page, style, mode, True, list(titles))

    def paginate(room: float, budget: int) -> tuple[list[tuple[str | None, list[Tile], str]], dict[int, int]]:
        # Every glass pages by what it shows at once (a touch glass swipes), so the editor draws each screen. A
        # scrolling page is cut by the node budget alone: what the glass shows at once does not bound it.
        out: list[tuple[str | None, list[Tile], str]] = []
        starts: dict[int, int] = {}  # spec page (1-based) -> its first compiled page
        for number, (title, tiles_, costs, kind) in enumerate(built, 1):
            starts[number] = len(out)
            fit, most = (math.inf, budget) if kind in SCROLLING else (room, 1 if kind == "focus" else budget)
            # The pool left for tiles: the widgets kept back for the chrome and the dots, at a button's price each.
            pool = POOL_BYTES - (display.nodes - budget) * CHROME_BYTES
            if kind == "sections":  # a screen that starts inside a group repeats its heading: kept back; order kept
                most, pool = most - 1, pool - HEAD_RESERVE
            dense = display.touch and kind != "sections"
            if kind == "bedside":  # its keys, a screen's worth at a time, each screen with the time
                parts = [tiles_[k : k + bed.keys] for k in range(0, len(tiles_), bed.keys)] or [[]]
            elif kind == "grid":  # each tile in a cell: the cell it asks for, else the first free one
                parts = _cells(tiles_, costs, grids[kind], (most, pool), lay)
            else:
                parts = _paginate(tiles_, costs, grids[kind], fit, (most, pool), dense, kind, lay) or [[]]
            out += [(_part(title, k) if len(parts) > 1 else title, chunk, kind) for k, chunk in enumerate(parts, 1)]
        return out, starts

    pages, first = paginate(room, budget)
    strip = 0.0  # the dots' band under the grid, mm; 0 without dots
    if len(pages) > 1 and display.touch and any(k != "bedside" for *_, k in pages):  # no touch rotates: no dots
        # The dots sit in their own band, but cost nodes; more pages can mean more dots, so settle it.
        most = max((c for _, _, costs, k in built if k != "bedside" for c, _ in costs), default=0)
        reserve = 0
        while (need := _dots_cost(len(pages))) > reserve and most <= budget - need:
            reserve, strip = need, base.bottom_mm
            pages, first = paginate(room, budget - reserve)
        if reserve < _dots_cost(len(pages)):  # a lone tile leaves no room for the dots: none
            pages, first = paginate(room, budget)
            strip = 0.0
    if design_page is not None:
        page = first.get(max(0, min(design_page, len(first) - 1)) + 1, 0)
    page = max(0, min(page, len(pages) - 1))
    title, _, kind = pages[page]
    grid = grids[kind]
    fills = [p.get("fill") and k == "grid" for p, (*_, k) in zip(_pages(spec), built, strict=True)]
    fill = {id(t) for filled, (_, ts, *_) in zip(fills, built, strict=True) if filled for t in ts}
    for _, ts, _ in pages:
        if ts and id(ts[0]) in fill:
            _filled(ts, grids["grid"], lay)
    for _, ts, k in pages:
        for t in ts if k != "bedside" else ():
            settle_camera(t, *_seat_mm(t, k, grids[k], lay, ts), display.mm, display.dpi)
    every = [t for _, ts, _, _ in built for t in ts]
    for t in every:
        if t.goto is not None and display.touch:
            if t.goto not in first:
                raise SpecError(f"a page tile shows page {t.goto}; the spec has {len(first)}")
            goto = {"device_id": "{{ device_id }}", "page": t.goto - 1}  # the services' page is the spec's
            t.actions = {f"{t.node['id']}.tap": [{"action": f"{DOMAIN}.page", "data": goto}]}
    doc_id = f"ha_{_slug(spec.get('title') or pages[0][0])}"
    empty = spec.get("empty") or ctx.texts["empty"]
    looks_while = WHILE_CAP in display.caps

    def inline(ts: list[Tile]) -> tuple[dict[str, Any], dict[str, Any]]:
        return lib.inline({t.node["type"] for t in ts if t.node["type"].startswith(LIB_PREFIX)}) if lib else ({}, {})

    laid = [(t, _order(ts, k, grids[k], lay), k) for t, ts, k in pages]
    shown = [t for _, ts, _ in laid for t in ts]
    document, why = None, None
    if len(pages) > 1:
        document, why = _all_pages(doc_id, laid, grids, display, empty, strip, looks_while, inline(shown), lay)
        if document and ctx.outlines:  # an outline is more values than the image it stands for
            held = _outlined(
                as_mdi(deepcopy(document)) if mdi else deepcopy(document), spec, display, ctx, _bound(shown)
            )
            if (values := _values(held)) > (most := TREE_VALUES[display.nodes > 100]):
                document, why = None, f"every page together is {values} values to hold parsed; the panel keeps {most}"
    if document is None:
        shown = laid[page][1]
        document = _document(
            doc_id + (f"_{page + 1}" if len(pages) > 1 else ""),
            title,
            shown,
            grid,
            kind,
            len(pages),
            empty,
            display.touch,
            page if strip else None,
            looks_while,
            inline(shown),
            lay,
        )
    if "bedside" in {k for *_, k in (laid if why is None and len(pages) > 1 else [laid[page]])}:
        document = _bedded(document, bed)
    elif any(t.node.get("type") == "clock" for t in shown):  # a clock tile reads the panel's time
        document = {**document, "globals": dict(CLOCK_GLOBALS)}
    document = _dressed(document, spec, display, ctx, _bound(shown), drawn, mode, colours, looks_while)
    document = looks.apply(document, worn, colours)
    _apart(every)
    bindings: dict[str, Any] = {}
    actions: dict[str, Any] = {}
    state: dict[str, Any] = {PAGE_KEY: page} if why is None and len(pages) > 1 else {}
    for t in shown:  # every page's when the document holds them all: a page not shown is patched all the same
        bindings |= t.bindings
        state |= t.state
    for t in every:  # instance ids are unique across the pages: a tap from any of them is answered
        actions |= t.actions
    dead = _dead(
        document, [(index[id(t)], t.node) for t in every], {"bindings": bindings, "state": state, "actions": actions}
    )
    screen = {
        "document": document,
        "bindings": bindings,
        "state": state,
        "actions": actions,
        "pages": len(pages),
        "page": page,
        "tiles": dict(owner),  # every page's, so a device trigger lists each tile of the screen
        "dead": dead,
        "starts": [first[k] for k in sorted(first)],  # each spec page's first compiled page
        "dots": strip or None,
        "titles": [t for t, *_ in pages],
        "titled": titled,  # a page has a title, so the grid has air for it (HA-212)
        "page_names": page_names([p.get("title") for p in _pages(spec)], ctx.texts.get("page") or TEXTS["page"]),
        # Every page's tiles in the order the panel lays them, for an editor's layout.
        "placed": [
            [
                {
                    "index": index[id(t)],
                    "span": 1 if k in FILLS else lay.grown.get(id(t), (_span(t),))[0],
                    "rows": 1 if k in FILLS else lay.grown.get(id(t), (0, t.rows))[1],
                    "size": t.size,
                }
                | ({"short": True, "fitted": t.fitted} if t.short else {})
                | ({"lead": True} if id(t) in lay.leads else {})
                | ({"drawn": drawn_least[id(t)]} if id(t) in drawn_least else {})
                | ({"too_big": too_big[id(t)]} if id(t) in too_big else {})
                | ({"section": True} if id(t) in begins else {})
                | ({"seat": [min(_span(t), base.columns), t.rows]} if id(t) in lay.grown else {})
                | (dict(zip(("col", "row"), lay.cells[id(t)], strict=True)) if k == "grid" else {})
                for t in p
            ]
            for _, p, k in laid
            for begins in [_starts(p, lay.heads) if k == "sections" else set()]
        ],
    }
    if any(k != ("focus" if base.focus else "grid") for *_, k in pages):
        screen["layouts"] = [k for *_, k in pages]  # each compiled page's, where any is not the glass's own
    if lay.filled:  # each filled screen's rows, by its number: fewer than the glass's, each taller
        grown = {n: lay.filled[id(p[0])].rows for n, (_, p, _) in enumerate(laid) if p and id(p[0]) in lay.filled}
        screen["filled"] = grown
    if len(pages) > 1:
        screen["local"] = why is None  # the panel turns its pages itself; else each page is a document HA sends
        if why:
            screen["why"] = why
    if not display.touch and len(pages) > 1:
        screen["rotate"] = ROTATE_S
    return screen


def _dead(document: dict[str, Any], tiles: list[tuple[int, dict[str, Any]]], screen: dict[str, Any]) -> list[Any]:
    """A part nothing answers or feeds is a warning (display-fleet HA-12), never a refusal (HA-13): on its tile."""
    handled, sent = {*screen["actions"], *PAGE_VERBS}, {*screen["bindings"], *screen["state"]}
    comps = document.get("components") or {}
    sent |= {key for _, node in tiles for key in wait_keys(node)}  # a chip's wait look: unsent, it reads 0, no wait
    dead = dead_parts(document, handled, sent)
    for index, node in tiles if dead else []:
        mine = {d["name"] for d in dead_parts({"root": node, "components": comps}, handled, sent)}
        for d in dead:
            if d["name"] in mine:
                d.setdefault("index", index)
    return dead


def _bound(tiles: list[Tile]) -> dict[str, Any]:
    return {k: b for t in tiles for k, b in t.bindings.items()}


def _dressed(
    document: dict[str, Any],
    spec: dict[str, Any],
    display: Display,
    ctx: Context,
    bindings: dict[str, Any],
    drawn: str,
    mode: str | None,
    colours: dict[str, Any] | None,
    looks_while: bool,
) -> dict[str, Any]:
    """`document` in the look `drawn`, its icons as the panel draws them."""
    mode = mode or (colours or {}).get("mode") or "dark"
    soft = styles.SOFT_CAP in display.caps
    document = styles.apply(marked(document, ctx.texts["decimal"]), drawn, mode, looks_while, display.paper, soft)
    if icons.mdi_capable(display.caps):
        document = as_mdi(document)
    return _outlined(document, spec, display, ctx, bindings)


def _outlined(
    document: dict[str, Any], spec: dict[str, Any], display: Display, ctx: Context, bindings: dict[str, Any]
) -> dict[str, Any]:
    """`document` with its icons as outlines where the panel's bitmap is no match; one that finds no room is what its
    entity had before outlines were."""  # @req HA-280
    near = {}
    for t in (t for p in _pages(spec) for t in p["tiles"] if "entity" in t):
        e = ctx.entity(t["entity"])
        icon = t.get("icon") or e.icon
        near[icons.mdi_name(icon)] = icons.pick_mdi(icon, e.domain, e.device_class).removeprefix("mdi:")
    return vector_icons.draw(document, ctx.outlines, display.dpi, display.nodes > 100, near, bindings)


def _all_pages(
    doc_id: str,
    pages: list[tuple[str | None, list[Tile], str]],
    grids: dict[str, Grid],
    display: Display,
    empty: str,
    strip: float,
    looks_while: bool,
    lib: tuple[dict[str, Any], dict[str, Any]],
    lay: Lay,
) -> tuple[dict[str, Any] | None, str | None]:
    """Every page in one document, or None and why the panel can't hold them: then HA sends a page at a time."""
    focus = {grids[k].focus for *_, k in pages}
    if len(focus) > 1:  # a tile's component is stacked on a focus page and not elsewhere: one name, two shapes
        return None, "focus pages beside others"
    sheets = sum(len(t.layers) for _, ts, _ in pages for t in ts)
    if sheets > MAX_SHEETS:
        return None, f"{sheets} sheets across the pages; a document takes {MAX_SHEETS}"
    grid = grids["focus" if focus.pop() else "grid"]
    shared = STATE_STAMP_CAP in display.caps
    doc = _paged_document(doc_id, pages, grids, grid, empty, display.touch, strip, looks_while, lib, shared, lay)
    comps = doc.get("components") or {}
    nodes = count_nodes(doc["root"], comps) + sum(
        count_nodes(x["root"], comps) + LAYER_WIDGETS for x in doc.get("layers") or []
    )
    if nodes > display.nodes:
        return None, f"every page together is {nodes} widgets; this panel takes {display.nodes}"
    if (
        pool := _pool(doc["root"], comps) + sum(_pool(x["root"], comps) + 3 * 416 for x in doc.get("layers") or [])
    ) > POOL_BYTES:
        return None, f"every page together charges {pool} B of the panel's widget pool; it has {POOL_BYTES}"
    if (values := _values(doc)) > (most := TREE_VALUES[display.nodes > 100]):
        return None, f"every page together is {values} values to hold parsed; the panel keeps {most}"
    return doc, None


def _bedded(doc: dict[str, Any], bed: Bed) -> dict[str, Any]:
    """A document with a bedside screen: the panel's globals its time reads, and its segments' and keys' classes."""
    key = {"width": _mm(bed.key), "height": _mm(bed.key), "border-radius": _mm(bed.key / 2)}
    classes = {**SEG_CLASSES, "round_key": key}
    return {**doc, "classes": {**doc["classes"], **classes}, "globals": dict(CLOCK_GLOBALS)}


def _pool(node: Any, components: dict[str, Any]) -> int:
    """The pool the panel charges a node before building it (lumilang_budget.inc cost_walk), hidden or not."""
    if not isinstance(node, dict):
        return 0
    if node.get("type") == "repeat":  # no widget: its children, `count` times
        return int(node.get("count", 0)) * sum(_pool(k, components) for k in node.get("children") or [])
    comp = components.get(node.get("type"))
    if isinstance(comp, dict):
        own = _pool(comp["root"], components)
    else:
        kind, text = node.get("type"), node.get("text")
        own = NODE_BYTES.get(kind, 804)
        line = (len(text.encode()) + 1 if isinstance(text, str) else 64) if text is not None else 0
        own += line if kind == "label" else 512 + line if kind in ("button", "arc") and text is not None else 0
    kids = [] if node.get("type") == "shapes" else node.get("children") or []  # a group draws its own (UI-59)
    cells = 64 * len(kids) if "columns" in node else 0
    return own + cells + sum(_pool(k, components) for k in kids)


def _values(v: Any) -> int:
    """The values a JSON document parses into: every object, array and scalar (luminode's, 8 B each)."""
    if isinstance(v, dict):
        return 1 + sum(_values(x) for x in v.values())
    if isinstance(v, list):
        return 1 + sum(_values(x) for x in v)
    return 1


def _part(title: str | None, part: int) -> str:
    """A page's title on its `part`-th screen: as written on the first, `Title (2)` from the second (a title ending in a
    number would read as twice numbered); an untitled page's screens are numbered alone."""
    if not title:
        return str(part)
    return title if part == 1 else f"{title} ({part})"


def _turn(step: int, last: int | str) -> dict[str, Any]:
    """A swipe's page, written on the panel: page.show reports it (`from` the key), so HA learns it with no reply.
    `last`: the last page, or the state key that holds it."""
    k = SHOWN
    to = f"{k} >= {last} ? 0 : {k} + 1" if step > 0 else f"{k} <= 0 ? {last} : {k} - 1"
    return {"set": {PAGE_KEY: calc(to)}, "emit": PAGE_VERBS[2]}


def _two_digits(key: str) -> list[dict[str, Any]]:
    zero = {"type": "label", "class": "status", "text": "0", "hidden": calc(f"{key} >= 10")}
    return [zero, {"type": "label", "class": "status", "text": read(key)}]


# The status header's time: HH:MM in 24 hours from the panel's own clock (UI-89, HA-40), hidden until it is synced.
STATUS = {
    "type": "row",
    "gap": 0,
    "hidden": "{g.time.valid == 0}",
    "children": [
        *_two_digits("g.time.hour"),
        {"type": "label", "class": "status", "text": ":"},
        *_two_digits("g.time.minute"),
    ],
}


def _head(grid: Grid, lay: Lay, titles: list[str | None], paged: bool) -> dict[str, Any]:
    """The header's band over the grid: the panel's time, the page's title (each page's, shown with it), or nothing."""
    # @req HA-50
    band = {"type": "row", "id": "head", "width": _mm(grid.width(grid.columns)), "height": _mm(grid.top_mm)}
    band |= {"align": "center"} | ({"justify": "center"} if lay.round else {})
    if lay.header == "status":
        return band | {"children": [STATUS]}
    if lay.header == "title":
        line = {"type": "label", "class": "status", "width": "fill", "max-lines": 1}
        line |= {"text-align": "center"} if lay.round else {}
        names = [line | {"text": t or ""} | ({"hidden": _on_page(k)} if paged else {}) for k, t in enumerate(titles)]
        return band | {"children": names}
    return band


def _foot(grid: Grid, dots: dict[str, Any] | None) -> dict[str, Any]:
    """The dots' band under the grid: the dots, or nothing where the screen does not page."""
    band = {"type": "row", "id": "dots", "width": _mm(grid.width(grid.columns)), "height": _mm(grid.bottom_mm)}
    return band | ({"align": "center"} | {k: v for k, v in dots.items() if k not in ("id", "width")} if dots else {})


def _dots_cost(pages: int) -> int:
    """The widgets `_dots` adds: a dot a page, or one label past MAX_DOTS."""
    return 1 if pages > MAX_DOTS else pages


def _dots(pages: int, page: int) -> dict[str, Any]:
    """Where this page sits among the screen's pages: a dot each, the current one lit; a count past MAX_DOTS."""
    if pages > MAX_DOTS:
        count = {"type": "label", "class": "state", "width": "fill", "text-align": "center"}
        return {"justify": "center", "children": [count | {"text": f"{page + 1} / {pages}"}]}
    dots = [{"type": "box", "class": "page_dot_on" if k == page else "page_dot"} for k in range(pages)]
    return {"justify": "center", "gap": "1.5mm", "children": dots}


def _paged_dots(pages: int) -> dict[str, Any]:
    """`_dots` for every page at once: the lit dot (or the count) follows the page key. They only show where the
    screen is: a swipe turns the page. A dot to tap would be a 6.5 mm target, in a band that would then take a row."""
    if pages > MAX_DOTS:
        counts = [
            {"type": "label", "class": "state", "width": "fill", "text-align": "center", "text": f"{k + 1} / {pages}"}
            | {"hidden": _on_page(k)}
            for k in range(pages)
        ]
        return {"justify": "center", "children": counts}
    dots = [{"type": "box", "class": pick_value(f"{SHOWN} == {k}", "page_dot_on", "page_dot")} for k in range(pages)]
    return {"justify": "center", "gap": "1.5mm", "children": dots}


def _pct(v: float) -> float:
    return math.floor(v * 100 + 0.5) / 100


def _focus_w(grid: Grid, lay: Lay) -> str:
    """A focus page's tile: as wide as the glass less a pixel; a round face's, its inscribed square four pixels short
    each way (as tall), so no corner leaves the disc."""
    return _mm(grid.width(grid.columns) - (4 if lay.round else 1) * grid.px_mm)


def _content(
    tiles: list[Tile], grid: Grid, kind: str, empty: str, grid_id: str = "grid", lay: Lay | None = None
) -> list[dict[str, Any]]:
    """A page's tiles as the glass lays them: stacked one a screen, a snapping strip, a split page's first tile beside
    a grid of the rest, a scrolling grid (a sections page's with each group under its heading), or a grid page's in
    their cells; a bedside page's time."""
    lay = lay or Lay()
    if kind == "bedside":
        return [_bedside(tiles, lay, grid_id)]
    width = _mm(grid.width(grid.columns))
    if tiles and id(tiles[0]) in lay.leads:
        lead, beside = tiles[0], grid.beside()
        node = {k: v for k, v in lead.node.items() if k != "span"} | {"width": _mm(grid.width(grid.lead()))}
        kids = [node | {"height": "fill"}]
        if rest := tiles[1:]:
            kids.append(
                {"type": "row", "width": "fill", "height": "fill", "columns": beside.columns, "gap": _mm(GAP)}
                | {"scroll": "y", "children": [t.node for t in rest]}
            )
        return [{"type": "row", "id": grid_id, "width": width, "height": "fill", "gap": _mm(GAP), "children": kids}]
    if grid.focus and tiles:
        inset = {"height": _mm(grid.room_mm - 4 * grid.px_mm)} if lay.round else {}
        return [{**t.node, "width": _focus_w(grid, lay)} | inset for t in tiles]
    if kind == "carousel" and tiles:
        # One strip, a snap to each tile: a card is as wide as its cells, so `100%` (the strip) never sizes it.
        # No taller than the strip less its scrollbar's lane: a card the room's height overflows it, and the strip's
        # sideways drag scrolls nothing.
        high = grid.room_mm - SCROLL_LANE
        cards = [
            {k: v for k, v in t.node.items() if k != "span"}
            | {"width": _mm(grid.width(_span(t))), "height": _mm(min(grid.tall(t.rows), high))}
            for t in tiles
        ]
        row = {"type": "row", "id": grid_id, "width": width, "height": "fill", "align": "center", "gap": _mm(GAP)}
        return [row | {"scroll": "x", "scroll-snap": "child", "children": cards}]
    if kind == "grid" and tiles:
        # Each tile's centre at its cell's, in % of the grid's box: a tile spans rows as well as columns, which a
        # `columns` grid cannot, and nothing scrolls.
        grid = lay.filled.get(id(tiles[0]), grid)
        wide, high, cells = grid.width(grid.columns), grid.room_mm, []
        for t in tiles:
            col, row = lay.cells[id(t)]
            columns, rows = lay.grown.get(id(t), (_span(t), t.rows))
            w, h = grid.width(columns), grid.tall(rows)
            x, y = col * (grid.column_mm + GAP) + w / 2, row * (grid.row_mm + GAP) + h / 2
            node = {k: v for k, v in t.node.items() if k != "span"} | {"width": _mm(w - grid.px_mm)}
            cells.append(node | {"height": _mm(h - grid.px_mm), "at": [_pct(x / wide * 100), _pct(y / high * 100)]})
        return [{"type": "box", "id": grid_id, "width": width, "height": "fill", "children": cells}]
    if tiles:
        begins = _starts(tiles, lay.heads) if kind == "sections" else set()
        heads = [[_heading(lay.names[lay.heads[id(t)]], grid.columns)] if id(t) in begins else [] for t in tiles]
        return [
            {
                "type": "row",
                "id": grid_id,
                "width": width,
                "height": "fill",
                "columns": grid.columns,
                "gap": _mm(GAP),
                "scroll": "y",
                "children": [n for head, t in zip(heads, tiles, strict=True) for n in (*head, t.node)],
            }
        ]
    # As tall as a page of tiles, so that the dots' band stays at the glass's foot.
    note = {"type": "label", "class": "state", "width": "fill", "text-align": "center", "max-lines": 6, "text": empty}
    return [{"type": "col", "class": "state", "width": "fill", "height": "fill", "children": [note]}]


def _shell(
    doc_id: str,
    children: list[dict[str, Any]],
    tiles: list[Tile],
    grid: Grid,
    touch: bool,
    dotted: bool,
    swipe: bool | dict[str, Any],  # a dict: the swipe map itself
    looks_while: bool,
    lib: tuple[dict[str, Any], dict[str, Any]],
    banded: bool = True,  # children are the header's band, the content and the dots' band; else padded (bedside)
) -> dict[str, Any]:
    """The document around a screen's nodes: its classes, the components and layers its tiles use, its swipes."""
    used = {t.node["type"] for t in tiles}
    inset = {"align": "center", "gap": 0} if banded else {"padding": _mm(grid.pad_mm), "gap": _mm(GAP)}
    doc: dict[str, Any] = {
        "lumilang": 1,
        "id": doc_id,
        "classes": {
            **(WHILE_CLASSES if looks_while else CLASSES),
            "title": {"font": "title", "color": "fg"},
            "status": {**HEADER_CLASS["status"], "font": grid.head},
            **(PAGE_DOTS if dotted else {}),
            **(CHART_CLASSES if used.intersection(CHART_COMPONENTS) else {}),
            **(CARD_WEAR[looks_while] if any(str(u).startswith("card_") for u in used) else {}),
        },
        "root": {"type": "col", "width": "fill", "height": "fill"}
        | inset
        | {"style": {"background-color": "bg"}, "children": children},
    }
    own = {k: _stacked(v, grid.column_mm >= FOCUS_W) if grid.focus else v for k, v in COMPONENTS.items() if k in used}
    own = pictured(own, [t.node for t in tiles])
    components = (waited(own) if looks_while else own) | lib[0]
    doc["classes"] |= lib[1]
    if components:
        doc["components"] = components if touch else _still(components)
    if layers := [x for t in tiles for x in t.layers]:
        doc["layers"] = layers
    if swipe:
        doc["on"] = {
            "swipe": swipe
            if isinstance(swipe, dict)
            else {"left": {"emit": "page.next"}, "right": {"emit": "page.prev"}}
        }
    return doc


GROUND = ("background-color", "gradient-to", "gradient-via", "gradient-via-at", "gradient-direction", "gradient-shape")
FRAME = ("border-radius", "border-width", "opacity", "background-opacity", "fill-pattern")
INKS = {"accent": "on-accent", "accent-container": "on-accent-container"}
INKS |= dict.fromkeys(("bg", "surface-1", "surface-2", "surface-3"), "fg")
PICKED = re.compile(r"([=!]= ?)?'([^']*)'")  # a colour an expression picks, or after a compare a word


def _ink(ground: dict[str, Any]) -> str | None:
    """The colour of a text read on every colour of a ground, None where no one colour is."""
    inks = set()
    for value in (ground[k] for k in ("background-color", "gradient-to", "gradient-via") if k in ground):
        for colour in (
            [c for word, c in PICKED.findall(value) if not word] or [""] if "{" in str(value) else [str(value)]
        ):
            if re.fullmatch("#[0-9a-fA-F]{6}", colour):
                r, g, b = ((int(colour[i : i + 2], 16) / 255) ** 2.2 for i in (1, 3, 5))
                inks.add("#000000" if 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.2 else "#ffffff")
            else:
                inks.add(INKS.get(colour))
    return inks.pop() if len(inks) == 1 else None


def _grounded(content: list[dict[str, Any]], lay: Lay) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """A page that is one drawing with a ground of its own: the drawing without it, and the ground for the whole glass,
    which it then reaches to the edge instead of ending in a black frame. The drawing keeps its room. None for a drawing
    whose ground has a shape, and for a page with a header no one colour is read on.  @req HA-270"""
    kids = content[0].get("children") if len(content) == 1 else None
    look = (
        kids[0].get("style") if isinstance(kids, list) and len(kids) == 1 and kids[0].get("height") == "fill" else None
    )
    colour = look.get("background-color") if isinstance(look, dict) else None
    if kids is None or not isinstance(colour, str) or any(f in look for f in FRAME):
        return content, None
    ground = {k: look[k] for k in GROUND if k in look}
    if lay.header != "none" and _ink(ground) is None:
        return content, None
    drawing = {**kids[0], "style": {k: v for k, v in look.items() if k not in GROUND}}
    return [{**content[0], "children": [drawing]}], ground


def _timed(doc: dict[str, Any], lay: Lay) -> dict[str, Any]:
    """A document whose header shows the panel's time: the globals it reads."""
    return {**doc, "globals": dict(CLOCK_GLOBALS)} if lay.header == "status" else doc


def _document(
    doc_id: str,
    title: str | None,
    tiles: list[Tile],
    grid: Grid,
    kind: str,
    pages: int,
    empty: str,
    touch: bool = True,
    page: int | None = None,  # the page this is, when it shows the page dots
    looks_while: bool = False,  # the panel announces `while`: its classes' looks as `while`, not `states`
    lib: tuple[dict[str, Any], dict[str, Any]] = ({}, {}),  # the `ha` components the tiles use, and their classes
    lay: Lay | None = None,
) -> dict[str, Any]:
    """One page as its own document: HA sends the next one to turn the page."""
    lay = lay or Lay()
    content = _content(tiles, grid, kind, empty, lay=lay)
    dotted = page is not None and pages > 1
    # An edge swipe turns the page, a carousel's too: its strip's own drag starts inside the glass, and with no arrows
    # in the header nothing else would.
    swipe = pages > 1 and touch
    if kind == "bedside":
        return _shell(doc_id, content, tiles, grid, touch, False, swipe, looks_while, lib, banded=False)
    ground = None
    if grid.focus and pages == 1:
        content, ground = _grounded(content, lay)
    children = [_head(grid, lay, [title], False), *content, _foot(grid, _dots(pages, page) if dotted else None)]
    doc = _shell(doc_id, children, tiles, grid, touch, dotted, swipe, looks_while, lib)
    if ground:
        doc["root"]["style"] = ground
        if lay.header != "none":
            doc["classes"]["status"]["color"] = _ink(ground)
    return _timed(doc, lay)


def pushed(page: int, before: Any) -> float:
    """HA's push of `page`: page + n/100, n not the fraction `before` (the key as HA last sent it) had."""
    was = round(before % 1 * 100) if isinstance(before, int | float) else 0
    return page + (was % 99 + 1) / 100


def _on_page(k: int) -> dict[str, Any]:
    """`hidden` for a node of page `k`: a hidden node builds nothing, so only the page shown is realised."""
    return calc(f"{SHOWN} != {k}")


def _paged_document(
    doc_id: str,
    pages: list[tuple[str | None, list[Tile], str]],
    grids: dict[str, Grid],  # each page's own (a list page's one column)
    grid: Grid,  # the document's: the glass's, or a focus glass's
    empty: str,
    touch: bool,
    strip: float,
    looks_while: bool,
    lib: tuple[dict[str, Any], dict[str, Any]],
    shared: bool = False,  # the panel keeps the stamp rule (STATE_STAMP_CAP): the page key is declared shared
    lay: Lay | None = None,
) -> dict[str, Any]:
    """Every page in one document, the page shown a local state key: turning one is the panel's own `set`."""
    lay = lay or Lay()
    n = len(pages)
    bare = any(k == "bedside" for *_, k in pages)  # a bedside screen is the glass's alone: no bands
    children: list[dict[str, Any]] = [] if bare else [_head(grid, lay, [t for t, *_ in pages], True)]
    for k, (_, tiles, kind) in enumerate(pages):
        content = _content(tiles, grid if grid.focus else grids[kind], kind, empty, f"grid{k}", lay)
        if grid.focus:  # a tile's own root is not ours to hide
            content = [{"type": "col", "width": _focus_w(grid, lay), "height": "fill", "children": content}]
        children.append({**content[0], "hidden": _on_page(k)})
    dotted = bool(strip) and not bare
    if not bare:
        children.append(_foot(grid, _paged_dots(n) if dotted else None))
    tiles = [t for _, ts, _ in pages for t in ts]
    # An edge swipe sets the page on the panel (display-fleet #1447, swipe_set) and only reports it (page.show from the
    # key), never a step: no round trip. Firmware from before #1447 ignores the `set` and does not turn.
    swipe = touch and {"left": _turn(1, n - 1), "right": _turn(-1, n - 1)}
    doc = _shell(doc_id, children, tiles, grid, touch, dotted, swipe, looks_while, lib, banded=not bare)
    doc = doc if bare else _timed(doc, lay)
    return {**doc, "shared": [PAGE_KEY]} if shared else doc
