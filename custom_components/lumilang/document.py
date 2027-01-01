"""A design saved as one LumiLang document (the layout `flow`): what is saved is what the editor changes and what every
touch panel gets. Beside it `parts` holds each tile's bindings, actions and state, and the choices it was made from;
`screens` says which of the document's pages are one page of the design.

`settle` makes the tiles: once, when one is added, its choices change or its device does. A tile a person changed by
hand is never made again. `show` only fills in the colours and icons of the panel. The panel finds the columns by its
own size class, scrolls and turns the pages."""  # @req HA-311

from __future__ import annotations

from collections.abc import Iterator
from copy import deepcopy
import hashlib
import json
import re
from typing import Any

from homeassistant.core import HomeAssistant
import voluptuous as vol

from . import spec as specs
from .display import Display
from .tiles import WHILE_CAP, Tile, as_mdi, marked, settle_camera
from .values import calc

LAYOUT = "flow"
OWN = ("document", "parts", "screens")  # a spec's keys that are this module's
# A screen under 42 mm high has one column, one over 100 mm wide three, an upright one one (LumiLang's size classes).
COLUMNS = {"columns": 1, "when": {"regular": {"columns": 2}, "wide": {"columns": 3}, "portrait": {"columns": 1}}}
WIDE = {"regular": {"span": 2}, "wide": {"span": 2}, "portrait": {"span": 1}}
ROW_MM, GAP_MM = 12.0, 2.0
ASIDE = {"margin-left": "2.5mm", "margin-right": "2.5mm"}  # clear of the edge a swipe starts at
BANDS = {"head": "5.5mm", "dots": "3.5mm"}
VALUE = {"font": "numeral", "color": "fg"}  # a reading's number
GRID_ROWS = 16  # a panel's grid takes no more rows, and on a small screen each tile is one
# What the tiles are made for, whatever the screen: touch, and what a panel needs to draw the document.
CAPS = frozenset({"mdi", "tint_state", WHILE_CAP})
MADE_ON = Display(800, 480, 160, nodes=32767, caps=CAPS)


def columns(width_mm: float, height_mm: float) -> int:
    """The columns a panel of this size finds, for the editor."""
    if height_mm > width_mm or min(width_mm, height_mm) < 42:
        return 1
    return 3 if width_mm > 100 else 2


class Cell:
    """The room every tile is made for: one column, or two (a small screen's whole width)."""

    columns, rows, row_mm, column_mm, focus, room_mm = 2, 99, ROW_MM, 33.0, False, 0.0

    def width(self, span: int) -> float:
        return 45.0 if span > 1 else self.column_mm

    def tall(self, rows: int) -> float:
        return rows * ROW_MM + (rows - 1) * GAP_MM


def _grids(document: dict[str, Any]) -> list[dict[str, Any]]:
    return [k for k in document["root"]["children"] if str(k.get("id")).startswith("grid")]


def pages(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """The design's pages as lists of tiles, read from its document: what the editor and the rest of HA know it by."""
    out: list[dict[str, Any]] = []
    for grid, screen in zip(_grids(spec["document"]), spec["screens"], strict=True):
        tiles = [deepcopy(spec["parts"][k["id"]]["tile"]) for k in grid["children"] if k.get("id") in spec["parts"]]
        if screen.get("more"):
            out[-1]["tiles"] += tiles
        else:
            out.append({**screen, "tiles": tiles})
    return out


def check(spec: dict[str, Any]) -> None:
    """Whether a spec's document, parts and screens belong together: raises vol.Invalid."""
    try:
        grids = _grids(spec["document"])
        ids = [k["id"] for g in grids for k in g["children"] if re.fullmatch(r"t\d+", str(k.get("id")))]
        fits = len(grids) == len(spec["screens"]) and not spec["screens"][0].get("more") and len(ids) == len(set(ids))
    except (KeyError, TypeError, AttributeError, IndexError):
        fits = False
    if not fits or set(ids) != spec["parts"].keys() or spec.get("layout") != LAYOUT:
        raise vol.Invalid("the design's document does not go with its parts and screens")


def _titles(screens: list[dict[str, Any]]) -> list[str | None]:
    """Each screen's title: a page that goes on is numbered."""
    out: list[str | None] = []
    title, part = None, 1
    for k, screen in enumerate(screens):
        title, part = (title, part + 1) if screen.get("more") else (screen.get("title"), 1)
        more = part > 1 or (k + 1 < len(screens) and screens[k + 1].get("more"))
        out.append(specs._part(title, part) if more else title)
    return out


def _taken(document: dict[str, Any], tid: str, part: dict[str, Any]) -> Tile:
    """A tile as the document holds it: its node, its sheets, what feeds it and what it does."""
    node = next(k for g in _grids(document) for k in g["children"] if k.get("id") == tid)
    sheets = [
        {**{k: v for k, v in layer.items() if k not in ("root", "hidden")}, **_sheet(c)}
        for layer in document.get("layers", [])
        for c in layer["root"]["children"]
        if re.match(rf"{tid}\D", str(c.get("id")))
    ]
    node = {k: v for k, v in node.items() if k != "height"}  # a drawing alone on its page: the page's, not its own
    return Tile(node, part["bindings"], part["actions"], part["rows"], sheets, part["state"], size=part["size"])


def _sheet(child: dict[str, Any]) -> dict[str, Any]:
    root = {k: v for k, v in child.items() if k not in ("id", "hidden")}
    return {"id": child["id"], "hidden": child["hidden"], "root": root}


def _mark(tile: Tile, entity: str | None) -> str:
    """What a tile is now, to see later whether a person changed it; its entity's id left out, for that may change."""
    said = json.dumps([tile.node, tile.layers, tile.bindings, tile.actions], sort_keys=True)
    return hashlib.sha256(said.replace(entity or "\0", "").encode()).hexdigest()[:16]


def _facts(ctx: specs.Context, tile: dict[str, Any], titles: list[str | None]) -> Any:
    """What a tile's look takes from its device (or the page it opens); None while Home Assistant cannot say."""
    if "entity" not in tile:
        return titles[tile["page"] - 1 :][:1] if "page" in tile else []
    e = ctx.entities.get(tile["entity"])
    if e is None or e.state in (None, "unavailable", "unknown"):
        return None
    return [e.name, e.icon, e.device_class, e.made_for]


def settle(spec: dict[str, Any], ctx: specs.Context, card: bool = False) -> dict[str, Any]:
    """`spec`, its `pages` now in its document: a tile it has is moved, a new one made, one no longer there dropped.
    `card`: on a dashboard card, whose tiles open Home Assistant's own dialogs, so they are made for it."""
    old, left = spec.get("document"), dict(spec.get("parts") or {})
    asked = specs._pages(spec)
    titles = [p.get("title") for p in asked]
    kept: dict[int, dict[str, Any]] = {}  # id(Tile) -> the part it was
    parts: dict[str, dict[str, Any]] = {}
    screens: list[tuple[dict[str, Any], list[Tile]]] = []
    lib: set[str] = set()

    def make(tile: dict[str, Any], tid: str) -> Tile:
        cell = Cell()
        t = specs._tile(tile, tid, cell, ctx, titles, mdi=True, dpi=MADE_ON.dpi, lib=lib, card=card, flowing=True)
        if tile.get("tile") == "lumilang":
            t.rows = max(t.rows, specs.drawn_cells(tile["node"], cell, MADE_ON.dpi)[0])
        return t

    def part_of(tile: dict[str, Any]) -> str | None:
        """The part a tile already is: the first left that was made from the same choices."""
        found = next((k for k, p in left.items() if p["tile"] == tile), None)
        if found is None and any(
            p["tile"].get("entity") == tile.get("entity", "") and by_hand(k, p) for k, p in left.items()
        ):
            raise specs.SpecError(
                f"the tile of {tile['entity']} was changed by hand: its settings cannot be changed any more. "
                "Remove it, save, and add it again"
            )
        return found

    def by_hand(tid: str, part: dict[str, Any]) -> bool:
        return _mark(_taken(old or {}, tid, part), part["tile"].get("entity")) != part["mark"]

    for page in asked:
        tiles, fresh = [], []
        for k, tile in enumerate(page["tiles"]):
            if tile.get("page", 0) > len(asked):
                raise specs.SpecError(f"a page tile shows page {tile['page']}; the design has {len(asked)}")
            facts = _facts(ctx, tile, titles)
            tid = part_of(tile)
            part = left.pop(tid) if tid else None
            if part and (by_hand(tid, part) or (not card and facts in (None, part["facts"]))):
                tiles.append(deepcopy(_taken(old, tid, part)))
                kept[id(tiles[-1])] = part
            else:
                tid = tid or next(t for n in range(len(parts) + len(left) + 1) if (t := f"t{n}") not in (*parts, *left))
                tiles.append(make(tile, tid))
                fresh.append(k)
            parts[tiles[-1].node["id"]] = {"tile": tile, "facts": part["facts"] if part and facts is None else facts}
        names, title = specs._own_names(
            page["tiles"], tiles, ctx, page.get("title"), spec.get("header") or specs.HEADERS[0]
        )
        for k in names.keys() & set(fresh):  # a name that would be cut is the device's own  @req HA-211
            tiles[k] = make({**page["tiles"][k], "name": names[k]}, tiles[k].node["id"])
        for k in fresh:
            _fit(tiles[k])
            if (goto := tiles[k].goto) is not None:
                to = {"device_id": "{{ device_id }}", "page": goto - 1}
                tiles[k].actions = {f"{tiles[k].node['id']}.tap": [{"action": f"{specs.DOMAIN}.page", "data": to}]}
        first = {"title": title} if title else {}
        screens += [
            ({"more": True} if n else first, tiles[n : n + GRID_ROWS]) for n in range(0, max(1, len(tiles)), GRID_ROWS)
        ]
    every = [t for _, ts in screens for t in ts]
    specs._apart(every)
    document = _document(spec, screens, parts, ctx, old or {}, [t for t in every if id(t) in kept])
    for t in every:
        tid = t.node["id"]
        part = parts[tid]
        part |= {
            "bindings": t.bindings,
            "actions": t.actions,
            "state": t.state,
            "rows": t.rows,
            "size": t.size or "1x1",
        }
        was = kept.get(id(t))
        part["mark"] = was["mark"] if was else _mark(_taken(document, tid, part), part["tile"].get("entity"))
    rest = {k: v for k, v in spec.items() if k not in ("tiles", "pages", *(() if "pages" in spec else ("title",)))}
    return {**rest, "document": document, "parts": parts, "screens": [s for s, _ in screens]}


def _fit(t: Tile) -> None:
    """A new tile's node for a grid whose columns the panel finds: at least as high as its rows and as its neighbour."""
    settle_camera(t, Cell().width(specs._span(t)), Cell().tall(t.rows), MADE_ON.mm, MADE_ON.dpi)
    height = t.node.pop("height", None)
    if t.node["type"] != "value":  # a reading is as high as its large number
        t.node["min-height"] = (
            height if isinstance(height, str) and height.endswith("mm") else f"{Cell().tall(t.rows):g}mm"
        )
    if t.node.pop("span", 1) > 1:
        t.node["when"] = WIDE


def _document(
    spec: dict[str, Any],
    screens: list[tuple[dict[str, Any], list[Tile]]],
    parts: dict[str, dict[str, Any]],
    ctx: specs.Context,
    old: dict[str, Any],
    kept: list[Tile],
) -> dict[str, Any]:
    """The document around the tiles: header, a grid a page, dots, swipes, and every sheet in one layer for each way
    they open (a panel takes few layers, and one sheet is open)."""
    header, n = spec.get("header") or specs.HEADERS[0], len(screens)
    base, lay = specs.Grid.for_display(MADE_ON, header), specs.Lay(header=header)
    titles = _titles([s for s, _ in screens])
    kids = [specs._head(base, lay, titles, n > 1)]
    for k, (_, tiles) in enumerate(screens):
        grid = {"type": "row", "width": "fill", "height": "fill", "gap": f"{GAP_MM:g}mm", "scroll": "y", **COLUMNS}
        grid["children"] = [t.node for t in tiles]
        if not tiles:
            grid = specs._content([], base, "grid", spec.get("empty") or ctx.texts["empty"])[0]
        elif len(tiles) == 1 and (parts[tiles[0].node["id"]]["tile"].get("node") or {}).get("height") == "fill":
            tiles[0].node["height"] = "fill"  # a whole screen drawn by an AI or a person
            grid = {k: grid[k] for k in ("width", "height", "children")} | {"type": "col"}
        kids.append({**grid, **ASIDE, "id": f"grid{k}"} | ({"hidden": specs._on_page(k)} if n > 1 else {}))
    kids.append(specs._foot(base, specs._paged_dots(n) if n > 1 else None))
    kids = [{**k, **ASIDE, "width": "fill", "height": BANDS[k["id"]]} if k["id"] in BANDS else k for k in kids]
    tiles = [t for _, ts in screens for t in ts]
    swipe = n > 1 and {"left": specs._turn(1, n), "right": specs._turn(-1, n)}
    name = f"ha_{specs._slug(spec.get('title') or titles[0])}"
    doc = specs._shell(old.get("id") or name, kids, tiles, base, True, n > 1, swipe, True, ({}, {}))
    doc.pop("layers", None)
    doc = specs._timed(doc, lay)
    if any(t.node["type"] == "clock" for t in tiles):
        doc["globals"] = dict(specs.CLOCK_GLOBALS)
    doc = as_mdi(marked(doc, ctx.texts["decimal"]))
    _keep_components(doc, old, kept)
    if layers := list(_layers(tiles)):
        doc["layers"] = as_mdi({"layers": layers})["layers"]
    said = json.dumps([doc["root"], doc.get("components"), doc.get("layers")])
    status = {**doc["classes"]["status"], "font": "body"}
    classes = {**doc["classes"], "status": status, "value": VALUE, **(old.get("classes") or {})}
    doc["classes"] = {k: v for k, v in classes.items() if f'"{k}"' in said or f"'{k}'" in said}  # a panel holds each
    return doc


def _keep_components(doc: dict[str, Any], old: dict[str, Any], kept: list[Tile]) -> None:
    """A tile that stays keeps the component it was made with; a new tile's that differs gets a name of its own."""
    theirs, now, stay = old.get("components") or {}, doc.get("components") or {}, {t.node["id"] for t in kept}
    for name in {t.node["type"] for t in kept} & theirs.keys():
        if name in now and now[name] != theirs[name]:
            new = next(f"{name}_{n}" for n in range(2, 999) if f"{name}_{n}" not in theirs)
            mine = [k for g in _grids(doc) for k in g["children"] if k.get("type") == name and k.get("id") not in stay]
            for node in mine:
                node["type"] = new
            if mine:
                now[new] = now[name]
        now[name] = theirs[name]
    if now:
        doc["components"] = now


def _layers(tiles: list[Tile]) -> Iterator[dict[str, Any]]:
    groups: dict[str, tuple[dict[str, Any], list[dict[str, Any]]]] = {}
    for x in (x for t in tiles for x in t.layers):
        way = {k: v for k, v in x.items() if k not in ("id", "hidden", "root")}
        sheet = {**x["root"], "id": x["id"], "hidden": x["hidden"]}
        groups.setdefault(json.dumps(way, sort_keys=True), (way, []))[1].append(sheet)
    for n, (way, sheets) in enumerate(groups.values()):
        root = {"type": "col", "width": "fill", "gap": 0} | ({"height": "fill"} if way["anchor"] == "fill" else {})
        shut = calc(" && ".join(f"({s['hidden'][1:-1]})" for s in sheets))
        yield {**way, "id": f"sheets{n}", "hidden": shut, "root": root | {"children": sheets}}


def beside(spec: dict[str, Any], saved: dict[str, Any] | None) -> dict[str, Any]:
    """An edited design's spec with the document it was saved with, which its tiles are then put into."""
    if spec.get("layout") != LAYOUT or "document" in spec or "area" in spec or "document" not in (saved or {}):
        return spec
    return {**spec, **{k: saved[k] for k in OWN}}


async def async_settled(
    hass: HomeAssistant, spec: dict[str, Any], before: dict[str, Any] | None = None
) -> dict[str, Any]:
    """`spec` as it is saved: of this layout, its tiles in its document (`before`, the saved one, where it has none of
    its own); of any other, as it is. Raises vol.Invalid where the document cannot be made."""
    if spec.get("layout") != LAYOUT or "area" in spec:
        return {k: v for k, v in spec.items() if k not in OWN}
    spec = beside(spec, before)
    try:
        return settle(specs.SPEC_SCHEMA(spec), await specs.async_context(hass, spec))
    except specs.SpecError as err:
        raise vol.Invalid(str(err)) from err


def show(
    spec: dict[str, Any], display: Display, ctx: specs.Context, page: int, design_page: int | None
) -> dict[str, Any]:
    """The saved document as a screen, as `compile_spec` answers; the caller puts the look's colours in."""
    if "document" not in spec or "pages" in spec or "tiles" in spec or display.card:
        spec = settle(spec, ctx, bool(display.card))
    document, parts, n = spec["document"], spec["parts"], len(spec["screens"])
    starts = [k for k, s in enumerate(spec["screens"]) if not s.get("more")]
    if design_page is not None:
        page = starts[max(0, min(design_page, len(starts) - 1))]
    page = max(0, min(page, n - 1))
    if n > 1 and specs.STATE_STAMP_CAP in display.caps:
        document = {**document, "shared": [specs.PAGE_KEY]}
    titles = _titles(spec["screens"])
    out: dict[str, Any] = {"bindings": {}, "actions": {}, "state": {specs.PAGE_KEY: page} if n > 1 else {}, "tiles": {}}
    placed, index = [], 0
    for grid in _grids(document):
        placed.append([])
        for node in (k for k in grid["children"] if k.get("id") in parts):
            part = parts[node["id"]]
            for key in ("bindings", "actions", "state"):
                out[key] |= part[key]
            if "entity" in part["tile"]:
                out["tiles"][node["id"]] = part["tile"]["entity"]
            span = 2 if "when" in node else 1
            placed[-1].append({"index": index, "span": span, "rows": part["rows"], "size": part["size"]})
            index += 1
    return out | {
        "document": document,
        "nodes": [k for g in _grids(document) for k in g["children"] if k.get("id") in parts],
        "pages": n,
        "page": page,
        "starts": starts,
        "dots": 3.5 if n > 1 else None,
        "titles": titles,
        "titled": any(titles),
        "page_names": specs.page_names([titles[k] for k in starts], ctx.texts.get("page") or specs.TEXTS["page"]),
        "placed": placed,
        "layouts": [LAYOUT] * n,
        **({"local": True} if n > 1 else {}),
    }
