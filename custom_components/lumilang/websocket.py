"""The Displays editor's API (docs/api.md): designs, boards, compile with layout and findings, panels, try it.

Every command needs an admin, as the editor lives in the admin sidebar. Live entity state is HA's own
`subscribe_entities`. "Try it" is a session, not a panel: HA compiles the design for a board and relays
what a panel would be sent (`dn/` leaves) to the editor's renderer, and runs the actions of the taps it
sends back, for real; nothing is set up and nothing outlives the subscription.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace
import json
import logging
import math
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, TemplateError
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.dispatcher import async_dispatcher_connect, async_dispatcher_send
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.service import async_get_all_descriptions
from homeassistant.helpers.template import Template
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import (
    display as displays,
    document as documents,
    drawn_for,
    kept_screen,
    messages,
    picture_sources,
    stamps,
    styles,
    theme as looks,
)
from .ai import MCP_BOARDS, SETTINGS, _mcp, as_drawn
from .bindings import (
    BindingSet,
    async_forecast_values,
    async_history_values,
    async_source_values,
    async_values,
    parse_bindings,
)
from .calls import script_service, scripts, service_fields
from .const import (
    CONF_DISPLAY,
    CONF_LOGIN,
    CONF_LUMILANG_MCP,
    CONF_TRANSPORT,
    DN_DOC,
    DN_PATCH,
    DN_STATE,
    DN_THEME,
    DOMAIN,
    PATCH_DEBOUNCE,
    TRANSPORT_VIRTUAL,
    TRANSPORT_WS,
    UP_EMIT,
)
from .designs import (
    DESIGNS,
    SPEC_KEYS,
    ControlsAsked,
    DesignConflict,
    DesignError,
    DesignNotFound,
    PicturesAsked,
    board_display,
    board_ref,
    pages_of,
    spec_of,
    view,
)
from .files import FILES
from .frontend import BUNDLES, VIRTUAL_FW, BundleError
from .health import HEALTH
from .icons import mdi_name
from .library import LIBRARY
from .lineage import async_shares
from .lumilang import LumiLangError
from .messages import send_translated
from .outlines import async_outlines
from .panel import ACTIONS_SCHEMA, DATA_DEFAULT_DARK_THEME, DATA_DEFAULT_THEME, DATA_THEMES, action_scripts
from .repairs import PANEL_AWAY
from .samples import SAMPLE, sampled
from .seen import SEEN
from .spec import (
    AREA_THIS,
    FEATURES,
    HOLDS,
    PAGE_KEY,
    PAGE_VERBS,
    ROOM_ORDER,
    SCROLLING,
    SIZED_ICONS,
    SPEC_SCHEMA,
    SYSTEM_PREFIX,
    Grid,
    SpecError,
    area_entities,
    async_context,
    async_texts,
    candidate,
    compile_spec,
    expand,
    pick,
    pushed,
    size_fits,
)
from .themes import THEMES, ThemeError, ThemeInUse, ThemeNotFound, styled as styled_colours
from .tiles import KINDS, NO_ENTITY, SIZES, Entity, states_as_while
from .transport import read_message
from .wiring import (
    TYPES,
    WireError,
    World,
    check,
    dimmable,
    findings,
    inputs_table,
    kind_for,
    offers,
    wire_entity,
    wire_service,
)
from .write_out import WriteOutError, async_write_out

SIGNAL_PANELS = f"{DOMAIN}_panels"
ERR_CONFLICT = "conflict"
ERR_INVALID_DESIGN = "invalid_design"
# What the palette offers: domains a tile can show, in the order a room screen puts them, then more.
PALETTE_DOMAINS = (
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
    "input_boolean",
    "input_number",
    "input_select",
    "select",
    "number",
    "button",
    "input_button",
    "automation",
    "vacuum",
    "timer",
    "alarm_control_panel",
    "weather",
    "person",
    "camera",
    "siren",
)
READ_ONLY = ("sensor", "binary_sensor", "weather", "person", "camera")
# HA's supported_features bits a tile's features stand for, by domain.
FEATURE_BITS: dict[str, dict[str, int]] = {
    "cover": {"position": 4, "tilt": 128},
    "media_player": {"volume": 4, "source": 2048},
    "fan": {"speed": 1},
}
BOARD = vol.Any(str, dict)
EDITED_KEYS = {
    vol.Optional("name"): str,
    vol.Optional("board"): vol.Any(None, str, dict),
    vol.Optional("area_id"): vol.Any(None, str),
    vol.Optional("title"): vol.Any(None, str),
    vol.Optional("theme"): vol.Any(None, str),
    vol.Optional("layout"): vol.Any(None, str),
    vol.Optional("header"): vol.Any(None, str),
    vol.Optional("pages"): list,
    vol.Optional("area"): vol.Any(None, str),
    vol.Optional("empty"): vol.Any(None, str),
    vol.Optional("exposed_to"): vol.Any(None, str),
}
# A design as the editor holds it; the rest of what get returned (id, rev, panels, ...) may ride along.
EDITED = vol.Schema(EDITED_KEYS, extra=vol.ALLOW_EXTRA)

_LOGGER = logging.getLogger(__name__)


@callback
def async_panels_changed(hass: HomeAssistant) -> None:
    """A panel was set up or unloaded, or its design changed: subscribers get the new list."""
    async_dispatcher_send(hass, SIGNAL_PANELS)


def _loaded(hass: HomeAssistant) -> list[Any]:
    """Every panel that is up, including one still finishing its setup (its runtime data is set first)."""
    live = (ConfigEntryState.LOADED, ConfigEntryState.SETUP_IN_PROGRESS)
    entries = hass.config_entries.async_entries(DOMAIN)
    return [p for e in entries if e.state in live and (p := getattr(e, "runtime_data", None)) is not None]


def _view(hass: HomeAssistant, design: dict[str, Any]) -> dict[str, Any]:
    out = view(design, showing(hass, design["id"]))
    health = hass.data.get(HEALTH)
    return out | {"broken": health.count(design["id"])} if health else out  # @req HA-11


def showing(hass: HomeAssistant, design_id: str) -> list[str]:
    """The panels that show a design now."""
    return [p.panel_id for p in _loaded(hass) if p.design == design_id]


def _changes(edited: dict[str, Any], current: dict[str, Any] | None = None) -> dict[str, Any]:
    """The store fields a design as the editor holds it changes; what it leaves out keeps `current`'s value."""
    out = {k: edited[k] for k in ("name", "board", "area_id") if k in edited}
    if any(k in edited for k in ("pages", "area", *SPEC_KEYS)):
        base = view(current, []) if current else None
        if base is not None and "pages" in edited and "area" not in edited:
            base.pop("area", None)  # tiles of its own: no longer a room screen
        out["spec"] = spec_of(edited, base)
    return out


def _wearable(hass: HomeAssistant, changes: dict[str, Any]) -> dict[str, Any]:
    """`changes`, unless they make the design wear a custom theme that does not exist."""
    theme_id = looks.custom_id((changes.get("spec") or {}).get("theme") or "")
    if theme_id is not None and hass.data[THEMES].get(theme_id) is None:
        raise DesignError("no_theme", theme_id=theme_id)
    return changes


def _features(domain: str, attrs: dict[str, Any]) -> list[str]:
    """The features a tile of this entity could show: what the entity supports of FEATURES."""
    if domain == "light":
        modes = set(attrs.get("supported_color_modes") or [])
        out = ["brightness"] if dimmable(attrs) else []
        return out + (["color"] if modes & {"color_temp", "hs", "rgb", "rgbw", "rgbww", "xy"} else [])
    if domain == "climate":
        return ["setpoint", "mode"] if attrs.get("hvac_modes") else ["setpoint"]
    bits = int(attrs.get("supported_features") or 0)
    return [f for f, bit in FEATURE_BITS.get(domain, {}).items() if bits & bit]


def palette(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Everything a design can put on a tile: entities, scripts and scenes, with where they are and what they do."""
    entities, devices = er.async_get(hass), dr.async_get(hass)
    unit = str(hass.config.units.temperature_unit)
    out = []
    for st in hass.states.async_all(PALETTE_DOMAINS):
        reg = entities.async_get(st.entity_id)
        device = devices.async_get(reg.device_id) if reg and reg.device_id else None
        if not candidate(hass, reg, device):
            continue
        attrs = st.attributes
        entity = Entity.of(st)
        out.append(
            {
                "entity_id": st.entity_id,
                "name": attrs.get("friendly_name") or st.entity_id,
                "domain": st.domain,
                "area_id": (reg and reg.area_id) or (device and device.area_id) or None,
                "device_id": reg.device_id if reg else None,
                "icon": attrs.get("icon"),
                "device_class": attrs.get("device_class"),
                "unit": attrs.get("unit_of_measurement"),
                "kind": kind_for(entity),  # the tile it gets, and what it offers for others  @req HA-5
                "offers": offers(entity, unit, script_service(hass, reg)),
                "controllable": st.domain not in READ_ONLY,
                "features": _features(st.domain, dict(attrs)),
                "supported_features": int(attrs.get("supported_features") or 0),
            }
        )
    order = {d: i for i, d in enumerate(PALETTE_DOMAINS)}
    return sorted(out, key=lambda i: (order[i["domain"]], str(i["name"]).casefold()))


def _status(hass: HomeAssistant, panel: Any) -> str:
    """online, offline, unknown (not heard lately, or never), or attention: a repair is open for it."""
    entry_id = panel.config_entry.entry_id
    if panel.data.online is False:
        return "offline"  # a panel that is gone says so first; its repairs still list under it
    issues = ir.async_get(hass).issues
    if any(d == DOMAIN and entry_id in i and not i.startswith(PANEL_AWAY) for d, i in issues):
        return "attention"  # being away is its status, not something else needing attention
    return {True: "online", False: "offline"}.get(panel.data.online, "unknown")


def _attention(hass: HomeAssistant, panel: Any) -> list[dict[str, Any]]:
    """The repairs that make a panel "Needs attention", each by its translation key and placeholders: the page says
    why in the person's language (the issue's own title), not just that something is wrong."""
    entry_id = panel.config_entry.entry_id
    return [
        {"issue_id": i, "key": issue.translation_key, "placeholders": dict(issue.translation_placeholders or {})}
        for (d, i), issue in ir.async_get(hass).issues.items()
        if d == DOMAIN and entry_id in i and not i.startswith(PANEL_AWAY)
    ]


def _panel_info(hass: HomeAssistant, panel: Any) -> dict[str, Any]:
    device = dr.async_get(hass).async_get(panel.device_id) if panel.device_id else None
    announce = panel.data.announce
    return {
        "panel_id": panel.panel_id,
        "device_id": panel.device_id,
        "name": (device and (device.name_by_user or device.name)) or panel.config_entry.title,
        "area_id": device.area_id if device else None,
        "status": _status(hass, panel),
        "attention": _attention(hass, panel),
        "since": since.isoformat() if (since := panel.status_since) else None,
        "last_seen": panel.data.last_seen.isoformat() if panel.data.last_seen else None,
        "design_id": panel.design,
        "screen": panel.current_screen,
        "file": panel.file,
        "connect": _connect_state(panel),
        "unconfirmed": panel.unconfirmed,  # what Keep confirms; None: the screen is the person's (HA-147)
        "board": announce.get("board") or announce.get("model"),
        "fw": announce.get("fw"),
        "virtual": panel.config_entry.data.get(CONF_TRANSPORT) == TRANSPORT_VIRTUAL,
        # Whether the glass is one HA knows (stored or announced), not the fallback: a browser never opened has none.
        "sized": bool(panel.config_entry.options.get(CONF_DISPLAY) or displays.from_dict(announce.get("display"))),
        # Deleting it removes its add-on login, which restarts the Mosquitto add-on (the built-in broker's does not).
        "broker_restart_on_delete": bool(panel.config_entry.data.get(CONF_LOGIN))
        and panel.config_entry.data.get(CONF_TRANSPORT) != TRANSPORT_WS,
        # None while nobody knows the glass: a guess would redraw the design for a panel it was just put on (HA-312).
        "display": panel.display.as_dict()
        if displays.known(announce, panel.config_entry.options.get(CONF_DISPLAY))
        else None,
        "theme_tokens": list(panel.theme_tokens),  # its own contract's colour tokens, else lumilang-theme's
    }


def _connect_state(panel: Any) -> dict[str, Any] | None:
    """Whether Connect can bind what the panel shows to this home's devices (a screen file, or a screen the studio
    sent), and how many buttons the studio proposed that wait for the person's allowance (R77); None otherwise, and for
    a store design, which Connect refuses (its devices are mapped on the store's own sheet)."""
    screen = panel.screen or {}
    if screen.get("file"):
        shown = panel.hass.data[FILES].screens.get(screen["file"])
        if shown is not None and "store" in (shown.sidecar or {}):
            return None
        return {"waiting": 0, **({"idle": len(panel.idle)} if panel.idle else {})}
    studio = screen.get("studio_mapping")
    if isinstance(studio, dict):
        follows = {"follows": True} if screen.get("studio_follow") else {}  # Connect ends that: the sheet says so
        return {"waiting": len(studio.get("controls") or {}), **follows}
    return None


def found(hass: HomeAssistant) -> dict[str, Any]:
    """The panels a broker shows that are not added (seen.py), and since when HA has listened."""
    return {"found": hass.data[SEEN].rows(), "listening_since": hass.data[SEEN].since.isoformat()}


def panels(hass: HomeAssistant) -> list[dict[str, Any]]:
    return sorted((_panel_info(hass, p) for p in _loaded(hass)), key=lambda p: str(p["name"]).casefold())


# --- compile --------------------------------------------------------------------------------


def _board_of(design: dict[str, Any] | None, asked: Any) -> str | dict[str, Any]:
    ref = asked if asked is not None else (design or {}).get("board")
    return board_ref(ref if ref is not None else displays.RECOMMENDED)


CARD_NODES = 400


async def async_compile(
    hass: HomeAssistant,
    spec: dict[str, Any],
    ref: Any,
    page: int = 0,
    area_id: str | None = None,
    design_page: int | None = None,
    colours: dict[str, Any] | None = None,
    caps: frozenset[str] = frozenset(),
    card: str = "",
    named: bool = False,
) -> dict[str, Any]:
    """One page of a spec compiled for a board with no panel involved; `area_id` stands in for `area: this`.
    `caps` are what the reader of the document announces on top of the board's own (a catalogue board announces none).

    The screen as compile_spec makes it, plus `full` (the spec with a room's tiles filled in) and `grid`.
    `colours` (a theme message) goes into the document, as for a panel that takes no `dn/lumilang/theme`.
    `named`: for a reader that is no glass (an assistant), so every icon stays a name and none is an outline.
    """
    display = board_display(board_ref(ref))
    if caps:
        display = replace(display, caps=display.caps | caps)
    if card:  # a dashboard card's glass, which a browser draws: no board's widget budget holds it  @req HA-110
        display = replace(display, card=card, nodes=CARD_NODES)
    spec = SPEC_SCHEMA(spec)
    if spec.get("area") == AREA_THIS and area_id:
        spec = {**spec, "area": area_id}
    texts = await async_texts(hass)
    full = expand(hass, spec, None, texts)
    ctx = await async_context(hass, full, texts)
    if named:
        ctx = replace(ctx, outlines={})
    screen = compile_spec(full, display, ctx, None, page, colours, design_page)
    screen = await picture_sources.async_held_screen(hass, spec, screen)
    return {
        **screen,
        "full": full,
        "grid": Grid.for_display(display, full.get("header")),
        "ctx": ctx,
        "display": display,
    }


def _placed(
    page: list[dict[str, Any]], grid: Grid, where: list[tuple[int, int]], kind: str = "grid"
) -> list[dict[str, Any]]:
    """A compiled page's tiles on the grid, as the panel lays them: rows fill left to right, a line as tall
    as its tallest tile; a carousel is one line, without end; a list one column. A split page's first tile (`lead`)
    holds the left of every row, the rest fill the columns beside it; a sections page's group (`section`) starts a
    line, under its heading. A grid page's tiles are in the cells the compile gave them (`col`, `row`)."""
    tiles, col, row, line, left = [], 0, 0, 0, 0
    columns = {"carousel": math.inf, "bedside": math.inf, "focus": 1, "list": 1}.get(kind, grid.columns)
    for placed in page:
        span = min(placed["span"], grid.columns)
        if col + span > columns or (placed.get("section") and col > left):
            col, row, line = left, row + line, 0
        if "col" in placed:
            col, row = placed["col"], placed["row"]
        idx = placed["index"]
        tiles.append(
            {
                "index": idx,
                "page": where[idx][0],
                "page_index": where[idx][1],
                "col": col,
                "row": row,
                "span": span,
                "rows": placed["rows"],
                "size": placed["size"] or "1x1",
                "shown_size": f"{span}x{placed['rows']}",
            }
            | ({"short": True, "fitted": placed["fitted"]} if placed.get("short") else {})
            | ({"lead": True} if placed.get("lead") else {})
            | ({"seat": placed["seat"]} if "seat" in placed else {})
        )
        if placed.get("lead"):  # beside it from here on: its rows are the page's, not a line's
            col = left = span
            continue
        col, line = col + span, max(line, placed["rows"])
        if col >= columns:
            col, row, line = left, row + line, 0
    return tiles


async def async_layout(
    hass: HomeAssistant,
    spec: dict[str, Any],
    ref: Any,
    page: int,
    area_id: str | None,
    colours: dict[str, Any] | None = None,
    caps: frozenset[str] = frozenset(),
    saved: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Every compiled page's tiles placed on the board's grid, the screen of `page`, the verdict and findings, and
    each binding's type check (`wiring`). `saved`: the spec this one is an edit of."""
    screen = await async_compile(hass, spec, ref, page, area_id, colours=colours, caps=caps)
    out = layout(screen, lambda entity: hass.states.get(entity) is not None)
    # every binding type-checked; what isn't ok is a warning, never a refusal (HA-13).  @req HA-5
    pages = pages_of(screen["full"])
    out["wiring"] = check(pages, await async_world(hass, len(pages)))
    out["findings"] += findings(out["wiring"]) + _dead(screen.get("dead") or [])
    if saved and saved.get("layout") != documents.LAYOUT and "ids" in screen:  # about to become one document
        out["findings"] += documents.gained(await async_compile(hass, saved, ref, 0, area_id, caps=caps), screen)
    return out


def _dead(dead: list[dict[str, str]]) -> list[dict[str, Any]]:
    """A control nothing answers or a display nothing feeds, on the tile whose part it is (`t<index>.`)."""
    # @req HA-12
    out = []
    for d in dead:
        at = {"index": d["index"]} if "index" in d else {}
        why = "nothing answers its verb" if d["part"] == "control" else "nothing sends its value"
        out.append({"severity": "warning", "code": f"dead_{d['part']}", "message": f"{d['name']}: {why}", **at})
    return out


def layout(screen: dict[str, Any], exists: Callable[[str], bool]) -> dict[str, Any]:
    """async_layout's answer from a compiled screen (async_compile's); `exists` says whether HA has an entity.

    Pure, so the editor's own compiler (frontend/src/compile) is checked against it: scripts/browser_compiler.py."""
    full, grid = screen["full"], screen["grid"]
    tiles = [
        (p, i, t if isinstance(t, dict) else {"entity": t})  # a room screen's tiles are entity ids
        for p, spec_page in enumerate(pages_of(full))
        for i, t in enumerate(spec_page["tiles"])
    ]
    where = [(p, i) for p, i, _ in tiles]
    layout = []
    kinds = screen.get("layouts") or ["focus" if grid.focus else "grid"] * len(screen["placed"])
    for n, page_placed in enumerate(screen["placed"]):
        own = replace(grid, columns=screen["columns"][n]) if "columns" in screen else grid
        placed = _placed(page_placed, own, where, kinds[n])
        for t in placed:
            t["entity"] = tiles[t["index"]][2].get("entity")
        layout.append({"page": n, "title": screen["titles"][n], "tiles": placed})
        if "layouts" in screen:
            layout[-1]["layout"] = kinds[n]
        if "columns" in screen:
            layout[-1]["columns"] = own.columns
        if n in screen.get("filled", {}):
            layout[-1]["rows"] = screen["filled"][n]
    findings = _hints(exists, [t for *_, t in tiles], where) + _layouts(screen)
    for t in (t for p in layout for t in p["tiles"]):
        if t.get("short"):  # as asked it's taller than the glass shows at once
            asked, fitted = t["size"], t["fitted"]
            message = (
                f"shown {fitted} with its feature beside its name on this board"
                if asked == fitted
                else f"shown {fitted} on this board: {asked} is taller than the screen"
            )
            findings.append(
                {"severity": "warning", "code": "shortened", "index": t["index"], "page": t["page"]}
                | {"size": asked, "fitted": fitted, "message": message}
            )
        spec_page = pages_of(full)[where[t["index"]][0]]
        if (
            int(t["size"][0]) > grid.columns
            and "columns" not in screen
            and (spec_page.get("layout") or full.get("layout")) != "focus"
        ):
            n = grid.columns  # a page the design itself gives one tile at a time (a start design's) narrows nothing
            message = f"shown {n} column{'s' if n > 1 else ''} wide on this board"
            findings.append(
                {"severity": "warning", "code": "narrowed", "index": t["index"], "page": t["page"], "columns": n}
                | {"message": message}
            )
    drawn = {}  # for the drawing's size picker: the least rows and columns it is drawn whole in  @req HA-171
    for p, page_placed in enumerate(screen["placed"]):
        for t in page_placed:
            if least := t.get("drawn"):
                drawn[t["index"]] = least
            if how := t.get("too_big"):
                message = (
                    "this drawing is taller than the screen: swipe it to see the rest"
                    if how == "scroll"
                    else "this drawing is bigger than the screen: part of it is cut off"
                )
                findings.append(
                    {"severity": "warning", "code": f"drawing_{how}", "index": t["index"], "page": p}
                    | {"message": message}
                )
    verdict = "focus" if grid.focus else "split" if screen["pages"] > max(1, len(pages_of(full))) else "fits"
    if verdict == "fits" and any(k in SCROLLING for k in kinds):
        verdict = "scrolls"
    # For the size picker: the sizes of each tile taller than the board shows, and the rows each needs.
    tall = {
        i: t
        for i, (*_, tile) in enumerate(tiles)
        if documents.LAYOUT not in kinds
        and (t := size_fits(tile, screen["display"], screen["ctx"], full.get("header")))
    }
    return {
        "verdict": verdict,
        "columns": grid.columns,
        "pages": screen["pages"],
        "dotted": screen["dots"] is not None,
        "titled": screen["titled"],
        "rows_fit": grid.rows,
        "tall": tall,
        "drawn": drawn,
        "layout": layout,
        "findings": findings,
        "screen": {k: screen[k] for k in ("document", "state", "bindings", "actions", "page", "tiles")},
    }


def _layouts(screen: dict[str, Any]) -> list[dict[str, Any]]:
    """What the editor should say of a page's layout here: one this board can't have, one the node budget cut."""
    full, grid, display = screen["full"], screen["grid"], screen["display"]
    starts = [*screen["starts"], screen["pages"]]
    out: list[dict[str, Any]] = []
    for p, spec_page in enumerate(pages_of(full)):
        asked = spec_page.get("layout") or full.get("layout")
        kind, why = pick(asked, grid, display)
        at = {"page": p, "layout": asked}
        if why:
            message = {
                "touch": f"{asked} needs touch, which this board has none of: the page shows one screen at a time",
                "round": f"{asked} needs a rectangular glass: a round one shows one tile at a time",
                "narrow": f"{asked} needs a wider glass: this one shows "
                + ("one tile at a time" if kind == "focus" else "one column"),
            }[why]
            out.append(
                {"severity": "warning", "code": "layout_fallback", "to": kind, "why": why, "message": message} | at
            )
        elif kind in SCROLLING and (cut := starts[p + 1] - starts[p]) > 1:
            shown = len(screen["placed"][starts[p]])
            cause = "the panel's widget budget, or its 16 grid rows"
            message = f"{kind} holds about {shown} tiles here ({cause}): the page is cut into {cut}"
            out.append(
                {"severity": "warning", "code": "layout_budget", "pages": cut, "tiles": shown, "message": message} | at
            )
    return out


CAMERA_SLOTS = 4  # the pictures a panel loads at a time (lumilang_remote.c's fetch slots)


def _hints(
    exists: Callable[[str], bool], tiles: list[dict[str, Any]], where: list[tuple[int, int]]
) -> list[dict[str, Any]]:
    """What the editor should say about each tile beyond whether it compiles, by the tile's flat index."""
    out: list[dict[str, Any]] = []
    cameras: dict[int, int] = {}  # a page's camera tiles so far  @req HA-170
    for index, tile in enumerate(tiles):
        at = {"index": index, "page": where[index][0]}
        entity = tile.get("entity")
        if entity and not exists(entity):
            out.append({"severity": "warning", "code": "missing_entity", "message": f"{entity} does not exist", **at})
        if entity and entity.startswith("camera.") and tile.get("tile") in (None, "camera"):
            cameras[at["page"]] = cameras.get(at["page"], 0) + 1
            if cameras[at["page"]] > CAMERA_SLOTS:
                msg = f"a panel loads {CAMERA_SLOTS} pictures at a time: {entity} may show none"
                out.append({"severity": "warning", "code": "camera_limit", "message": msg, **at})
        if tile.get("hold"):
            msg = "a hold runs once the tile library (FMT-5) is in; taps work now"
            out.append({"severity": "info", "code": "hold_pending", "message": msg, **at})
        if tile.get("while"):
            msg = "looks show once panels run UI-66's `while`"
            out.append({"severity": "info", "code": "while_pending", "message": msg, **at})
        features = tile.get("features")
        if features and "color" in features and "brightness" not in features:
            msg = "colour is shown with brightness on a light: without it the tile is a plain toggle"
            out.append({"severity": "warning", "code": "features_unmet", "message": msg, **at})
        if tile.get("features") is not None and str(entity or "").split(".")[0] != "light":
            msg = "shown features apply to lights for now; other tiles show all they have"
            out.append({"severity": "info", "code": "features_pending", "message": msg, **at})
    return out


# --- designs --------------------------------------------------------------------------------


def _design_error(connection: websocket_api.ActiveConnection, msg_id: int, err: Exception) -> None:
    if isinstance(err, DesignConflict):
        code = ERR_CONFLICT
    elif isinstance(err, DesignNotFound):
        code = websocket_api.ERR_NOT_FOUND
    else:
        code = ERR_INVALID_DESIGN
    send_translated(connection, msg_id, code, err)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/designs/list"})
@websocket_api.require_admin
@callback
def ws_list(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], {"designs": [_view(hass, d) for d in hass.data[DESIGNS].list()]})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/designs/seed", vol.Optional("theme"): vol.In(("ha", "ha_light", "ha_dark"))}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_seed(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The Displays page opened: the first display, made once (HA-55), in HA's look in the page's mode (`theme`);
    null when there was one before."""
    design = await hass.data[DESIGNS].async_seed(msg.get("theme"))
    connection.send_result(msg["id"], _view(hass, design) if design else None)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/designs/get", vol.Required("design_id"): str})
@websocket_api.require_admin
@callback
def ws_get(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    design = hass.data[DESIGNS].get(msg["design_id"])
    if design is None:
        messages.send_error(connection, msg["id"], websocket_api.ERR_NOT_FOUND, "no_design", design_id=msg["design_id"])
        return
    connection.send_result(msg["id"], _view(hass, design))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/designs/create", **EDITED_KEYS})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_create(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    edited = {k: v for k, v in msg.items() if k not in ("id", "type")}
    try:
        design = await hass.data[DESIGNS].async_create(_wearable(hass, _changes(edited)))
    except (DesignError, vol.Invalid) as err:
        _design_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], _view(hass, design))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/update",
        vol.Required("design_id"): str,
        vol.Optional("base_rev"): int,
        vol.Required("design"): EDITED,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_update(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Save; `updates` says what the save does to each panel showing the design."""
    store = hass.data[DESIGNS]
    try:
        changes = _wearable(hass, _changes(msg["design"], store.get(msg["design_id"])))
        design = await store.async_update(msg["design_id"], changes, msg.get("base_rev"))
    except (DesignError, vol.Invalid) as err:
        _design_error(connection, msg["id"], err)
        return
    # A taken name is saved numbered (HA-56): the editor says so.
    renamed = {"renamed": True} if (asked := msg["design"].get("name")) and asked.strip() != design["name"] else {}
    connection.send_result(msg["id"], {**_view(hass, design), "updates": await _updates(hass, design), **renamed})


async def _updates(hass: HomeAssistant, design: dict[str, Any]) -> list[dict[str, Any]]:
    """Each panel showing the design: its push of this save went out, or it kept its last screen (and why)."""
    showing = [p for p in _loaded(hass) if p.design == design["id"]]
    out = []
    for panel in showing:
        why = await panel.design_push if panel.design_push else None
        out.append({"panel_id": panel.panel_id, "updated": why is None} | ({"why": why} if why else {}))
    return out


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/designs/delete", vol.Required("design_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_delete(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        await hass.data[DESIGNS].async_delete(msg["design_id"])
    except DesignError as err:
        _design_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/designs/duplicate", vol.Required("design_id"): str, vol.Optional("name"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_duplicate(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        design = await hass.data[DESIGNS].async_duplicate(msg["design_id"], msg.get("name"))
    except (DesignError, vol.Invalid) as err:
        _design_error(connection, msg["id"], err)
        return
    await (await async_shares(hass)).async_copied(f"design:{msg['design_id']}", f"design:{design['id']}")
    connection.send_result(msg["id"], _view(hass, design))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/import",
        vol.Required("name"): str,
        vol.Required("yaml"): str,
        vol.Optional("board"): BOARD,
        vol.Optional("pictures"): bool,
        vol.Optional("controls"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_import(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        design = await hass.data[DESIGNS].async_import_yaml(
            msg["name"], msg["yaml"], msg.get("board"), msg.get("pictures"), msg.get("controls", False)
        )
    except ControlsAsked as err:
        connection.send_error(msg["id"], "controls", str(err))
        return
    except PicturesAsked as err:
        connection.send_error(msg["id"], picture_sources.ASK, str(err))
        return
    except (DesignError, vol.Invalid) as err:
        _design_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], _view(hass, design))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/designs/export", vol.Required("design_id"): str})
@websocket_api.require_admin
@callback
def ws_export(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        text = hass.data[DESIGNS].export_yaml(msg["design_id"])
    except DesignError as err:
        _design_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {"yaml": text})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/designs/history", vol.Required("design_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_history(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The design's saved versions, newest first (display-fleet-ha #247)."""
    try:
        result = await hass.data[DESIGNS].async_history(msg["design_id"])
    except DesignError as err:
        _design_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/restore",
        vol.Required("design_id"): str,
        vol.Required("rev"): int,
        vol.Optional("base_rev"): int,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_restore(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A saved version back, as a new save; answers as designs/update does."""
    await _saved(hass, connection, msg, lambda s: s.async_restore(msg["design_id"], msg["rev"], msg.get("base_rev")))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/copy_layout",
        vol.Required("design_id"): str,
        vol.Required("from_id"): str,
        vol.Optional("base_rev"): int,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_copy_layout(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Another design's tiles and arrangement, saved over this one's; answers as designs/update does."""
    if msg["from_id"] == msg["design_id"]:
        messages.send_error(connection, msg["id"], ERR_INVALID_DESIGN, "copy_layout_self")
        return
    await _saved(
        hass, connection, msg, lambda s: s.async_copy_layout(msg["design_id"], msg["from_id"], msg.get("base_rev"))
    )


async def _saved(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    save: Callable[[Any], Awaitable[dict[str, Any]]],
) -> None:
    try:
        design = await save(hass.data[DESIGNS])
    except (DesignError, vol.Invalid) as err:
        _design_error(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {**_view(hass, design), "updates": await _updates(hass, design)})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/designs/subscribe"})
@websocket_api.require_admin
@callback
def ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Events `{designs}`: the list at once, then again after every save or delete."""

    @callback
    def send(_ids: set[str] | None = None) -> None:
        designs = [_view(hass, d) for d in hass.data[DESIGNS].list()]
        connection.send_message(websocket_api.event_message(msg["id"], {"designs": designs}))

    unsubs = [hass.data[DESIGNS].async_listen(send), hass.data[HEALTH].async_listen(send)]
    connection.subscriptions[msg["id"]] = lambda: [u() for u in unsubs]
    connection.send_result(msg["id"])
    send()


# --- custom themes -------------------------------------------------------------------------


THEME_KEYS = {vol.Optional("name"): str, vol.Optional("variants"): dict, vol.Optional("pin"): str}
ERR_IN_USE = "in_use"
ERR_INVALID_THEME = "invalid_theme"


async def _theme_call(
    connection: websocket_api.ActiveConnection, msg_id: int, call: Callable[[], Awaitable[Any]]
) -> None:
    """Answer with what `call` returns, or the theme error it raised."""
    try:
        result = await call()
    except (ThemeError, vol.Invalid) as err:
        code = {ThemeNotFound: websocket_api.ERR_NOT_FOUND, ThemeInUse: ERR_IN_USE}.get(type(err), ERR_INVALID_THEME)
        send_translated(connection, msg_id, code, err)
        return
    connection.send_result(msg_id, result)


def _theme_fields(msg: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in msg.items() if k not in ("id", "type", "theme_id")}


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/themes/list"})
@websocket_api.require_admin
@callback
def ws_themes_list(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], {"themes": hass.data[THEMES].list()})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/themes/subscribe"})
@websocket_api.require_admin
@callback
def ws_themes_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Events `{themes}`: the list at once, then again after every save or delete."""

    @callback
    def send(_ids: set[str] | None = None) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {"themes": hass.data[THEMES].list()}))

    connection.subscriptions[msg["id"]] = hass.data[THEMES].async_listen(send)
    connection.send_result(msg["id"])
    send()


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/themes/create",
        vol.Required("name"): str,
        vol.Required("variants"): dict,
        vol.Required("pin"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_themes_create(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """A new theme; each variant's message and shown colours are the editor's lumilang-theme, checked here."""
    await _theme_call(connection, msg["id"], lambda: hass.data[THEMES].async_create(_theme_fields(msg)))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/themes/update",
        vol.Required("theme_id"): str,
        **THEME_KEYS,
        vol.Optional("rederived", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_themes_update(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Save changes (`rederived`: derived again for a new lumilang-theme); panels wearing it are sent it."""
    await _theme_call(
        connection,
        msg["id"],
        lambda: hass.data[THEMES].async_update(msg["theme_id"], _theme_fields(msg), msg["rederived"]),
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/themes/derive",
        vol.Required("theme_id"): str,
        vol.Required("key"): str,
        vol.Required("pin"): str,
        vol.Required("variants"): dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_themes_derive(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """A YAML theme as the editor derived it: each variant's `{message, shown}`; panels wearing it are sent it."""
    store = hass.data[THEMES]
    await _theme_call(
        connection, msg["id"], lambda: store.async_derive(msg["theme_id"], msg["key"], msg["pin"], msg["variants"])
    )


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/themes/styled_wanted"})
@websocket_api.require_admin
@callback
def ws_themes_styled_wanted(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The looks' colours a panel or the editor asked for that none has derived (styles.styled_key's)."""
    connection.send_result(msg["id"], {"keys": sorted(hass.data[THEMES].wanted)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/themes/styled",
        vol.Required("key"): str,
        vol.Required("pin"): str,
        vol.Required("message"): dict,
        vol.Required("shown"): dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_themes_styled(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """A look's colours as the editor derived them (styles.py): kept, and sent to the panels wearing that look."""
    store = hass.data[THEMES]
    await _theme_call(
        connection, msg["id"], lambda: store.async_set_styled(msg["key"], msg["pin"], msg["message"], msg["shown"])
    )


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/themes/duplicate", vol.Required("theme_id"): str, vol.Optional("name"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_themes_duplicate(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    await _theme_call(
        connection, msg["id"], lambda: hass.data[THEMES].async_duplicate(msg["theme_id"], msg.get("name"))
    )


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/themes/delete", vol.Required("theme_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_themes_delete(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Refused (`in_use`, naming them) while designs wear it."""
    await _theme_call(connection, msg["id"], lambda: hass.data[THEMES].async_delete(msg["theme_id"]))


def _spec_from(hass: HomeAssistant, msg: dict[str, Any]) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """The design a command names (`design_id`) or carries (`design`, as the editor holds it), and its spec."""
    if "design_id" in msg:
        design = hass.data[DESIGNS].get(msg["design_id"])
        if design is None:
            raise DesignError("no_design", design_id=msg["design_id"])
        return design, design["spec"]
    edited = msg.get("design") or {}
    saved = hass.data[DESIGNS].get(edited.get("id") or "")
    return edited, documents.beside(spec_of(edited), saved and saved["spec"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/compile",
        vol.Exclusive("design_id", "what"): str,
        vol.Exclusive("design", "what"): EDITED,
        vol.Optional("board"): BOARD,
        vol.Optional("page", default=0): vol.All(int, vol.Range(min=0)),
        vol.Optional("area_id"): str,
        vol.Optional("verify", default=False): bool,
        vol.Optional("preview", default=False): bool,
        vol.Optional("glass"): vol.In(("light", "dark")),
        vol.Optional("caps", default=list): [str],  # a panel's announced features, as it compiles for that panel
        vol.Optional("sample"): SAMPLE,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_compile(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The authoritative layout of a design on a board: pages, where each tile lands, findings, a page's screen."""
    hass = sampled(hass, msg.get("sample"))
    try:
        design, spec = _spec_from(hass, msg)
        ref = _board_of(design, msg.get("board"))
    except (DesignError, vol.Invalid) as err:
        _design_error(connection, msg["id"], err)
        return
    area_id = msg.get("area_id") or (design or {}).get("area_id")
    try:
        # For the editor's renderer, which takes no dn/lumilang/theme: the look's colours in the document (an e-paper
        # board's has none: its renderer themes it, as on glass), and the bindings as they are now.
        theme = _theme(hass, spec, msg.get("glass")) if msg["preview"] and not board_display(ref).paper else None
        saved = hass.data[DESIGNS].get((design or {}).get("id") or "")
        caps = frozenset(msg["caps"])
        result = await async_layout(hass, spec, ref, msg["page"], area_id, theme, caps, saved and saved["spec"])
        if msg["preview"]:
            screen = result["screen"]
            bound = parse_bindings(hass, screen["bindings"])
            screen["values"] = (
                async_values(hass, bound)
                | await async_forecast_values(hass, bound)
                | await async_history_values(hass, bound)
                | await async_source_values(hass, bound)
            )
            screen["theme"] = theme
            # The renderer reads no `scale`, `ticks` or `needle`, nor a library part: a panel gets the document written
            # out, so the editor's picture of the glass does too (a gauge drawn with its scale).  @req HA-185
            if result["layout"][0].get("layout") == documents.LAYOUT:
                screen["document"] = documents.resolved(screen["document"], board_display(ref))
            screen["document"] = await async_write_out(hass, screen["document"])
    except (SpecError, LumiLangError, vol.Invalid, WriteOutError) as err:
        finding = {"severity": "error", "code": "compile", "message": str(err)}
        result = {"verdict": None, "columns": None, "pages": 0, "layout": [], "findings": [finding], "screen": None}
        connection.send_result(msg["id"], {"ok": False, "checked_by": DOMAIN, "board": ref, **result})
        return
    checked_by = DOMAIN
    if msg["verify"] and (url := hass.data[SETTINGS].data.get(CONF_LUMILANG_MCP)):
        display = board_display(ref)
        document = result["screen"]["document"]
        arguments: dict[str, Any] = {
            "document": states_as_while(document),
            "state": as_drawn(document, result["screen"]["state"]),
        }
        if (size := f"{display.w}x{display.h}") in MCP_BOARDS:
            arguments["board"] = size
        try:
            verified = (await _mcp(hass, url, "verify", arguments))["structuredContent"]
        except HomeAssistantError as err:
            result["findings"].append({"severity": "info", "code": "verify_unavailable", "message": str(err)})
        else:
            result["findings"] += [
                {**d, "code": d.get("code", "lumilangcheck"), "severity": d.get("severity", "warning")}
                for d in verified.get("diagnostics", [])
            ]
            checked_by = "lumilang-mcp"
    ok = not any(f["severity"] == "error" for f in result["findings"])
    connection.send_result(msg["id"], {"ok": ok, "checked_by": checked_by, "board": ref, **result})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/pictures",
        vol.Exclusive("design_id", "what"): str,
        vol.Exclusive("design", "what"): EDITED,
        vol.Optional("board"): BOARD,
        vol.Optional("page", default=0): vol.All(int, vol.Range(min=0)),
        vol.Optional("area_id"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_pictures(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Events `{values}`: the links of the camera pictures a page of the design draws, now and at each rotation, for
    the editor's canvas, which draws a document and its values and holds no link of its own (HA-170); and `{reasons}`:
    per key, why the camera gives no picture, null once it does. They end with the subscription; only the admin who
    asked has them."""
    try:
        design, spec = _spec_from(hass, msg)
        ref = _board_of(design, msg.get("board"))
    except (DesignError, vol.Invalid) as err:
        _design_error(connection, msg["id"], err)
        return
    try:
        screen = await async_compile(hass, spec, ref, msg["page"], msg.get("area_id") or (design or {}).get("area_id"))
    except (SpecError, LumiLangError, vol.Invalid) as err:
        send_translated(connection, msg["id"], ERR_INVALID_DESIGN, err)
        return
    cameras = {k: b for k, b in screen["bindings"].items() if isinstance(b, dict) and "camera" in b}
    display = board_display(board_ref(ref))

    @callback
    def send(values: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {"values": values}))

    @callback
    def why(key: str, reason: str | None) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {"values": {}, "reasons": {key: reason}}))

    size = (display.w, display.h)
    bindings = BindingSet(hass, parse_bindings(hass, cameras), send, size, why, screen["document"])
    connection.subscriptions[msg["id"]] = bindings.async_stop
    connection.send_result(msg["id"])
    if cameras:
        send(bindings.async_start())


# --- wiring ---------------------------------------------------------------------------------


async def async_service_fields(hass: HomeAssistant, service: str) -> dict[str, Any] | None:
    return service_fields(hass, await async_get_all_descriptions(hass), service)


async def async_world(hass: HomeAssistant, pages: int) -> World:
    """What the type checker reads from HA now (wiring.World)."""  # @req HA-5
    descriptions = await async_get_all_descriptions(hass)
    reg = er.async_get(hass)

    def entity(entity_id: str) -> Entity | None:
        st = hass.states.get(entity_id)
        return Entity.of(st) if st else None

    return World(
        entity,
        lambda service: service_fields(hass, descriptions, service),
        lambda entity_id: script_service(hass, reg.async_get(entity_id)),
        pages,
    )


def _device_entities(hass: HomeAssistant, device_id: str) -> list[str]:
    """A device's entities a tile can show: by ROOM_ORDER, then the rest; only `candidate`s."""
    found = []
    device = dr.async_get(hass).async_get(device_id)
    for e in er.async_entries_for_device(er.async_get(hass), device_id):
        if not candidate(hass, e, device):
            continue
        found.append((ROOM_ORDER.index(e.domain) if e.domain in ROOM_ORDER else len(ROOM_ORDER), e.entity_id))
    return [entity_id for _, entity_id in sorted(found)]


async def async_wire(hass: HomeAssistant, pick: dict[str, Any]) -> list[dict[str, Any]]:
    """What the person picked as tiles, each wired (wiring.wire_entity); raises WireError."""  # @req HA-5
    unit = str(hass.config.units.temperature_unit)
    reg = er.async_get(hass)

    def entity(entity_id: str) -> Entity:
        if (st := hass.states.get(entity_id)) is None:
            raise WireError(f"no entity {entity_id}")
        return Entity.of(st)

    if "service" in pick:
        target = entity(pick["entity_id"]) if "entity_id" in pick else None
        fields = await async_service_fields(hass, pick["service"])
        return [wire_service(pick["service"], target, pick.get("data") or {}, fields)]
    if "entity_id" in pick:
        ids = [pick["entity_id"]]
    elif "device_id" in pick:
        if dr.async_get(hass).async_get(pick["device_id"]) is None:
            raise WireError(f"no device {pick['device_id']}")
        ids = _device_entities(hass, pick["device_id"])
    else:
        if ar.async_get(hass).async_get_area(pick["area_id"]) is None:
            raise WireError(f"no area {pick['area_id']}")
        ids = area_entities(hass, pick["area_id"])
    # A device's or room's entity without a state yet is left out; one picked by name is an error.
    shown = [e for e in ids if e == pick.get("entity_id") or hass.states.get(e)]
    return [wire_entity(entity(e), unit, script_service(hass, reg.async_get(e))) for e in shown]


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/wire",
        vol.Optional("entity_id"): str,
        vol.Optional("device_id"): str,
        vol.Optional("area_id"): str,
        vol.Optional("service"): str,
        vol.Optional("data"): dict,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_wire(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What the person picked (an entity, script or scene, a device, an area, or a service), as tiles to add, each
    with its kind, size and every part wired to what fills it."""  # @req HA-5
    where = [k for k in ("entity_id", "device_id", "area_id") if k in msg]
    if not (where in ([], ["entity_id"]) if "service" in msg else len(where) == 1):
        why = "pick one: entity_id, device_id, area_id, or a service (with the entity_id it acts on)"
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, why)
        return
    try:
        tiles = await async_wire(hass, msg)
    except WireError as err:
        send_translated(connection, msg["id"], websocket_api.ERR_NOT_FOUND, err)
        return
    connection.send_result(msg["id"], {"tiles": tiles})


# --- boards and palette ---------------------------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/boards/list"})
@websocket_api.require_admin
@callback
def ws_boards(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(
        msg["id"],
        {
            "boards": displays.catalogue(),
            "kinds": [k for k in KINDS if k not in NO_ENTITY] + list(NO_ENTITY),
            "sizes": list(SIZES),
            "features": list(FEATURES),
            "holds": list(HOLDS),
            # the input types, and each kind's inputs (palette items carry what they offer)  @req HA-5
            "types": list(TYPES),
            "inputs": inputs_table(),
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/palette",
        vol.Optional("area_id"): str,
        vol.Optional("domain"): str,
        vol.Optional("search"): str,
        vol.Optional("controllable"): bool,
    }
)
@websocket_api.require_admin
@callback
def ws_palette(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    items = palette(hass)
    if "area_id" in msg:
        items = [i for i in items if i["area_id"] == msg["area_id"]]
    if "domain" in msg:
        items = [i for i in items if i["domain"] == msg["domain"]]
    if "controllable" in msg:
        items = [i for i in items if i["controllable"] is msg["controllable"]]
    if needle := msg.get("search", "").casefold().strip():
        items = [i for i in items if needle in str(i["name"]).casefold() or needle in i["entity_id"]]
    areas = [{"area_id": a.id, "name": a.name, "icon": a.icon} for a in ar.async_get(hass).async_list_areas()]
    connection.send_result(msg["id"], {"items": items, "areas": sorted(areas, key=lambda a: a["name"].casefold())})


# --- panels ---------------------------------------------------------------------------------


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/panels/list"})
@websocket_api.require_admin
@callback
def ws_panels(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], {"panels": panels(hass), **found(hass)})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/panels/subscribe"})
@websocket_api.require_admin
@callback
def ws_panels_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Events `{panels, found, listening_since}`: at once, then on every change of a panel, its screen, the set,
    or a panel the broker shows that is not added."""
    listeners: list[Callable[[], None]] = []
    last: list[Any] = [None]

    @callback
    def send() -> None:
        now = {"panels": panels(hass), **found(hass)}
        if now != last[0]:
            last[0] = now
            connection.send_message(websocket_api.event_message(msg["id"], now))

    @callback
    def rewire() -> None:
        while listeners:
            listeners.pop()()
        listeners.extend(p.async_add_listener(send) for p in _loaded(hass))
        send()

    unsub_signal = async_dispatcher_connect(hass, SIGNAL_PANELS, rewire)
    unsub_designs = hass.data[DESIGNS].async_listen(lambda _ids: send())
    unsub_seen = hass.data[SEEN].async_listen(send)

    @callback
    def release() -> None:
        unsub_signal()
        unsub_designs()
        unsub_seen()
        while listeners:
            listeners.pop()()

    connection.subscriptions[msg["id"]] = release
    connection.send_result(msg["id"])
    rewire()


def _targets(hass: HomeAssistant, panel_ids: list[str]) -> list[Any]:
    by_id = {p.panel_id: p for p in _loaded(hass)}
    if missing := [p for p in panel_ids if p not in by_id]:
        raise messages.error("no_panel_ids", ids=", ".join(missing))
    return [by_id[p] for p in panel_ids]


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/assign",
        vol.Required("design_id"): str,
        vol.Required("panel_ids"): [str],
        vol.Optional("wait", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_assign(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Show a design on panels, each compiled for its own glass; each then follows the design's saves."""
    if msg["design_id"] not in hass.data[DESIGNS]:
        messages.send_error(connection, msg["id"], websocket_api.ERR_NOT_FOUND, "no_design", design_id=msg["design_id"])
        return
    await _show_on(hass, connection, msg, lambda panel: panel.async_show_design(msg["design_id"], wait=msg["wait"]))


async def _show_on(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    screen: Callable[[Any], Awaitable[Any]],
) -> None:
    """Show `screen(panel)` on each panel asked for, and answer with the panels and what each reported."""
    try:
        targets = _targets(hass, msg["panel_ids"])
    except HomeAssistantError as err:
        send_translated(connection, msg["id"], websocket_api.ERR_NOT_FOUND, err)
        return

    async def show(panel: Any) -> Any:
        try:
            return await screen(panel)
        except (SpecError, LumiLangError, vol.Invalid, HomeAssistantError) as err:
            return {"t": "error", "why": str(err)}

    results = await asyncio.gather(*(show(p) for p in targets))
    reports = {p.panel_id: r for p, r in zip(targets, results, strict=True)}
    async_panels_changed(hass)
    hass.data[HEALTH].async_schedule()  # a design on a panel now: its broken bindings are a repair
    connection.send_result(msg["id"], {"panels": panels(hass), "reports": reports})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/screens/list"})
@websocket_api.require_admin
@callback
def ws_screens(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The screen files a panel can show: kept from an assistant, installed from the store or written by hand."""
    found = hass.data[FILES].screens
    rows = []
    for name in sorted(found):
        board = drawn_for.of_screen(hass, found[name])
        glass = board_display(board) if board else None
        code = bool((found[name].document or {}).get("script"))  # on a node the panel ignores it
        size = {"glass": {"w": glass.w, "h": glass.h}} if glass else {}  # a dashboard card's shape
        origin = _origin(found[name].sidecar or {})
        idle = kept_screen.waiting(hass, found[name])  # its buttons nobody allowed yet, on a panel or not
        row = {"file": name, "origin": origin, "board": board, "code": code, **size}
        rows.append(row | ({"idle": idle} if idle else {}))
    connection.send_result(msg["id"], {"screens": rows})


def _origin(sidecar: dict[str, Any]) -> str:
    return next((made for pin, made in (("claim", "assistant"), ("store", "store")) if pin in sidecar), "file")


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/screens/assign",
        vol.Required("file"): str,
        vol.Required("panel_ids"): [str],
        vol.Optional("wait", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_assign_screen(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:  # @req HA-82
    """Show a screen file on panels; each then follows the file's saves."""
    if msg["file"] not in hass.data[FILES].screens:
        messages.send_error(connection, msg["id"], websocket_api.ERR_NOT_FOUND, "no_screen", file=msg["file"])
        return
    await _show_on(hass, connection, msg, lambda panel: panel.async_show_file(msg["file"], wait=msg["wait"]))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/unassign",
        vol.Required("panel_ids"): [str],
        vol.Optional("wait", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_unassign(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Panels go back to their room screen; `wait`: with what each reported, as `designs/assign` answers."""
    try:
        targets = _targets(hass, msg["panel_ids"])
    except HomeAssistantError as err:
        send_translated(connection, msg["id"], websocket_api.ERR_NOT_FOUND, err)
        return
    errors: dict[str, str] = {}
    reports: dict[str, Any] = {}
    for panel in targets:
        try:
            reports[panel.panel_id] = await panel.async_show_spec({"area": AREA_THIS}, wait=msg["wait"])
        except (SpecError, LumiLangError, vol.Invalid, HomeAssistantError) as err:
            errors[panel.panel_id] = str(err)
    async_panels_changed(hass)
    hass.data[HEALTH].async_schedule()
    connection.send_result(msg["id"], {"panels": panels(hass), "errors": errors, "reports": reports})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/panels/keep_screen", vol.Required("panel_id"): str, vol.Required("screen"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_keep_screen(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The person confirms what an assistant or the website put on a panel; `screen`: the `unconfirmed` they were shown.
    Answers the panels."""
    try:
        (panel,) = _targets(hass, [msg["panel_id"]])
        await panel.async_confirm(msg["screen"])
    except HomeAssistantError as err:
        send_translated(connection, msg["id"], websocket_api.ERR_NOT_FOUND, err)
        return
    async_panels_changed(hass)
    connection.send_result(msg["id"], {"panels": panels(hass)})


# --- try it ---------------------------------------------------------------------------------


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/designs/preview_bundle", vol.Optional("board"): BOARD}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_preview_bundle(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The renderer a virtual panel runs (frontend.py's bundle), with the board's glass, for Try it."""
    try:
        display = board_display(board_ref(msg.get("board") or displays.RECOMMENDED))
        url = await hass.data[BUNDLES].async_url()
        x2 = hass.data[BUNDLES].has_2x
    except vol.Invalid as err:
        send_translated(connection, msg["id"], ERR_INVALID_DESIGN, err)
        return
    except BundleError as err:
        send_translated(connection, msg["id"], websocket_api.ERR_HOME_ASSISTANT_ERROR, err)
        return
    # x2: the browser asks for render-2x.wasm only where the bundle has it, so no page logs a 404.
    connection.send_result(msg["id"], {"url": url, "fw": VIRTUAL_FW, "display": display.as_dict(), "x2": x2})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/designs/compiler"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_compiler(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What the editor's own compiler (frontend/src/compile) reads besides hass.states, asked once per editor: the
    glass texts and state names in HA's language, the temperature unit, each script's service and fields (HA-25), the
    pinned `ha` library and HA's themes.
    The editor draws an edit with it at once; this integration's compile stays the authority. `outlines`: the icons
    the entities wear now and the tiles' own; a design with another is left to the integration (HA-280)."""  # @req HA-1
    domains = {s.domain for s in hass.states.async_all()} | {"climate"}
    translations = await async_get_translations(hass, hass.config.language, "entity_component", domains)
    icons = {mdi_name(s.attributes.get("icon")) for s in hass.states.async_all()} | SIZED_ICONS
    lib = hass.data.get(LIBRARY)
    data = hass.data
    connection.send_result(
        msg["id"],
        {
            "texts": await async_texts(hass),
            "translations": {k: v for k, v in translations.items() if ".entity_component." in k and ".state." in k},
            "temp_unit": str(hass.config.units.temperature_unit),
            "outlines": await async_outlines(hass, icons),
            "scripts": scripts(hass),  # a script tile's control follows its field's selector (HA-25)
            "library": lib
            and {"version": lib.version, "sha256": lib.sha256, "components": lib.components, "classes": lib.classes},
            "themes": {
                "themes": data.get(DATA_THEMES) or {},
                "default": data.get(DATA_DEFAULT_THEME),
                "default_dark": data.get(DATA_DEFAULT_DARK_THEME),
                "custom": hass.data[THEMES].by_mode() if THEMES in hass.data else {},
            },
        },
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/outlines",
        vol.Required("names"): vol.All([vol.All(str, vol.Length(max=80))], vol.Length(max=64)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_outlines(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The outlines of icons a person picks while editing, for the editor's own compiler."""  # @req HA-280
    connection.send_result(msg["id"], await async_outlines(hass, msg["names"]))


def _theme(hass: HomeAssistant, spec: dict[str, Any], glass: str | None = None) -> dict[str, Any] | None:
    """The `dn/lumilang/theme` a panel showing `spec` is sent; `glass` (light, dark) wears an HA look in that mode. A
    look
    (styles.py) wears its direction's colours once the editor has derived them, every token as the panel shows it."""
    own = _own_theme(hass, spec, glass)
    store = hass.data.get(THEMES)
    style = spec.get("look") or styles.STANDARD
    if store is not None and style != styles.STANDARD:
        look = spec.get("theme") or looks.DEFAULT_THEME
        builtin = None if looks.custom_id(look) is not None or look == "panel" else own
        if got := styled_colours(store, look, style, builtin, glass, glass or "dark"):
            return {**got["message"], "colors": got["shown"]}
    return own


theme_for = _theme  # what an assistant link draws in (link.py): the same message a panel gets


def _own_theme(hass: HomeAssistant, spec: dict[str, Any], glass: str | None = None) -> dict[str, Any] | None:
    data = hass.data
    look = spec.get("theme") or looks.DEFAULT_THEME
    themes, default = data.get(DATA_THEMES) or {}, data.get(DATA_DEFAULT_THEME)
    if glass and look in looks.HA_LOOKS:
        name = (data.get(DATA_DEFAULT_DARK_THEME) if glass == "dark" else None) or default
        return looks.message(themes.get(name) if look == "ha" and name else None, glass)
    store = hass.data.get(THEMES)
    if store is not None and (theme_id := looks.custom_id(look)) is not None:
        return store.shown(theme_id, glass)  # the editor's renderer takes no message: the colours go in the document
    return looks.look_message(look, None, looks.frontend(themes, default, data.get(DATA_DEFAULT_DARK_THEME)))


class TrySession:
    """A design running for the editor as it would on a panel: `dn/` messages out; a tap's actions are named, not run.

    Navigation (page verbs, a page tile) and everything the document does by itself work as on a panel; what would
    leave it, an action or a script on Home Assistant, is sent to the editor as `{would_run: [...]}` instead."""

    def __init__(
        self,
        hass: HomeAssistant,
        spec: dict[str, Any],
        ref: Any,
        area_id: str | None,
        send: Callable[[str, str], None],
        context: Context,
        send_error: Callable[[str], None] = lambda _msg: None,
        send_note: Callable[[list[str]], None] = lambda _lines: None,
    ) -> None:
        self._send_error, self._send_note = send_error, send_note
        self.hass, self.spec, self.ref, self.area_id, self._send = hass, spec, ref, area_id, send
        self.context = context  # taps act as the editor's user, as its own actions would
        self.closed = False
        self.stopped = False  # card.py: its screen was deleted, and may come back
        self.glass: str | None = None  # light or dark: the editor's pick, which a look worn in a mode follows
        self.caps: frozenset[str] = frozenset()  # the features the design's panel announces: drawn as it draws
        self.page = 0
        self.pages = 1
        self.local = False  # every page in the one document: its renderer turns them, the page key
        self.starts = [0]
        self.state: dict[str, Any] = {}
        self.clock = stamps.Clock(stamps.EDITOR)  # PRO-7: the editor's own counter for what it sends
        self.table = stamps.Table(stamps.EDITOR)
        self.stamped = False  # the glass keeps the stamp rule (STATE_STAMP_CAP): no nonce, no echo
        self.shown: int | None = None  # the page the renderer is known to show, once it has said or been told
        self._bindings: BindingSet | None = None
        self._actions: dict[str, Any] = {}  # verb -> Script
        self._pending: dict[str, Any] = {}
        self._writing = asyncio.Lock()  # shown in the order asked: the last edit is the one that stays
        self._flush_unsub: Callable[[], None] | None = None
        self.verbs_dropped = 0  # emits the editor's panel answers nothing for: a `sys.` verb, or no action named

    async def async_show(self, page: int, design_page: int | None = None) -> None:
        """Compile screen `page` (or the spec's `design_page`, from its first screen) and send it as a panel
        gets a screen: theme, document, state."""
        # The editor's renderer takes no dn/lumilang/theme (a virtual panel's doesn't): the look's colours are in the
        # document too, as for any panel without the theme cap.
        theme = None if board_display(board_ref(self.ref)).paper else self._look()
        screen = await self._compiled(page, design_page, theme)
        async with self._writing:
            document = await async_write_out(self.hass, screen["document"])
        if self.closed or self.stopped:  # the editor left while this compiled
            return
        display = board_display(board_ref(self.ref))
        self.stamped = stamps.STATE_STAMP_CAP in display.caps | self.caps  # drawn with the panel's caps, as compiled
        self._stop_screen()
        self.page, self.pages = screen["page"], screen["pages"]
        self.local, self.starts = bool(screen.get("local")), screen["starts"]
        self._actions = action_scripts(self._acts_on, ACTIONS_SCHEMA(screen["actions"]), "try")
        parsed = parse_bindings(self.hass, screen["bindings"])
        size = (display.w, display.h)
        self._bindings = BindingSet(self.hass, parsed, self._bound_changed, size, document=document)
        self.state = {**screen["state"], **self._bindings.async_start()}
        self._put(theme, document)

    @property
    def _acts_on(self) -> HomeAssistant:
        """Home Assistant to a tap's scripts: a card's checks each call first (card.py)."""
        return self.hass

    def _look(self) -> dict[str, Any] | None:
        """The theme message the screen is drawn in."""
        return _theme(self.hass, self.spec, self.glass)

    async def _compiled(self, page: int, design_page: int | None, theme: dict[str, Any] | None) -> dict[str, Any]:
        """The screen to show: card.py leaves out what its viewer may not see."""
        return await async_compile(self.hass, self.spec, self.ref, page, self.area_id, design_page, theme, self.caps)

    def _put(self, theme: dict[str, Any] | None, document: dict[str, Any]) -> None:
        """Send a compiled screen: theme, document, state (preview.py sends less)."""
        self._send(DN_THEME, json.dumps(theme, separators=(",", ":")) if theme else "")
        self._send(DN_DOC, json.dumps(document, separators=(",", ":")))
        self._send(DN_STATE, json.dumps(self.state))

    @callback
    def async_close(self) -> None:
        """The editor left: nothing more is sent, and running actions stop."""
        self.closed = True
        self._stop_screen()

    @callback
    def _stop_screen(self) -> None:
        for script in self._actions.values():
            self.hass.async_create_task(script.async_stop())
        if self._bindings:
            self._bindings.async_stop()
            self._bindings = None
        if self._flush_unsub:
            self._flush_unsub()
            self._flush_unsub = None
        self._pending = {}

    @callback
    def _bound_changed(self, diff: dict[str, Any]) -> None:
        self._pending.update(diff)
        if self._flush_unsub is None:
            self._flush_unsub = async_call_later(self.hass, PATCH_DEBOUNCE, self._flush)

    @callback
    def _flush(self, _now: Any) -> None:
        self._flush_unsub = None
        patch, self._pending = self._pending, {}
        if patch:
            self.state.update(patch)
            self._send(DN_PATCH, json.dumps(patch))

    @callback
    def _turn(self, page: int) -> None:
        """The editor turns the page: a stamped patch for a glass that keeps the rule, else the page key as a panel's
        page service pushes it (spec.pushed). The document stays."""
        self.page = self.shown = page
        if self.stamped:
            self.state[PAGE_KEY] = page
            stamp = self.clock.tick()
            self.table.note(PAGE_KEY, stamp)
            self._send(DN_PATCH, json.dumps({PAGE_KEY: page, **stamp.wire()}))
            return
        self.state[PAGE_KEY] = pushed(page, self.state.get(PAGE_KEY))
        self._send(DN_PATCH, json.dumps({PAGE_KEY: self.state[PAGE_KEY]}))

    async def async_emit(self, payload: str) -> None:
        """A tap from the editor's renderer; a page that doesn't compile is an `{error}` event, as at the start."""
        try:
            await self._async_emit(payload)
        except (SpecError, LumiLangError, vol.Invalid) as err:
            self._send_error(str(err))

    async def _async_emit(self, payload: str) -> None:
        """Page verbs page here, the rest run their actions."""
        emit = read_message(payload)
        if emit is None or not isinstance(emit.get("v"), str):
            return
        verb = emit["v"]
        if verb.startswith(SYSTEM_PREFIX):  # the panel firmware's own: this app implements none (display-fleet SEC-20)
            self._dropped(verb)
            return
        stamp = stamps.read(emit)
        self.clock.see(stamp)
        if verb in PAGE_VERBS:
            page = (self.page + (1 if verb == "page.next" else -1)) % self.pages
            if emit.get("from") == PAGE_KEY and isinstance(emit.get("value"), int | float):
                if self.table.admit(PAGE_KEY, stamp):  # an older stamp is a late one: dropped
                    self.page = self.shown = int(emit["value"])  # the renderer turned it itself: noted, not answered
                    if self.stamped:
                        self.state[PAGE_KEY] = self.page
            elif verb == "page.show" or (self.local and not str(emit.get("from") or "swipe").startswith("swipe")):
                pass  # a tap the renderer turned already but did not report
            elif not self.local:
                await self.async_show(page)
            else:
                self._turn(page)
            return
        script = self._actions.get(verb)
        if script is None:
            self._dropped(verb)
            return
        steps = script.sequence
        if len(steps) == 1 and steps[0].get("action") == f"{DOMAIN}.page":
            # A page tile names the spec's page; this session is the panel.
            target = int(steps[0]["data"]["page"])
            if self.local:
                self._turn(self.starts[target % len(self.starts)])
            else:
                await self.async_show(0, design_page=target)
            return
        variables = {"verb": verb, "value": emit.get("value"), "from": emit.get("from"), "doc": emit.get("doc")}
        variables |= {"state": dict(self.state), "panel_id": "try", "device_id": None}
        self._act(verb, script, variables)

    def _act(self, verb: str, script: Any, variables: dict[str, Any]) -> None:
        """The end of a tap: here its steps are named. After try_emit's answer, as a panel's tap does not wait."""
        self.hass.loop.call_soon(self._send_note, would_run(self.hass, script.sequence, variables))

    def _dropped(self, verb: str) -> None:
        """A verb nothing here implements: dropped, counted and logged, never relayed."""
        self.verbs_dropped += 1
        _LOGGER.info("the editor's panel emitted %s, which nothing here runs (%d dropped)", verb, self.verbs_dropped)


def would_run(hass: HomeAssistant, steps: list[dict[str, Any]], variables: dict[str, Any]) -> list[str]:  # @req HA-34
    """Each step as the editor shows it instead of running it: "light.turn_on · Kitchen", else its kind."""

    def text(value: Any) -> Any:
        if isinstance(value, str) and "{" in value:
            value = Template(value, hass)
        if isinstance(value, Template):  # a validated script's steps hold these
            try:
                return value.async_render(variables, parse_result=False)
            except TemplateError:
                return value.template
        return value

    out = []
    for step in steps:
        if "if" in step and all(isinstance(c, dict) and "value_template" in c for c in step["if"]):
            holds = all(
                str(text(c["value_template"])).strip().lower() in ("true", "1", "yes", "on") for c in step["if"]
            )
            out += would_run(hass, step.get("then" if holds else "else") or [], variables)
            continue
        action = text(step.get("action") or step.get("service"))
        if not action:
            out.append(next(iter(step), "step"))
            continue
        ids = (step.get("target") or {}).get("entity_id") or (step.get("data") or {}).get("entity_id") or []
        names = [
            (st.name if (st := hass.states.get(e)) else e)
            for e in ([text(ids)] if isinstance(ids, str) else map(text, ids))
        ]
        out.append(" · ".join([str(action), ", ".join(names)]) if names else str(action))
    return out


SESSION = vol.All(str, vol.Length(min=1, max=64))
# By connection and the try's `session` (client-chosen), else its subscription id.
TRIES: HassKey[dict[tuple[int, int | str], TrySession]] = HassKey(f"{DOMAIN}_tries")


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/try",
        vol.Exclusive("design_id", "what"): str,
        vol.Exclusive("design", "what"): EDITED,
        vol.Optional("board"): BOARD,
        vol.Optional("page", default=0): vol.All(int, vol.Range(min=0)),
        vol.Optional("area_id"): str,
        vol.Optional("session"): SESSION,
        vol.Optional("caps", default=list): [str],  # as designs/compile takes them
        vol.Optional("acts", default=False): bool,  # the person said that taps may control their devices (trying.py)
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_try(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Run a design for the editor: events `{leaf, payload}` as a panel's `dn/` messages, until unsubscribed."""
    try:
        design, spec = _spec_from(hass, msg)
        ref = _board_of(design, msg.get("board"))
    except (DesignError, vol.Invalid) as err:
        _design_error(connection, msg["id"], err)
        return

    @callback
    def send(leaf: str, payload: str) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {"leaf": leaf, "payload": payload}))

    area_id = msg.get("area_id") or (design or {}).get("area_id")

    @callback
    def send_error(message: str) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {"error": message}))

    @callback
    def send_note(lines: list[str]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], {"would_run": lines}))

    from .trying import EditorTry  # trying -> card imports this module

    session = EditorTry(hass, connection, msg, spec, ref, area_id, send, send_error, send_note)
    session.caps = frozenset(msg["caps"])
    key = (id(connection), msg.get("session") or msg["id"])
    if key in hass.data[TRIES]:
        messages.send_error(connection, msg["id"], ERR_INVALID_DESIGN, "try_running", session=key[1])
        return

    @callback
    def release() -> None:
        session.async_close()
        hass.data[TRIES].pop(key, None)

    connection.subscriptions[msg["id"]] = release
    hass.data[TRIES][key] = session
    connection.send_result(msg["id"])
    if "session" in msg:
        connection.send_message(websocket_api.event_message(msg["id"], {"session": msg["session"]}))
    try:
        await session.async_show(msg["page"])
    except (SpecError, LumiLangError, vol.Invalid) as err:
        send_error(str(err))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/try_emit",
        vol.Exclusive("subscription", "which"): int,
        vol.Exclusive("session", "which"): SESSION,
        vol.Required("leaf"): str,
        vol.Required("payload"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_try_emit(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What the editor's renderer sends as a panel's `up/`: a tap pages, names what it would run, or, once the
    person allowed it, runs it as them (trying.py); nothing else."""
    which = msg.get("session") or msg.get("subscription")
    session = hass.data[TRIES].get((id(connection), which)) if which is not None else None
    if session is None:
        messages.send_error(connection, msg["id"], websocket_api.ERR_NOT_FOUND, "no_try_session", session=which)
        return
    if msg["leaf"] == UP_EMIT:
        await session.async_emit(msg["payload"])
    connection.send_result(msg["id"])


COMMANDS = (
    ws_themes_list,
    ws_themes_subscribe,
    ws_themes_create,
    ws_themes_update,
    ws_themes_duplicate,
    ws_themes_derive,
    ws_themes_styled,
    ws_themes_styled_wanted,
    ws_themes_delete,
    ws_list,
    ws_seed,
    ws_get,
    ws_create,
    ws_update,
    ws_delete,
    ws_duplicate,
    ws_import,
    ws_export,
    ws_history,
    ws_restore,
    ws_copy_layout,
    ws_subscribe,
    ws_compile,
    ws_pictures,
    ws_boards,
    ws_palette,
    ws_wire,
    ws_panels,
    ws_panels_subscribe,
    ws_assign,
    ws_unassign,
    ws_keep_screen,
    ws_screens,
    ws_assign_screen,
    ws_preview_bundle,
    ws_compiler,
    ws_outlines,
    ws_try,
    ws_try_emit,
)


@callback
def async_setup(hass: HomeAssistant) -> None:
    hass.data[TRIES] = {}
    for command in COMMANDS:
        websocket_api.async_register_command(hass, command)
