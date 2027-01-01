"""A design saved as one LumiLang document (the layout `flow`): what is saved is what the editor changes and what every
touch panel gets. Beside it `parts` holds each tile's bindings, actions and state, and the choices it was made from;
`screens` says which of the document's pages are one page of the design.

`settle` makes the tiles: once, when one is added, its choices change or its device does. A tile a person changed by
hand is never made again. `show` only fills in the colours and icons of the panel. Where a tile stands, and on which
page, is in the document once for each of LumiLang's size classes; the panel takes its own."""  # @req HA-311

from __future__ import annotations

from collections.abc import Iterator
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import math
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
# LumiLang's size classes, a later one winning: the most columns, and the mm a page's rows have on its smallest board.
# The first is a tile's own place, the others are its `when`.
SHAPES = {"compact": (1, 26.0), "regular": (2, 40.0), "wide": (4, 54.0), "portrait": (1, 40.0)}
ROW_MM, GAP_MM = 12.0, 2.0
HEIGHTS = {"height", "min-height", "max-height"}
PLACE = ("span", "hidden", "when")  # a tile's keys that are its place, as its height is while nobody changed that
# A word of an action's data, and what the editor calls the control.
CONTROLS = {
    "brightness_pct": "brightness", "color_temp_kelvin": "white", "hs_color": "colour", "volume_level": "volume",
    "media_play": "play", "todo.": "items",
}  # fmt: skip
GROWS = 1.5  # how far a line may grow past its mm: a page of few tiles ends above the screen's foot
# A wide screen is read from further away: what its tiles look like there.
LARGER = {
    "chip": {"width": "9.5mm", "height": "9.5mm"},
    "glyph": {"width": "5.5mm", "height": "5.5mm"},
    "name": {"font": "body"},
    "state": {"font": "body"},
    "feature": {"width": "11mm", "height": "11mm"},
}
PAGED = "floor(page)"  # in a document that pages on some size class
LAST = "last"  # the state key with the number of the last page, which differs by size class
ASIDE = {"margin-left": "2.5mm", "margin-right": "2.5mm"}  # clear of the edge a swipe starts at
BANDS = {"head": "5.5mm", "dots": "3.5mm"}
# What the tiles are made for, whatever the screen: touch, and what a panel needs to draw the document.
CAPS = frozenset({"mdi", "tint_state", WHILE_CAP})
MADE_ON = Display(800, 480, 160, nodes=32767, caps=CAPS)


def size_class(width_mm: float, height_mm: float) -> str:
    """The places a screen takes: its size class's, or another's that fit its room better."""
    if height_mm > width_mm:
        return "regular" if width_mm >= 72 else "portrait"
    return "wide" if width_mm > 100 and height_mm >= 62 else "regular" if height_mm >= 48 else "compact"


@dataclass(frozen=True)
class Place:
    """Where one size class shows a tile: its page of the design's page, its columns, and its line's mm of the page."""

    page: int
    span: int
    line_mm: float
    page_mm: float  # of all the page's lines
    lines: int


def _tall(rows: float) -> float:
    """The mm of a line; a heading's is of no rows."""
    return rows * ROW_MM + (rows - 1) * GAP_MM if rows else specs.SECTION_H


def _packed(sizes: list[tuple[int, int]], columns: int, room: float) -> list[list[list[int]]]:
    """Pages of lines of tiles, in order, as the panel's grid lays them; a heading has its own line and stays with the
    tile after it."""
    pages: list[list[list[int]]] = []
    free = 0

    def height(lines: list[list[int]]) -> float:
        return sum(max(min(_tall(sizes[i][1]), room) for i in x) for x in lines) + GAP_MM * (len(lines) - 1)

    for i, (span, rows) in enumerate(sizes):
        span = min(span, columns) if rows else columns
        page = pages[-1] if pages else []
        beside = bool(page) and span <= free
        tried = [*page[:-1], [*page[-1], i]] if beside else [*page, [i]]
        headed = bool(page) and not sizes[page[-1][0]][1]
        if page and (height(tried) <= room or (headed and len(page) == 1)):
            pages[-1] = tried
            free = free if beside else columns
        else:
            pages.append([*([page.pop()] if headed else []), [i]])
            free = columns
        free -= span
    return pages


def arrange(sizes: list[tuple[int, int]], shape: str) -> tuple[int, list[Place]]:
    """A design page on one size class, from each tile's columns and rows: the grid's columns, and the tiles' places.
    As few pages as can be, the first of them full; then side by side before one above the other."""
    most, room = SHAPES[shape]
    counts = range(2, most + 1) if most > 1 and sum(rows > 0 for _, rows in sizes) > 1 else [1]
    tries = [(n, _packed(sizes, n, room)) for n in counts]
    columns, pages = min(
        tries, key=lambda t: (len(t[1]), -sum(map(len, t[1][0] if t[1] else [])), sum(map(len, t[1])), t[0])
    )
    out: dict[int, Place] = {}
    for k, lines in enumerate(pages):
        mm = [max(min(_tall(sizes[i][1]), room) for i in x) for x in lines]
        for line, tall in zip(lines, mm, strict=True):
            for i in line:
                out[i] = Place(k, min(sizes[i][0], columns) if sizes[i][1] else columns, tall, sum(mm), len(lines))
    return columns, [out[i] for i in range(len(sizes))]


def starts(sizes: list[list[tuple[int, int]]], shape: str) -> list[int]:
    """The page each design page starts at on a size class, and after them the number of pages."""
    out = [0]
    for page in sizes:
        out.append(out[-1] + max([p.page + 1 for p in arrange(page, shape)[1]], default=1))
    return out


class Cell:
    """The room every tile is made for: one column, or two (a small screen's whole width)."""

    columns, rows, row_mm, column_mm, focus, room_mm = 3, 99, ROW_MM, 33.0, False, 0.0

    def width(self, span: int) -> float:
        return 45.0 if span > 1 else self.column_mm

    def tall(self, rows: int) -> float:
        return _tall(rows)


def _grids(document: dict[str, Any]) -> list[dict[str, Any]]:
    return [k for k in document["root"]["children"] if str(k.get("id")).startswith("grid")]


def pages(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """The design's pages as lists of tiles, read from its document: what the editor and the rest of HA know it by."""
    out = []
    for grid, screen in zip(_grids(spec["document"]), spec["screens"], strict=True):
        here = {k.get("id") for k in grid["children"]}
        out.append({**screen, "tiles": [deepcopy(p["tile"]) for tid, p in spec["parts"].items() if tid in here]})
    return out


def check(spec: dict[str, Any]) -> None:
    """Whether a spec's document, parts and screens belong together: raises vol.Invalid."""
    try:
        grids = _grids(spec["document"])
        ids = [k["id"] for g in grids for k in g["children"] if re.fullmatch(r"t\d+", str(k.get("id")))]
        fits = len(grids) == len(spec["screens"]) and len(ids) == len(set(ids))
    except (KeyError, TypeError, AttributeError, IndexError):
        fits = False
    if not fits or set(ids) != spec["parts"].keys() or spec.get("layout") != LAYOUT:
        raise vol.Invalid("the design's document does not go with its parts and screens")


def _taken(document: dict[str, Any], tid: str, part: dict[str, Any]) -> Tile:
    """A tile as the document holds it: its node, its sheets, what feeds it and what it does."""
    node = next(k for g in _grids(document) for k in g["children"] if k.get("id") == tid)
    sheets = [
        {**{k: v for k, v in layer.items() if k not in ("root", "hidden")}, **_sheet(c)}
        for layer in document.get("layers", [])
        for c in layer["root"]["children"]
        if re.match(rf"{tid}\D", str(c.get("id")))
    ]
    node = {k: v for k, v in node.items() if k not in PLACE and not (k in part["room"] and v == part["room"][k])}
    if part["span"] > 1:
        node["span"] = part["span"]
    return Tile(node, part["bindings"], part["actions"], part["rows"], sheets, part["state"], size=part["size"])


def _sheet(child: dict[str, Any]) -> dict[str, Any]:
    root = {k: v for k, v in child.items() if k not in ("id", "hidden")}
    return {"id": child["id"], "hidden": child["hidden"], "root": root}


def _renamed(what: Any, ids: dict[str, str]) -> Any:
    """`what` with each tile's id, and the keys that start with it, as `ids` says: a tile is named by its place."""
    said = re.sub(r'(?<![\w.])t\d+(?=[._])|(?<="id": ")t\d+(?=")', lambda m: ids.get(m[0], m[0]), json.dumps(what))
    return json.loads(said)


def _mark(tile: Tile, entity: str | None) -> str:
    """What a tile is now, to see later whether a person changed it; its place and its entity left out, for they may
    change."""
    now = [tile.node, tile.layers, tile.bindings, tile.actions]
    said = json.dumps(_renamed(now, {tile.node["id"]: "t"}), sort_keys=True)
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
    moved: dict[str, str] = {}  # a kept tile's id -> the one of its place now
    parts: dict[str, dict[str, Any]] = {}
    screens: list[tuple[dict[str, Any], list[Tile]]] = []
    lib: set[str] = set()

    def make(tile: dict[str, Any], tid: str) -> Tile:
        cell = Cell()
        t = specs._tile(tile, tid, cell, ctx, titles, mdi=True, dpi=MADE_ON.dpi, lib=lib, card=card)
        if tile.get("tile") == "lumilang":
            t.rows = max(t.rows, specs.drawn_cells(tile["node"], cell, MADE_ON.dpi)[0])
        elif tile.get("size") == "2x2":
            t.rows = max(t.rows, 3)  # higher than 2x1, whose control takes two rows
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
            place = f"t{len(parts)}"
            if part and (by_hand(tid, part) or (not card and facts in (None, part["facts"]))):
                tiles.append(deepcopy(_taken(old, tid, part)))
                kept[id(tiles[-1])] = part
                moved[tid] = place
            else:
                tiles.append(make(tile, place))
                fresh.append(k)
            parts[place] = {"tile": tile, "facts": part["facts"] if part and facts is None else facts}
        names, title = specs._own_names(
            page["tiles"], tiles, ctx, page.get("title"), spec.get("header") or specs.HEADERS[0]
        )
        for k in names.keys() & set(fresh):  # a name that would be cut is the device's own  @req HA-211
            tiles[k] = make({**page["tiles"][k], "name": names[k]}, tiles[k].node["id"])
        for k in fresh:
            span = specs._span(tiles[k])
            settle_camera(tiles[k], Cell().width(span), _tall(tiles[k].rows), MADE_ON.mm, MADE_ON.dpi)
            tiles[k].node.pop("height", None)
            if (goto := tiles[k].goto) is not None:
                to = {"device_id": "{{ device_id }}", "page": goto - 1}
                tiles[k].actions = {f"{tiles[k].node['id']}.tap": [{"action": f"{specs.DOMAIN}.page", "data": to}]}
        screens.append(({"title": title} if title else {}, tiles))
    every = [t for _, ts in screens for t in ts]
    for t in every:
        if id(t) in kept:
            t.node, t.layers, t.bindings, t.actions, t.state = _renamed(
                [t.node, t.layers, t.bindings, t.actions, t.state], moved
            )
    specs._apart(every)
    spans, own = {t.node["id"]: specs._span(t) for t in every}, {t.node["id"]: set(t.node) for t in every}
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
            "span": spans[tid],
            "room": {k: v for k, v in t.node.items() if k in HEIGHTS and k not in own[tid]},
        }
        was = kept.get(id(t))
        part["mark"] = was["mark"] if was else _mark(_taken(document, tid, part), part["tile"].get("entity"))
    rest = {k: v for k, v in spec.items() if k not in ("tiles", "pages", *(() if "pages" in spec else ("title",)))}
    return {**rest, "document": document, "parts": parts, "screens": [s for s, _ in screens]}


def _groups(tiles: list[Tile], parts: dict[str, dict[str, Any]], texts: dict[str, str]) -> Iterator[dict[str, Any]]:
    """The tiles' nodes group by group, each group under its heading."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for t in tiles:
        domain = str(parts[t.node["id"]]["tile"].get("entity")).split(".")[0]
        groups.setdefault(specs.SECTIONS.get(domain, "other"), []).append(t.node)
    for name, nodes in groups.items():
        yield specs._heading(texts.get(f"section_{name}") or specs.TEXTS[f"section_{name}"], 1)
        yield from nodes


def _place(nodes: list[dict[str, Any]], sizes: list[tuple[int, int]], ends: dict[str, list[int]], k: int) -> Any:
    """Puts each node of design page `k` where every size class shows it, and returns the grid's columns. A node with a
    height of its own keeps it."""
    grid: dict[str, Any] = {}
    own = [HEIGHTS if "height" in node else node.keys() & HEIGHTS for node in nodes]
    for n, (shape, end) in enumerate(ends.items()):
        columns, places = arrange(sizes, shape)
        (grid if not n else grid.setdefault("when", {}).setdefault(shape, {}))["columns"] = columns
        for node, place, size, keeps in zip(nodes, places, sizes, own, strict=True):
            gaps = GAP_MM * (place.lines - 1)
            share = place.line_mm / (place.page_mm + gaps)  # the page's height shared by its lines
            at = {"span": place.span, "hidden": specs._on_page(end[k] + place.page) if end[-1] > 1 else False}
            if size[1]:
                at |= {"height": f"{math.floor(100 * share)}%", "max-height": f"{GROWS * place.line_mm:g}mm"}
            _patch(node, n, shape, {key: v for key, v in at.items() if key not in keeps})
    return grid


def _patch(node: dict[str, Any], n: int, shape: str, at: dict[str, Any]) -> None:
    """What a node is on the `n`th size class: its own keys for the first, else its `when`. A wide or an upright screen
    may be a regular one too, whose keys its own then undo."""
    if not n:
        node |= at
        return
    for was in (node, node.get("when", {}).get("regular", {})):
        if other := {k: v for k, v in at.items() if was.get(k) != v}:
            node.setdefault("when", {}).setdefault(shape, {}).update(other)


def _larger(v: Any) -> Any:
    """A component with its controls for a wide screen: a name of two lines, a higher bar, keys near what they set."""
    if isinstance(v, list):
        return [_larger(x) for x in v]
    if not isinstance(v, dict):
        return v
    v = {k: _larger(x) for k, x in v.items()}
    kids = v.get("children")
    keys = v.get("type") == "row" and any(k.get("class") == "feature" for k in kids or [])
    more = {"name": {"max-lines": 2}, "rail": {"height": "11mm"}}.get(
        str(v.get("max-lines", 1) == 1 and v.get("class"))
    ) or ({"max-width": "50mm"} if keys and v.get("width") == "fill" else None)
    return {**v, "when": {**v.get("when", {}), "wide": more}} if more else v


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
    header = spec.get("header") or specs.HEADERS[0]
    base, lay = specs.Grid.for_display(MADE_ON, header), specs.Lay(header=header)
    titles = [s.get("title") for s, _ in screens]
    rows = {t.node["id"]: (specs._span(t), t.rows) for _, ts in screens for t in ts}
    nodes = [list(_groups(ts, parts, ctx.texts)) if spec.get("grouped") else [t.node for t in ts] for _, ts in screens]
    sizes = [[rows.get(k.get("id"), (1, 0)) for k in page] for page in nodes]
    ends = {shape: starts(sizes, shape) for shape in SHAPES}
    most = max(e[-1] for e in ends.values())
    head = specs._head(base, lay, titles, len(screens) > 1)
    grids = []
    for k, page in enumerate(nodes):
        if page:
            grid = {"type": "row", "width": "fill", "height": "fill", "gap": f"{GAP_MM:g}mm", "scroll": "y"}
            grid |= _place(page, sizes[k], ends, k) | {"children": page}
        else:
            grid = specs._content([], base, "grid", spec.get("empty") or ctx.texts["empty"])[0]
        # What scrolls keeps its bar's lane free at the right, which is as wide as the margin.
        grids.append({**grid, **(ASIDE if not page else {"margin-left": ASIDE["margin-left"]}), "id": f"grid{k}"})
        for shown in [grids[-1], *(head["children"][k : k + 1] if header == "title" else [])] if len(nodes) > 1 else []:
            for n, (shape, end) in enumerate(ends.items()):  # a design page is hidden while another one is shown
                before = [f"{specs.SHOWN} < {end[k]}"] if k else []
                after = [f"{specs.SHOWN} >= {end[k + 1]}"] if k + 1 < len(nodes) else []
                _patch(shown, n, shape, {"hidden": calc(" || ".join(before + after))})
    kids = [head, *grids, specs._foot(base, _dots(most) if most > 1 else None)]
    kids = [{**k, **ASIDE, "width": "fill", "height": BANDS[k["id"]]} if k["id"] in BANDS else k for k in kids]
    tiles = [t for _, ts in screens for t in ts]
    swipe = most > 1 and {"left": specs._turn(1, LAST), "right": specs._turn(-1, LAST)}
    name = f"ha_{specs._slug(spec.get('title') or titles[0])}"
    doc = specs._shell(old.get("id") or name, kids, tiles, base, True, most > 1, swipe, True, ({}, {}))
    doc.pop("layers", None)
    doc = specs._timed(doc, lay)
    if any(t.node["type"] == "clock" for t in tiles):
        doc["globals"] = dict(specs.CLOCK_GLOBALS)
    doc = as_mdi(marked(doc, ctx.texts["decimal"]))
    doc["components"] = _larger(doc.get("components") or {})
    _keep_components(doc, old, kept)
    if layers := list(_layers(tiles)):
        doc["layers"] = as_mdi({"layers": layers})["layers"]
    said = json.dumps([doc["root"], doc.get("components"), doc.get("layers")])
    status = {**doc["classes"]["status"], "font": "body"}
    classes = {**doc["classes"], "status": status}
    classes |= {k: {**classes[k], "when": {"wide": more}} for k, more in LARGER.items() if k in classes}
    classes |= {k: {**classes[k], "border-radius": "6mm"} for k in ("chip", "feature")}  # round at either size
    if any(arrange(size, "wide")[0] == SHAPES["wide"][0] for size in sizes):  # a long word would be broken in two
        del classes["name"]["when"]
    classes |= {k: v for k, v in (old.get("classes") or {}).items() if k not in classes}
    doc["classes"] = {k: v for k, v in classes.items() if f'"{k}"' in said or f"'{k}'" in said}  # a panel holds each
    return doc


def _dots(most: int) -> dict[str, Any]:
    """A dot for each page this size class has; a count past MAX_DOTS."""
    if most > specs.MAX_DOTS:
        count = {"type": "label", "class": "state", "width": "fill", "text-align": "center"}
        return {"justify": "center", "children": [count | {"text": f"{{{specs.SHOWN} + 1}} / {{{LAST} + 1}}"}]}
    dots = specs._paged_dots(most)
    for k, dot in enumerate(dots["children"]):
        dot["hidden"] = calc(f"{LAST} < {max(k, 1)}")
    return dots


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
    """An edited design's spec with the document it was saved with, which its tiles are then put into; one that had its
    tiles in groups under headings keeps them."""
    if spec.get("layout") != LAYOUT or "document" in spec or "area" in spec or not saved:
        return spec
    if "sections" in (saved.get("layout"), *(p.get("layout") for p in saved.get("pages", []))):
        return {**spec, "grouped": True}
    return {**spec, **{k: saved[k] for k in (*OWN, "grouped") if "document" in saved and k in saved}}


def gained(old: dict[str, Any], new: dict[str, Any]) -> list[dict[str, Any]]:
    """What a design's tiles do as a document that they did not before, said before it is saved: a screen that was too
    small for a control, or a layout without it, left it out."""
    had = {json.dumps(step, sort_keys=True) for steps in old["actions"].values() for step in steps}
    more: dict[str, set[str]] = {}
    for verb, steps in new["actions"].items():
        said = [x for step in steps if (x := json.dumps(step, sort_keys=True)) not in had]
        if said:
            what = {name for word, name in CONTROLS.items() if any(word in x for x in said)}
            more.setdefault(verb.split(".")[0], set()).update(what or {"other"})
    return [
        {"severity": "warning", "code": "more_controls", "index": index, "what": sorted(more[tid])}
        | {"message": f"new on this screen: {', '.join(sorted(more[tid]))}"}
        for index, tid in enumerate(new["ids"])
        if tid in more
    ]


async def async_settled(
    hass: HomeAssistant, spec: dict[str, Any], before: dict[str, Any] | None = None
) -> dict[str, Any]:
    """`spec` as it is saved: of this layout, its tiles in its document (`before`, the saved one, where it has none of
    its own); of any other, as it is. Raises vol.Invalid where the document cannot be made."""
    if spec.get("layout") != LAYOUT or "area" in spec:
        return {k: v for k, v in spec.items() if k not in (*OWN, "grouped")}
    spec = beside(spec, before)
    try:
        return settle(specs.SPEC_SCHEMA(spec), await specs.async_context(hass, spec))
    except specs.SpecError as err:
        raise vol.Invalid(str(err)) from err


def resolved(document: dict[str, Any], display: Display) -> dict[str, Any]:
    """The document with the places of this screen's size class in it, for the editor, which marks the tiles."""
    shape = size_class(*display.mm)

    def own(node: dict[str, Any]) -> dict[str, Any]:
        node = {**node, "children": [own(k) for k in node["children"]]} if "children" in node else dict(node)
        return node | node.pop("when", {}).get(shape, {})

    return {**document, "root": own(document["root"])}


def show(
    spec: dict[str, Any], display: Display, ctx: specs.Context, page: int, design_page: int | None
) -> dict[str, Any]:
    """The saved document as a screen, as `compile_spec` answers; the caller puts the look's colours in."""
    if "document" not in spec or "pages" in spec or "tiles" in spec or display.card:
        spec = settle(spec, ctx, bool(display.card))
    document, parts = spec["document"], spec["parts"]
    shape = size_class(*display.mm)
    nodes = [g["children"] if "columns" in g else [] for g in _grids(document)]
    sizes = [[(p["span"], p["rows"]) if (p := parts.get(k.get("id"))) else (1, 0) for k in page] for page in nodes]
    begin = starts(sizes, shape)
    n = begin.pop()
    if design_page is not None:
        page = begin[max(0, min(design_page, len(begin) - 1))]
    page = max(0, min(page, n - 1))
    wide, high = display.mm
    if shape != ("portrait" if high > wide else "wide" if wide > 100 else "regular" if high >= 42 else "compact"):
        document = resolved(document, display)  # the panel would take the places of its own class
    if n > 1 and specs.STATE_STAMP_CAP in display.caps:
        document = {**document, "shared": [specs.PAGE_KEY]}
    state = {specs.PAGE_KEY: page, LAST: n - 1} if PAGED in json.dumps(document) else {}
    out: dict[str, Any] = {"bindings": {}, "actions": {}, "state": state, "tiles": {}}
    for tid, part in parts.items():
        for key in ("bindings", "actions", "state"):
            out[key] |= part[key]
        if "entity" in part["tile"]:
            out["tiles"][tid] = part["tile"]["entity"]
    index = {tid: k for k, tid in enumerate(parts)}
    placed: list[list[dict[str, Any]]] = [[] for _ in range(n)]
    titles: list[str | None] = [None] * n
    columns = [1] * n
    for first, last, screen, kids, size in zip(begin, [*begin[1:], n], spec["screens"], nodes, sizes, strict=True):
        for k in range(first, last):
            titles[k] = specs._part(screen.get("title"), k - first + 1) if last - first > 1 else screen.get("title")
        wide, places = arrange(size, shape)
        columns[first:last] = [wide] * (last - first)
        for node, place in zip(kids, places, strict=True):
            if (tid := node.get("id")) in parts:
                entry = {"index": index[tid], "span": place.span, "rows": parts[tid]["rows"]}
                placed[first + place.page].append(entry | {"size": parts[tid]["size"]})
    return out | {
        "document": document,
        "nodes": sorted((k for p in nodes for k in p if k.get("id") in index), key=lambda k: index[k["id"]]),
        "pages": n,
        "page": page,
        "starts": begin,
        "dots": 3.5 if n > 1 else None,
        "titles": titles,
        "titled": any(titles),
        "page_names": specs.page_names([titles[k] for k in begin], ctx.texts.get("page") or specs.TEXTS["page"]),
        "placed": placed,
        "columns": columns,
        "ids": list(parts),
        "layouts": [LAYOUT] * n,
        **({"local": True} if n > 1 else {}),
    }
