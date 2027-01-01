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
    LIBRARY,
    Library,
    LibraryError,
    async_load as async_load_library,
)
from .lumilang import dead_parts
from .outlines import async_outlines
from .own_picture import bindings_of, rewritten
from .tiles import (
    ALIASES,
    BUILDERS,
    CHART_COMPONENTS,
    CHIP_MM,
    COMPONENTS,
    GLYPH_EM,
    KINDS,
    LABEL_PX,
    NAME_EM,
    NAME_TWO_LINES_PX,
    NO_ENTITY,
    ROWS,
    SIZES,
    TEXTS,
    WAIT_KINDS,
    Build,
    Entity,
    Tile,
    default_kind,
    default_size,
    marked,
    on_card,
    wait_keys,
)
from .values import calc, read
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


GAP, ROW_H = 2.0, 12.0
HEADERS = ("status", "title", "none")  # the line over the tiles: the panel's own time, the page's title, or nothing
TILE_PAD = 1.5  # mm: the `tile` class's padding
MAX_DOTS = 8  # past it the dots become "3 / 9"
SIZED_ICONS = frozenset(vector_icons.sized(COMPONENTS))  # the tiles' own symbols drawn at another size than 24 px
MAX_SHEETS = 3  # the layers a panel shows, one of LumiLang's 4 left for an alert
PAGE_VERBS = ("page.next", "page.prev", "page.show")
# The panel firmware's own verbs (restart, Wi-Fi, OTA, navigation): Home Assistant implements none of them, so a
# `sys.` emit is dropped and counted, never fired as an event or run as an action (display-fleet SEC-20).
SYSTEM_PREFIX = "sys."
PAGE_KEY = "page"  # the local state key a document of every page shows its page by
# The page shown: `page` floored. HA's push carries a fraction no earlier push had, so the panel always takes it over a
# local tap's (a server value replaces a local one only when it changed, display-fleet UI-57); taps write whole pages.
SHOWN = f"floor({PAGE_KEY})"
ROTATE_S = 10  # a panel without touch shows each page this long
AREA_THIS = "this"
KEYS = ("light", "toggle", "button")  # alone on a filled page, one key its size whatever theirs  @req HA-46
BEDSIDE = {"tile": "clock", "size": "2x2"}
# What a spec may still say of how its tiles were laid out before every design was one document; `flow` says that it is.
LAYOUTS = ("grid", "scroll", "carousel", "focus", "hero", "list", "split", "sections", "bedside", "flow")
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
        vol.Optional("keys"): bool,  # its 1x1 tiles are keys in a row, as under a bedside page's clock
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
        vol.Required("facts"): vol.Any(None, list),
        vol.Required("mark"): cv.string,
    }
)
SCREEN_SCHEMA = vol.Schema({vol.Optional("title"): cv.string, vol.Optional("fill"): bool, vol.Optional("keys"): bool})


def _one_source(spec: dict[str, Any]) -> dict[str, Any]:
    saved = sum(k in spec for k in documents.OWN)
    if saved not in (0, len(documents.OWN)) or sum(k in spec for k in ("tiles", "pages", "area")) not in (
        {0, 1} if saved else {1}
    ):
        raise vol.Invalid("a spec has one of tiles, pages or area, or a document with its parts, screens and places")
    if saved:
        documents.check(spec)
    return spec


def _one_form(spec: dict[str, Any]) -> dict[str, Any]:
    """A spec from before every screen was one document (HA-311): its tiles and pages stay, a bedside page gets the
    large clock that made it one, a design all in groups keeps their headings, and a grid page its tiles' cells and
    whether it is filled."""
    pages, were = [], spec.get("pages", [spec] if "tiles" in spec else [])
    if were and all((page.get("layout") or spec.get("layout")) == "sections" for page in were):
        spec = {**spec, "grouped": True}
    for page in were:
        kind, tiles = page.get("layout") or spec.get("layout"), page["tiles"]
        if kind != documents.LAYOUT:  # a clock was as large as its words until then
            tiles = [{**t, "size": "2x1"} if t.get("tile") == "clock" and t.get("size") == "2x2" else t for t in tiles]
        if kind == "bedside":
            tiles = [{k: v for k, v in t.items() if k != "size"} for t in tiles if t.get("tile") != "clock"]
            page, tiles = {**page, "keys": True}, [dict(BEDSIDE), *tiles]
            spec = {"header": HEADERS[2], **spec}  # the time is the page's own
        if kind == "focus" and len(tiles) == 1:  # one tile a screen: it fills it
            page, kind = {**page, "fill": True}, "grid"
        gone = {"layout"} if kind in (None, "grid", documents.LAYOUT) else {"layout", "fill", "at"}
        tiles = [{k: v for k, v in t.items() if k not in gone} for t in tiles]
        pages.append({**{k: v for k, v in page.items() if k not in gone}, "tiles": tiles})
    if "pages" in spec or (pages and pages[0].keys() & {"fill", "keys"}):  # only a page holds those
        now = {"pages": [{k: v for k, v in page.items() if k in PAGE_SCHEMA.schema} for page in pages]}
        spec = {k: v for k, v in spec.items() if k != "tiles"}
    else:
        now = {"tiles": pages[0]["tiles"]} if pages else {}
    return {**spec, **now, "layout": documents.LAYOUT}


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
    _one_form,
)


# Libraries designs were saved with, by sha256, once loaded (display-fleet HA-10).
LIBRARIES: HassKey[dict[str, Library]] = HassKey(f"{DOMAIN}_libraries")


class SpecError(ValueError):
    """A spec that cannot be compiled for this panel."""


class PanelTooOld(SpecError):
    """The panel's software cannot draw what this integration makes: what it showed stays until it is updated."""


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


def drawn_cells(node: dict[str, Any], grid: documents.Cell, dpi: int) -> tuple[int, int, bool]:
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


def _tile(
    tile: dict[str, Any],
    tid: str,
    cell: documents.Cell,
    ctx: Context,
    titles: list[str | None],
    dpi: int,
    card: bool = False,  # on a dashboard card (HA-110)
) -> Tile:
    kind = tile.get("tile")
    if kind == "lumilang":
        node = dict(tile["node"])
        if not card:  # taller than the screen it is swiped to; as high as its tile where that is higher
            least = math.ceil(drawn_size(node, dpi)[1])
            node = {"height": "fill", **node, "min-height": least}
            node = {"type": "col", "width": "fill", "gap": 0, "scroll": "y", "children": [node]}
        elif "id" in node:  # its own name stays, inside the tile's
            node = {"type": "col", "width": "fill", "height": "fill", "gap": 0, "children": [node]}
        node["id"] = tid  # the tile the editor selects and moves  @req HA-171
        if tile.get("size", "1x1") != "1x1" or drawn_cells(tile["node"], cell, dpi)[1] > 1:
            node["span"] = 2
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
        make = partial(energy.tile, setup=ctx.energy, dpi=dpi) if kind == "energy" else BUILDERS[kind]  # @req HA-45
    else:
        entity = ctx.entity(tile["entity"])
        kind = kind or default_kind(entity.domain)
        kind = ALIASES.get(kind, kind)
        make = BUILDERS[kind]
    size = tile.get("size") or default_size(kind, entity)
    if cell.whole and kind in KEYS:
        size = "1x1"
    span = min(int(size[0]), cell.columns)
    b = Build(
        tid=tid,
        entity=entity,
        size=size,
        width_mm=cell.width(span),
        name=tile.get("name") or entity.name,
        icon=icons.pick_mdi(tile.get("icon") or entity.icon, entity.domain, entity.device_class, ctx.outlines),
        tap=tile.get("tap", "toggle"),
        labels=ctx.labels,
        temp_unit=ctx.temp_unit,
        texts=ctx.texts,
        opts=tile,
        page=cell.whole,
        script=ctx.scripts.get(entity.entity_id),
        dpi=dpi,
        room_mm=cell.room_mm,
        row_mm=cell.row_mm,
        gap_mm=GAP,
        card=card,
    )
    built = make(b, span)
    if card:
        while built.rows > cell.rows:  # a card lower than its tile: the keys beside the name, a size down, or no keys
            if built.rows == 2 and built.node["type"] in ROWS:
                built.node["type"], built.rows = ROWS[built.node["type"]], 1
            elif b.size == "1x1":
                said = {k: built.node[k] for k in ("id", "name", "icon", "say") if k in built.node}
                built.node, built.rows = {"type": "info", **said}, 1
            else:
                b.size = "2x1" if b.size == "2x2" else "1x1"
                built = make(b, span)
        built = on_card(b, built)
    if span > 1:
        built.node["span"] = span
    takes_lines = "lines" in COMPONENTS.get(built.node.get("type"), {}).get("params", {})
    if takes_lines and _two_lines(2 if cell.whole else built.rows, dpi, b.name, b.width_mm):
        built.node["lines"] = 2
    built.cut = _cut(b.name, _name_lines(built.node), b.width_mm, dpi)
    if kind in WAIT_KINDS and not isinstance(b.tap, list):
        built.state[b.key("busy")] = 0  # the wait for the tap's answer (waits.py); its own tap: none
    built.size = size
    return built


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


def _still(v: Any) -> Any:
    """A tree with nothing to touch: no handlers, no drags, no buttons."""
    if isinstance(v, list):
        return [_still(x) for x in v if not (isinstance(x, dict) and x.get("type") == "button")]
    if isinstance(v, dict):
        return {k: _still(x) for k, x in v.items() if k not in ("on", "drag")}
    return v


def _heading(text: str, columns: int) -> dict[str, Any]:
    """A section's heading: a caption line across the grid, starting the group's lines."""
    node = {"type": "label", "class": "state", "height": _mm(SECTION_H), "text": text}
    return node | ({"span": columns} if columns > 1 else {})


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
) -> dict[str, Any]:
    """A spec as a screen for `display`: its document (document.py), bindings, state, actions, pages, tiles.

    `page` is a page of the screen (what a swipe steps through); `design_page`, when given, a page of the spec, shown
    from its first: the public `page` of the services and of a page tile.

    `tiles` maps each entity tile's instance id to its entity, so an emit `t3.tap` names what was used.
    `rotate` (seconds) is set when a panel without touch should be shown its next page.

    `theme` is the panel's look, used where the spec names none; `colours`, a theme message, goes into
    the document as hex for a panel that cannot take the message (before UI-61). `style` is the panel's look
    (styles.py), used where the spec names none; `mode` the theme's light or dark, else `colours`' (else dark).
    """
    spec = SPEC_SCHEMA(spec)
    drawn = spec.get("look") or style or styles.STANDARD
    worn = "panel" if drawn != styles.STANDARD else spec.get("theme") or theme or looks.DEFAULT_THEME
    screen = documents.show(spec, display, ctx, page, design_page)
    document = _dressed(screen["document"], spec, display, ctx, screen["bindings"], drawn, mode, colours)
    screen["document"] = documents.enlarged(looks.apply(document, worn, colours), screen.pop("large"))
    screen["dead"] = _dead(screen["document"], list(enumerate(screen.pop("nodes"))), screen)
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
) -> dict[str, Any]:
    """`document` in the look `drawn`, its icons as the panel draws them."""
    mode = mode or (colours or {}).get("mode") or "dark"
    soft = styles.SOFT_CAP in display.caps
    document = styles.apply(marked(document, ctx.texts["decimal"]), drawn, mode, True, display.paper, soft)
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


def pushed(page: int, before: Any) -> float:
    """HA's push of `page`: page + n/100, n not the fraction `before` (the key as HA last sent it) had."""
    was = round(before % 1 * 100) if isinstance(before, int | float) else 0
    return page + (was % 99 + 1) / 100


def _on_page(k: int) -> dict[str, Any]:
    """`hidden` for a node of page `k`: a hidden node builds nothing, so only the page shown is realised."""
    return calc(f"{SHOWN} != {k}")
