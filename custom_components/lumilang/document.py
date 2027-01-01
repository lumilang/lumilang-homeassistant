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
from .lumilang import state_keys
from .stamps import STATE_STAMP_CAP
from .tiles import (
    CARD_WEAR,
    CHART_CLASSES,
    CHART_COMPONENTS,
    CLASSES as TILE_CLASSES,
    CLOCK_GLOBALS,
    COMPONENTS,
    ROW_KEY,
    ROWS,
    SEG_CLASSES,
    WHILE_CAP,
    WHILE_CLASSES,
    Tile,
    as_mdi,
    marked,
    pictured,
    settle_camera,
    waited,
)  # fmt: skip
from .values import calc, pick as pick_value

LAYOUT = "flow"
OWN = ("document", "parts", "screens", "places")  # a spec's keys that are this module's
KEPT = (*OWN, "grouped", "frame")  # all of them: also whether groups have headings, and the mark around the tiles
MOST_VALUES = 5_100  # a document's, parsed: what a C3 and a 3.5" board without extra memory hold (HA-311.md)
# LumiLang's size classes, a later one winning: the most
# columns, the mm a page's rows have on its smallest board, and those of a line of one row.
# The first is a tile's own place, the others are its `when`.
SHAPES = {"compact": (1, 26.0, 12), "regular": (2, 40.0, 12), "wide": (4, 54.0, 12), "portrait": (1, 40.0, 12)}
# LumiLang has no class of its own for a 7" screen and larger: what differs there stands beside the document.
ROOMY = {"large": (4, 82.0, 14), "upright": (2, 124.0, 12)}
ROOMY["huge"] = ROOMY["large"]  # arranged as a large one, everything in it HUGE times as big
# A tile a page: inside a circle, and on a screen with no room for the bands.
ROOMY["round"] = ROOMY["tiny"] = (1, 25.0, 12)
HUGE = 1.8
SHAPES |= ROOMY
ROW_MM, GAP_MM = 12.0, 2.0
HEIGHTS = {"height", "min-height", "max-height"}
PLACE = ("span", "hidden", "when")  # a tile's keys that are its place, as its height is while nobody changed that
WHOLE = ("weather.", "climate.", "clock")  # what has a form of its own where it is alone, its number large
GROWS = 1.5  # how far a line may grow past its mm: a page of few tiles ends above the screen's foot
FEW = {1: 1.8, 2: 2.5, 3: 2.0}  # on a large screen further, the fewer lines its page has


def _larger_classes(shape: str, few: bool) -> dict[str, dict[str, str]]:
    """What tiles look like on a large screen, which is read from further away; `few`: no page has more than two
    lines, so there is room for more."""
    k = (HUGE if shape == "huge" else 1) * (1.3 if few else 1)
    chip, glyph = ({"width": f"{k * mm:.1f}mm", "height": f"{k * mm:.1f}mm"} for mm in (9.5, 5.5))
    state, line = {"font": "title" if k > 1 else "body"}, {"height": 26 if k > 1 else 20}
    return {"chip": chip, "glyph": glyph, "feature": chip, "name": {"font": "body"}, "state": state, "line": line}


# A number a tile is about stands apart from its words: the panel's large digits are digits alone, and where a line is
# short it is the words that go.
SPLIT = ("reading", "reading_toned", "climate")


def _apart(v: Any, target: str = "") -> Any:
    """A component of SPLIT with that text as its two parts; `target`: a heating's, its setpoint a number with that
    word under it where a large screen has room."""
    if isinstance(v, list):
        return [_apart(x, target) for x in v]
    if not isinstance(v, dict):
        return v
    if v.get("text") == {"param": "say"}:
        line = {"type": "label", "max-lines": 1}
        if not target:
            number = {**line, "class": "count", "text": {"param": "num"}, "hidden": {"param": "none"}}
            words = {**line, "class": "unit", "text-overflow": "ellipsis", "text": {"param": "unit"}}
            return {"type": "row", "class": "reading", "width": "fill", "align": "end", "children": [number, words]}
        kids = [{**line, "class": "state", "text": text} for text in ({"param": "now"}, "{mode}")]
        return {"type": "row", "class": "line", "width": "fill", "gap": "1mm", "wrap": True, "children": kids}
    if v.get("class") == "big" and target:
        word = {
            "type": "label",
            "style": {"font": "label", "color": "muted"},
            "text": target,
            "text-align": "center",
            "width": "fill",
        }
        word |= {"hidden": True, "when": {shape: {"hidden": False} for shape in ("large", "huge")}}
        kids = [{**v, "class": "count"}, word]
        return {"type": "col", "width": "fill", "justify": "center", "gap": 0, "children": kids}
    return {k: _apart(x, target) for k, x in v.items()}


PAGED = "floor(page)"  # in a document that pages on some size class
# What a panel's parsed document may hold, 8 B a value: 13 KB above the reserve on an S3 (nodes > 100), a C3's half.
TREE_VALUES = {True: 1_600, False: 800}
LAST = "last"  # the state key with the number of the last page, which differs by size class
ASIDE = {"margin-left": "2.5mm", "margin-right": "2.5mm"}  # clear of the edge a swipe starts at
BANDS = {"head": "5.5mm", "dots": "3.5mm"}
BARE = 2.5  # the edge over the tiles where the header is nothing
PAGE_DOTS = {
    "page_dot": {"background-color": "surface-3", "border-radius": "0.75mm", "width": "1.5mm", "height": "1.5mm"},
    "page_dot_on": {"background-color": "fg", "border-radius": "0.75mm", "width": "1.5mm", "height": "1.5mm"},
}
# On a large screen the clock stands as far from the edge as the tiles do; the dots' band gives most of that back.
CLEAR = {
    "head": {shape: {"margin-top": "1.5mm"} for shape in ROOMY}
    | {"round": {"height": "15.5%", "justify": "center"}, "tiny": {"hidden": True}},
    "dots": {shape: {"height": "2.5mm"} for shape in ROOMY} | {"round": {"height": "15.5%"}, "tiny": {"hidden": True}},
}
# What the tiles are made for, whatever the screen: touch, and what a panel needs to draw the document.
CAPS = frozenset({"mdi", "tint_state", WHILE_CAP})
MADE_ON = Display(800, 480, 160, nodes=32767, caps=CAPS)


def size_class(width_mm: float, height_mm: float, shape: str = "rect") -> str:
    """The places a screen takes: its size class's, or another's that fit its room better."""
    if shape == "round":
        return "round"
    if height_mm < 20:
        return "tiny"
    if height_mm > width_mm:
        return "portrait" if width_mm < 72 else "upright" if height_mm >= 135 else "regular"
    return (
        "huge"
        if width_mm > 200 and height_mm >= 150
        else "large"
        if width_mm > 100 and height_mm >= 80
        else "wide"
        if width_mm > 100 and height_mm >= 62
        else "regular"
        if height_mm >= 48
        else "compact"
    )


def room(display: Display, header: str | None = None) -> tuple[float, float]:
    """The mm a page has on a screen, between the edges and the two bands."""
    wide, high = display.mm
    bands = BARE + 3.5 if header == "none" else 9.0
    return (wide * 0.795, high * 0.69) if display.shape == "round" else (wide - 5.0, high - bands - 0.5)


@dataclass(frozen=True)
class Place:
    """Where one size class shows a tile: its page of the design's page, its columns, and its line's mm of the page."""

    page: int
    span: int
    rows: int  # one where a tile's slider or keys stand beside its name
    line_mm: float
    page_mm: float  # of all the page's lines
    lines: int


def _tall(rows: float) -> float:
    """The mm of a line; a heading's is of no rows."""
    return rows * ROW_MM + (rows - 1) * GAP_MM if rows else specs.SECTION_H


def _packed(sizes: list[tuple[int, float]], columns: int, room: float, skip: bool) -> list[list[list[int]]]:
    """Pages of lines of tiles, as the panel's grid lays them; a heading has its own line and stays with the tile after
    it. `skip`: a tile that does not fit is passed over for a later one that does."""
    pages, left = [], list(range(len(sizes)))
    while left:
        lines: list[list[int]] = []
        free, above, line = 0, 0.0, 0.0
        for i in list(left):
            span, tall = sizes[i]
            beside = span <= free
            more = max(tall - line, 0) if beside else tall + GAP_MM * bool(lines)
            headed = len(lines) == 1 and line == specs.SECTION_H
            if lines and above + more > room and not headed:
                if skip:
                    continue
                break
            above += more
            line, free = max(line, tall) if beside else tall, (free if beside else columns) - span
            lines = [*lines[:-1], [*lines[-1], i]] if beside else [*lines, [i]]
            left.remove(i)
        if left and len(lines) > 1 and sizes[lines[-1][0]][1] == specs.SECTION_H:
            left[:0] = lines.pop()
        pages.append(lines)
    return pages


def arrange(sizes: list[tuple[int, int, int]], shape: str) -> tuple[int, list[Place]]:
    """A design page on one size class, from each tile's columns, rows and the rows it has where two columns hold it in
    one line: the grid's columns, and the tiles' places. As few pages as can be, in order if that takes no more, the
    first of them full; then controls below the name before beside it, and side by side before one above the other."""
    most, room, row = SHAPES[shape]
    scale = HUGE if shape == "huge" else 1
    several = sum(rows > 0 for _, rows, _ in sizes) != 1  # an empty page has places for more than one
    headed = not all(rows for _, rows, _ in sizes)
    tries = []
    for n in range(2, most + 1) if most > 1 and several else [1]:
        for low in (False, True) if several else (False,):
            shown = [
                (min(span, n) if rows else n, flat if low and (flat > 1 or min(span, n) > 1) else rows)
                for span, rows, flat in sizes
            ]
            tall = [(span, min(row if rows == 1 else _tall(rows), room)) for span, rows in shown]
            for skip in (False,) if headed else (False, True):
                pages = _packed(tall, n, room, skip)
                full = sum(map(len, pages[0])) if pages else 0
                tries.append(((len(pages), skip, -full, low, sum(map(len, pages)), n), shown, tall, pages))
    (*_, columns), shown, tall, pages = min(tries, key=lambda t: t[0])
    out: dict[int, Place] = {}
    for k, lines in enumerate(pages):
        mm = [max(tall[i][1] for i in x) for x in lines]
        for line, high in zip(lines, mm, strict=True):
            out |= {i: Place(k, *shown[i], high * scale, sum(mm) * scale, len(lines)) for i in line}
    return columns, [out[i] for i in range(len(sizes))]


def starts(sizes: list[list[tuple[int, int, int]]], shape: str) -> list[int]:
    """The page each design page starts at on a size class, and after them the number of pages."""
    out = [0]
    for page in sizes:
        out.append(out[-1] + max([p.page + 1 for p in arrange(page, shape)[1]], default=1))
    return out


class Cell:
    """The room every tile is made for: one column, or two (a small screen's whole width)."""

    columns, rows, row_mm, column_mm, wide_mm, whole, room_mm = 3, 99, ROW_MM, 33.0, 45.0, False, 0.0

    def width(self, span: int) -> float:
        return self.wide_mm if span > 1 else self.column_mm

    def tall(self, rows: int) -> float:
        return _tall(rows)


class Whole(Cell):
    """The room of a weather or thermostat tile that is alone on its page: all of it, down to a 2.4" screen's."""

    columns, rows, column_mm, whole, room_mm = 1, 1, 50.0, True, 31.0


def _alone(page: dict[str, Any]) -> bool:
    tiles = page["tiles"]
    return (
        len(tiles) == 1 and tiles[0].get("size") == "2x2" and str(tiles[0].get("entity") or "clock").startswith(WHOLE)
    )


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
    return Tile(
        node, part["bindings"], part["actions"], part["rows"], sheets, part["state"], size=part["size"], low=part["low"]
    )


def _sheet(child: dict[str, Any]) -> dict[str, Any]:
    root = {k: v for k, v in child.items() if k not in ("id", "hidden")}
    return {"id": child["id"], "hidden": child["hidden"], "root": root}


def _renamed(what: Any, ids: dict[str, str]) -> Any:
    """`what` with each tile's id, its sheet's and the keys that start with it, as `ids` says: a tile is named by its
    place."""
    said = re.sub(r'(?<![\w.])t\d+(?=[._])|(?<="id": ")t\d+(?=\D)', lambda m: ids.get(m[0], m[0]), json.dumps(what))
    return json.loads(said)


def _mark(tile: Tile, entity: str | None) -> str:
    """What a tile is now, to see later whether a person changed it; its place and its entity left out, for they may
    change."""
    now = [tile.node, tile.layers, tile.bindings, tile.actions, tile.state]
    return _digest(_renamed(now, {tile.node["id"]: "t"}), entity or "\0")


def _digest(what: Any, without: str = "\0") -> str:
    return hashlib.sha256(json.dumps(what, sort_keys=True).replace(without, "").encode()).hexdigest()[:16]


def _frame(document: dict[str, Any], parts: dict[str, Any]) -> str:
    """The mark of what is around the tiles: header, pages, classes, and each tile's place."""
    around = deepcopy({k: v for k, v in document.items() if k != "id"})
    for grid in _grids(around):
        grid["children"] = [{x: k[x] for x in PLACE if x in k} if k.get("id") in parts else k for k in grid["children"]]
    sheets = [s for s in around.pop("layers", []) for c in s["root"]["children"] if not re.match(r"t\d+\D", c["id"])]
    return _digest([around, sheets])


def by_hand(spec: dict[str, Any]) -> set[str]:
    """What a person changed in a saved document: the ids of its tiles, and "" for what is around them."""
    whole, parts = _joined(spec["document"], spec["places"]) or {}, spec["parts"]
    hand = {t for t, p in parts.items() if _mark(_taken(whole, t, p), p["tile"].get("entity")) != p["mark"]}
    return hand | ({""} if "frame" in spec and _frame(whole, parts) != spec["frame"] else set())


def remark(spec: dict[str, Any], hand: set[str]) -> None:
    """Marks a saved document anew after entities in it got other names; `hand` is what was changed by hand before."""
    whole, parts = _joined(spec["document"], spec["places"]) or {}, spec["parts"]
    for tid in parts.keys() - hand:
        parts[tid]["mark"] = _mark(_taken(whole, tid, parts[tid]), parts[tid]["tile"].get("entity"))
    if "" not in hand:
        spec["frame"] = _frame(whole, parts)


def _facts(ctx: specs.Context, tile: dict[str, Any], titles: list[str | None]) -> Any:
    """What a tile's look takes from its device (or the page it opens); None while Home Assistant cannot say."""
    if "entity" not in tile:
        return titles[tile["page"] - 1 :][:1] if "page" in tile else []
    e = ctx.entities.get(tile["entity"])
    if e is None or e.state in (None, "unavailable", "unknown"):
        return None
    return [e.name, e.icon, e.device_class, e.made_for]


def settle(spec: dict[str, Any], ctx: specs.Context, card: float = 0, lost: list[str] | None = None) -> dict[str, Any]:
    """`spec`, its `pages` now in its document: a tile it has is moved, a new one made, one no longer there dropped.
    `card`: the mm of a dashboard card, whose tiles open Home Assistant's own dialogs, so they are made for it. `lost`
    gets the name of each tile changed by hand that is not taken over, and "" for a change around the tiles."""
    old, left = _joined(spec.get("document"), spec.get("places") or {}), dict(spec.get("parts") or {})
    asked = specs._pages(spec)
    titles = [p.get("title") for p in asked]
    kept: dict[int, dict[str, Any]] = {}  # id(Tile) -> the part it was
    moved: dict[str, str] = {}  # a kept tile's id -> the one of its place now
    parts: dict[str, dict[str, Any]] = {}
    screens: list[tuple[dict[str, Any], list[Tile]]] = []
    hand = by_hand(spec) if old else set()

    def make(tile: dict[str, Any], tid: str) -> Tile:
        cell = Whole() if alone else Cell()
        if card:  # as wide as it is there
            cell.column_mm, cell.wide_mm = (card - 5 - GAP_MM) / 2, card - 5
        t = specs._tile(tile, tid, cell, ctx, titles, MADE_ON.dpi, bool(card))
        if alone:
            t.rows = 9  # as high as the page
        elif tile.get("tile") == "lumilang":
            t.rows = max(t.rows, specs.drawn_cells(tile["node"], cell, MADE_ON.dpi)[0])
        elif t.rows == 2 and t.node["type"] in ROWS:  # in one line, or a row lower, where the page is short of room
            t.rows, t.low = (3, 2) if tile.get("size") == "2x2" else (2, int(t.size == "2x1"))
        return t

    def part_of(tile: dict[str, Any]) -> str | None:
        """The part a tile already is: the first left that was made from the same choices."""
        return next((k for k, p in left.items() if p["tile"] == tile), None)

    for page in asked:
        tiles, fresh, alone = [], [], not card and _alone(page)
        for k, tile in enumerate(page["tiles"]):
            if tile.get("page", 0) > len(asked):
                raise specs.SpecError(f"a page tile shows page {tile['page']}; the design has {len(asked)}")
            if (facts := _facts(ctx, tile, titles)) is not None and alone:
                facts = [*facts, "alone"]  # one that is no longer so is made again
            tid = part_of(tile)
            part = left.pop(tid) if tid else None
            place = f"t{len(parts)}"
            if part and (tid in hand or (not card and facts in (None, part["facts"]))):
                tiles.append(deepcopy(_taken(old, tid, part)))
                kept[id(tiles[-1])] = part
                moved[tid] = place
            else:
                tiles.append(make(tile, place))
                fresh.append(k)
            parts[place] = {"tile": tile, "facts": part["facts"] if part and facts is None else facts}
        names, title = {}, page.get("title")
        if not card:
            names, title = specs._own_names(page["tiles"], tiles, ctx, title, spec.get("header") or specs.HEADERS[0])
        titles[len(screens)] = title
        for k in names.keys() & set(fresh):  # a name that would be cut is the device's own  @req HA-211
            tiles[k] = make({**page["tiles"][k], "name": names[k]}, tiles[k].node["id"])
        for k in fresh:
            span = specs._span(tiles[k])
            settle_camera(tiles[k], Cell().width(span), _tall(tiles[k].rows), MADE_ON.mm, MADE_ON.dpi)
            if (goto := tiles[k].goto) is not None:
                to = {"device_id": "{{ device_id }}", "page": goto - 1}
                tiles[k].actions = {f"{tiles[k].node['id']}.tap": [{"action": f"{specs.DOMAIN}.page", "data": to}]}
        screens.append(({"title": title} if title else {}, tiles))
    every = [t for _, ts in screens for t in ts]
    for t in every:
        part = parts[moved.get(t.node["id"], "") if id(t) in kept else t.node["id"]]
        if "page" in part["tile"] and (named := titles[part["tile"]["page"] - 1]) and part["facts"] != [named]:
            part["facts"] = [named]  # the page got its title after this tile was made
            t.node |= {} if part["tile"].get("name") else {"name": named}
        if id(t) in kept:
            t.node, t.layers, t.bindings, t.actions, t.state = _renamed(
                [t.node, t.layers, t.bindings, t.actions, t.state], moved
            )
    if lost is not None:
        lost += [_named(left[k]["tile"], ctx) if k else k for k in sorted(hand - moved.keys())]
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
            "low": t.low,
            "size": t.size or "1x1",
            "span": spans[tid],
            "room": {k: v for k, v in t.node.items() if k in HEIGHTS and k not in own[tid]},
        }
        was = kept.get(id(t))
        part["mark"] = was["mark"] if was else _mark(_taken(document, tid, part), part["tile"].get("entity"))
    frame = _frame(document, parts)
    places = _beside(document)
    if (values := specs._values(document)) > MOST_VALUES and not card:
        raise specs.SpecError(ctx.texts["too_much"].format(percent=math.ceil(100 * values / MOST_VALUES)))
    rest = {k: v for k, v in spec.items() if k not in ("tiles", "pages", *(() if "pages" in spec else ("title",)))}
    own = {"document": document, "parts": parts, "screens": [s for s, _ in screens], "places": places}
    return {**rest, **own, "frame": frame}


def _named(tile: dict[str, Any], ctx: specs.Context) -> str:
    entity = ctx.entities.get(tile.get("entity", ""))
    return tile.get("name") or (entity.name if entity else tile.get("entity") or tile["tile"])


def _groups(tiles: list[Tile], parts: dict[str, dict[str, Any]], texts: dict[str, str]) -> Iterator[dict[str, Any]]:
    """The tiles' nodes group by group, each group under its heading."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for t in tiles:
        domain = str(parts[t.node["id"]]["tile"].get("entity")).split(".")[0]
        groups.setdefault(specs.SECTIONS.get(domain, "other"), []).append(t.node)
    for name, nodes in groups.items():
        yield specs._heading(texts.get(f"section_{name}") or specs.TEXTS[f"section_{name}"], 1)
        yield from nodes


def _place(nodes: list[dict[str, Any]], sizes: list[tuple[int, int, int]], ends: dict[str, list[int]], k: int) -> Any:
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
            if size[1] > place.rows == 1:  # its slider or keys beside its name
                at["type"] = "row"
            elif node.get("when", {}).get("regular", {}).get("type"):
                at["type"] = "col"
            if size[1]:
                most = FEW.get(place.lines, GROWS) if shape in ROOMY else GROWS
                if shape in ("round", "tiny"):
                    most = 9
                if shape == "round":  # its icon over its name
                    at |= {"type": "col", "align": "center", "justify": "center"}
                at |= {"height": f"{math.floor(100 * share)}%", "max-height": f"{most * place.line_mm:g}mm"}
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
    """A component with its controls for a large screen: a name of two lines, a higher bar, keys near what they set; and
    keys that fit half a tile."""
    if isinstance(v, list):
        return [_larger(x) for x in v]
    if not isinstance(v, dict):
        return v
    v = {k: _larger(x) for k, x in v.items()}
    kids = v.get("children")
    keys = v.get("type") == "row" and any(k.get("class") == "feature" for k in kids or [])
    more = {}
    for shape, k in (("large", 1.0), ("huge", HUGE)):
        what = {"name": {"max-lines": 2}, "rail": {"height": f"{11 * k:g}mm"}}
        if own := what.get(str(v.get("max-lines", 1) == 1 and v.get("class"))) or (
            {"max-width": f"{50 * k:g}mm"} if keys and v.get("width") == "fill" else None
        ):
            more[shape] = own
    if rail := v.get("type") == "row" and any(k.get("class") == "rail" for k in kids or []):
        more["round"] = {"hidden": True}  # no room for it with what is above it: a tap opens the sheet
    if rail or keys or v.get("class") == "rail":
        more["tiny"] = {"hidden": True}
    if v.get("class") == "tile":
        more["round"] = {"gap": "1mm"}
    if keys and any(k.get("type") == "spacer" for k in kids):
        v["gap"] = "0.5mm"
        more["round"] = {"gap": 0}  # three keys side by side
    return {**v, "when": {**v.get("when", {}), **more}} if more else v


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
    titles = [s.get("title") for s, _ in screens]
    of = {t.node["id"]: (specs._span(t), t.rows, t.low or t.rows) for _, ts in screens for t in ts}
    nodes = [
        list(_groups(ts, parts, ctx.texts)) if spec.get("grouped") else [t.node for t in specs._dense(ts, 2)]
        for _, ts in screens
    ]
    sizes = [[of.get(k.get("id"), (1, 0, 0)) for k in page] for page in nodes]
    ends = {shape: starts(sizes, shape) for shape in SHAPES}
    most = max(e[-1] for e in ends.values())
    head = _head(header, titles)
    grids = []
    for k, page in enumerate(nodes):
        if page:
            grid = {"type": "row", "width": "fill", "height": "fill", "gap": f"{GAP_MM:g}mm", "scroll": "y"}
            grid |= _place(page, sizes[k], ends, k) | {"children": page}
        else:
            note = {"type": "label", "class": "state", "width": "fill", "text-align": "center", "max-lines": 6}
            note |= {"text": spec.get("empty") or ctx.texts["empty"]}
            grid = {"type": "col", "class": "state", "width": "fill", "height": "fill", "children": [note]}
        # What scrolls keeps its bar's lane free at the right, which is as wide as the margin.
        grids.append({**grid, **(ASIDE if not page else {"margin-left": ASIDE["margin-left"]}), "id": f"grid{k}"})
        _patch(grids[-1], 1, "round", {"width": "79.5%", "margin-left": 0, "scroll": "none"})
        for shown in [grids[-1], *(head["children"][k : k + 1] if header == "title" else [])] if len(nodes) > 1 else []:
            for n, (shape, end) in enumerate(ends.items()):  # a design page is hidden while another one is shown
                before = [f"{specs.SHOWN} < {end[k]}"] if k else []
                after = [f"{specs.SHOWN} >= {end[k + 1]}"] if k + 1 < len(nodes) else []
                _patch(shown, n, shape, {"hidden": calc(" || ".join(before + after))})
    foot = {"type": "row", "id": "dots", "align": "center", **(_dots(most) if most > 1 else {})}
    kids = [head, *grids, foot]
    kids = [{**k, **ASIDE, "width": "fill", "height": BANDS[k["id"]]} if k["id"] in BANDS else k for k in kids]
    if head.get("children"):
        kids = [{**k, "when": CLEAR[k["id"]]} if k["id"] in CLEAR else k for k in kids]
    else:
        kids[0]["height"] = f"{BARE:g}mm"
    tiles = [t for _, ts in screens for t in ts]
    used = {t.node["type"] for t in tiles}
    doc: dict[str, Any] = {
        "lumilang": 1,
        "id": old.get("id") or f"ha_{specs._slug(spec.get('title') or titles[0])}",
        "classes": {
            **WHILE_CLASSES,
            "title": {"font": "title", "color": "fg"},
            **(PAGE_DOTS if most > 1 else {}),
            **(CHART_CLASSES if used.intersection(CHART_COMPONENTS) else {}),
            **(CARD_WEAR[True] if any(str(u).startswith("card_") for u in used) else {}),
            **(SEG_CLASSES if "clock_large" in used else {}),
        },
        "root": {"type": "col", "width": "fill", "height": "fill", "align": "center", "gap": 0}
        | {"style": {"background-color": "bg"}, "children": kids},
    }
    if own := waited(pictured({k: v for k, v in COMPONENTS.items() if k in used}, [t.node for t in tiles])):
        doc["components"] = own
    if most > 1:
        doc["on"] = {"swipe": {"left": specs._turn(1, LAST), "right": specs._turn(-1, LAST)}}
    if header == "status" or used & {"clock", "clock_large"}:
        doc["globals"] = dict(CLOCK_GLOBALS)
    doc = as_mdi(marked(doc, ctx.texts["decimal"]))
    made, target = doc.get("components") or {}, ctx.texts.get("target") or specs.TEXTS["target"]
    doc["components"] = _larger(
        {k: _apart(v, target if k == "climate" else "") if k in SPLIT else v for k, v in made.items()}
    )
    _keep_components(doc, old, kept)
    if layers := list(_layers(tiles)):
        doc["layers"] = as_mdi({"layers": layers})["layers"]
    said = json.dumps([doc["root"], doc.get("components"), doc.get("layers")])
    classes = {
        **doc["classes"],
        "status": {"font": "body", "color": "fg"},
        "count": TILE_CLASSES["big"],
        "line": {"height": 20},
    }
    classes |= {"unit": {**TILE_CLASSES["big"], "width": "fill"}, "reading": {"gap": "1mm"}}
    large = [arrange(size, "large") for size in sizes]
    few = all(p.lines <= 2 for _, places in large for p in places)
    for shape in ("large", "huge"):
        for k, more in _larger_classes(shape, few).items():
            if k in classes:
                classes[k] = {**classes[k], "when": {**classes[k].get("when", {}), shape: more}}
    for k in ("chip", "feature"):  # two keys and the number between them
        classes[k]["when"] |= {"round": {"width": "7mm", "height": "7mm"}}
    classes["tile"] = {**classes["tile"], "when": {**classes["tile"].get("when", {}), "round": {"padding": "2.1mm"}}}
    classes |= {k: {**classes[k], "border-radius": "12mm"} for k in ("chip", "feature")}  # round at either size
    classes["feature"] |= dict.fromkeys(("width", "height"), ROW_KEY)  # whole in a line of one row
    if any(columns == SHAPES["large"][0] for columns, _ in large):  # a long word would be broken in two
        del classes["name"]["when"]["large"]
    classes |= {k: v for k, v in (old.get("classes") or {}).items() if k not in classes}
    doc["classes"] = {k: v for k, v in classes.items() if f'"{k}"' in said or f"'{k}'" in said}  # a panel holds each
    if len(tiles) == 1 and (ground := _ground(tiles[0], header)):
        doc["root"]["style"] = {**doc["root"]["style"], **ground}
    return doc


def _head(header: str, titles: list[str | None]) -> dict[str, Any]:
    """The band over the tiles: the panel's time, the page's title (each page's, shown with it), or nothing."""
    # @req HA-50
    band: dict[str, Any] = {"type": "row", "id": "head", "align": "center"}
    if header == "status":
        return band | {"children": [specs.STATUS]}
    if header == "title":
        line = {"type": "label", "class": "status", "width": "fill", "max-lines": 1}
        return band | {"children": [line | {"text": t or ""} for t in titles]}
    return band


def _ground(tile: Tile, header: str) -> dict[str, Any] | None:
    """The colour of a screen that is one drawing: it reaches the edge, not ending in a black frame.  @req HA-270"""
    drawing = (tile.node.get("children") or [{}])[0]
    look = drawing.get("style") or {}
    colour = look.get("background-color")
    whole = drawing.get("height") == "fill" and isinstance(colour, str) and not any(f in look for f in specs.FRAME)
    return {"background-color": colour} if whole and header == "none" else None


def _dots(most: int) -> dict[str, Any]:
    """A dot for each page this size class has, lit at the page shown; past MAX_DOTS a count. They only show where the
    screen is: a swipe turns the page. A dot to tap would be a 6.5 mm target, in a band that would then take a row."""
    shown, many = specs.SHOWN, f" || {LAST} >= {specs.MAX_DOTS}" if most > specs.MAX_DOTS else ""
    kids: list[dict[str, Any]] = [
        {"type": "box", "class": pick_value(f"{shown} == {k}", "page_dot_on", "page_dot")}
        | {"hidden": calc(f"{LAST} < {max(k, 1)}{many}")}
        for k in range(min(most, specs.MAX_DOTS))
    ]
    if many:
        text = f"{{{shown} + 1}} / {{{LAST} + 1}}"
        kids.append({"type": "label", "class": "state", "text": text, "hidden": calc(f"{LAST} < {specs.MAX_DOTS}")})
    return {"justify": "center", "gap": "1.5mm", "children": kids}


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
    if "document" in spec or "area" in spec or not saved:
        return spec
    if "document" not in saved:
        return {**spec, **{k: True for k in ("grouped",) if k in specs.SPEC_SCHEMA(saved)}}
    own = {k: saved[k] for k in KEPT if k in saved}
    asked = [(p.get("title"), p["tiles"]) for p in specs._pages(spec)]
    same = asked == [(p.get("title"), p["tiles"]) for p in pages(saved)]
    if same and "" in by_hand(saved) and all(spec.get(k) == saved.get(k) for k in ("header", "empty")):
        return {k: v for k, v in spec.items() if k not in ("pages", "tiles", "title")} | own  # as the person made it
    return {**spec, **own}


async def async_settled(
    hass: HomeAssistant, spec: dict[str, Any], before: dict[str, Any] | None = None
) -> dict[str, Any]:
    """`spec` as it is saved: its tiles in its document (`before`, the saved one, where it has none of its own); a
    room's own screen is made when it is shown. Raises vol.Invalid where the document cannot be made."""
    if "area" in spec:
        return {k: v for k, v in spec.items() if k not in KEPT}
    spec = beside(spec, before)
    if "document" in spec and not spec.keys() & {"pages", "tiles"} and "" in by_hand(spec):
        return spec  # changed by hand around its tiles: none of it is made again
    try:
        return settle(specs.SPEC_SCHEMA(spec), await specs.async_context(hass, spec))
    except specs.SpecError as err:
        raise vol.Invalid(str(err)) from err


async def async_lost(hass: HomeAssistant, spec: dict[str, Any]) -> list[str]:
    """What a person changed by hand that saving `spec` leaves out, as `settle` names it."""
    lost: list[str] = []
    if "document" in spec:
        settle(specs.SPEC_SCHEMA(spec), await specs.async_context(hass, spec), lost=lost)
    return lost


async def async_read(hass: HomeAssistant, spec: dict[str, Any]) -> dict[str, Any]:
    """Marks a document from a file by what its settings make here, for its own marks are the file's word, and gives
    it with only the actions it has beyond that, for the person to be asked about."""
    plain = {k: v for k, v in spec.items() if k not in (*OWN, "frame")} | {"pages": pages(spec)}
    made = await async_settled(hass, plain)
    grids = [{k.get("id") for k in g["children"]} for g in _grids(spec["document"])]
    more = dict(spec["parts"])  # one on no page too, whole
    for (tid, part), mine in zip(
        [(t, p) for here in grids for t, p in spec["parts"].items() if t in here], made["parts"].values(), strict=True
    ):
        part |= {"mark": mine["mark"], "facts": mine["facts"]}
        ours = _renamed(mine["actions"], dict.fromkeys(made["parts"], tid))
        extra = {verb: steps for verb, steps in part["actions"].items() if steps != ours.get(verb)}
        more[tid] = {**part, "actions": extra}
    spec["frame"] = made["frame"]
    return {**spec, "parts": more}


def calls(steps: Any) -> set[str]:
    return set(re.findall(r'"(?:action|service)": "([^"]+)"', json.dumps(steps)))


def resolved(document: dict[str, Any], display: Display, places: dict[str, Any] | None = None) -> dict[str, Any]:
    """The document with this screen's own places in it: where LumiLang has no class for it, and for the editor, which
    marks the tiles."""
    shape = size_class(*display.mm, display.shape)
    beside = (places or {}).get(shape, {})

    def own(v: Any, at: str) -> Any:
        if isinstance(v, list):
            return [own(x, f"{at}/{n}") for n, x in enumerate(v)]
        if not isinstance(v, dict):
            return v
        when = v.get("when") if isinstance(v.get("when"), dict) else {}
        out = {k: own(x, f"{at}/{k}") for k, x in v.items() if k != "when" or not when}
        rest = {k: x for k, x in when.items() if k not in SHAPES}
        out |= when.get(shape, {}) | beside.get(at, {})
        if out.get("type") in ("row", "col") and v.get("type") != out["type"]:  # a component's: only `when` changes it
            turned = {k: out.pop(k) for k in ("type", "align", "justify") if k in out}
            rest |= dict.fromkeys(("landscape", "portrait"), turned)
            out["type"] = v["type"]
        return out | ({"when": rest} if rest else {})

    return own(document, "")


def _joined(document: dict[str, Any] | None, places: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """The document with what stands beside it back in it, as it was made."""
    document = deepcopy(document)
    for shape, own in places.items():
        for at, more in own.items():
            node: Any = document
            for k in at.split("/")[1:]:
                node = node[int(k) if isinstance(node, list) else k]
            node.setdefault("when", {})[shape] = more
    return document


def _beside(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Takes what LumiLang has no size class for out of the document: by class, and by its path there."""
    out: dict[str, dict[str, Any]] = {shape: {} for shape in ROOMY}

    def take(v: Any, at: str) -> None:
        for k, x in v.items() if isinstance(v, dict) else enumerate(v) if isinstance(v, list) else ():
            take(x, f"{at}/{k}")
        if isinstance(v, dict) and isinstance(when := v.get("when"), dict):
            for shape in ROOMY & when.keys():
                out[shape][at] = when.pop(shape)
            if not when:
                del v["when"]

    take(document, "")
    return out


def _too_big(tile: dict[str, Any], display: Display, header: str | None) -> dict[str, str]:
    """Whether a drawing is taller than this screen, so it is swiped there, or else bigger than it."""  # @req HA-171
    if tile.get("tile") != "lumilang" or display.card:
        return {}
    w, h = specs.drawn_size(tile["node"], display.dpi)
    wide, high = (mm * display.dpi / 25.4 for mm in room(display, header))
    if h > high and display.touch:
        return {"too_big": "scroll"}
    return {"too_big": "cut"} if h > high or w > wide else {}


def show(
    spec: dict[str, Any], display: Display, ctx: specs.Context, page: int, design_page: int | None
) -> dict[str, Any]:
    """The saved document as a screen, as `compile_spec` answers; the caller puts the look's colours in."""
    lost: list[str] = []
    if "document" not in spec or "pages" in spec or "tiles" in spec or display.card:  # as it would be saved
        spec = settle(spec, ctx, display.mm[0] if display.card else 0, lost)
    document, parts = spec["document"], spec["parts"]
    shape = size_class(*display.mm, display.shape)
    nodes = [g["children"] if "columns" in g else [] for g in _grids(document)]
    sizes = [
        [(p["span"], p["rows"], p["low"] or p["rows"]) if (p := parts.get(k.get("id"))) else (1, 0, 0) for k in page]
        for page in nodes
    ]
    begin = starts(sizes, shape)
    n = begin.pop()
    if design_page is not None:
        page = begin[max(0, min(design_page, len(begin) - 1))]
    page = max(0, min(page, n - 1))
    wide, high = display.mm
    if shape != ("portrait" if high > wide else "wide" if wide > 100 else "regular" if high >= 42 else "compact"):
        document = resolved(document, display, spec["places"])  # the panel would take the places of its own class
    if n > 1 and STATE_STAMP_CAP in display.caps:
        document = {**document, "shared": [specs.PAGE_KEY]}
    state = {specs.PAGE_KEY: page, LAST: n - 1} if PAGED in json.dumps(document) else {}
    out: dict[str, Any] = {"bindings": {}, "actions": {}, "state": state, "tiles": {}}
    for tid, part in parts.items():
        for key in ("bindings", "actions", "state"):
            out[key] |= part[key]
        if "entity" in part["tile"]:
            out["tiles"][tid] = part["tile"]["entity"]
    if not display.touch:  # nothing to press: its pages turn by themselves
        document = specs._still({k: v for k, v in document.items() if k != "layers"})
        out["actions"] = {}
        read = state_keys(document)  # no link to a picture that nothing opens
        out["bindings"] = {k: v for k, v in out["bindings"].items() if k in read}
        out["state"] = {k: v for k, v in out["state"].items() if k in read}
        out |= {"rotate": specs.ROTATE_S} if n > 1 else {}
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
                entry = {"index": index[tid], "span": place.span, "rows": place.rows}
                entry |= {"size": parts[tid]["size"]} | _too_big(parts[tid]["tile"], display, spec.get("header"))
                placed[first + place.page].append(entry)
    return out | {
        "document": document,
        "nodes": sorted((k for p in nodes for k in p if k.get("id") in index), key=lambda k: index[k["id"]]),
        "pages": n,
        "page": page,
        "starts": begin,
        "titles": titles,
        "page_names": specs.page_names([titles[k] for k in begin], ctx.texts.get("page") or specs.TEXTS["page"]),
        "placed": placed,
        "columns": columns,
        "shape": shape,
        "ids": list(parts),
        "lost": lost,
        **({"local": True} if n > 1 else {}),
    }


def one_page(screen: dict[str, Any], display: Display) -> dict[str, Any]:
    """The screen as it is where the panel can hold every page; else the document with the page shown alone, and Home
    Assistant sends the next one when it is asked for: nothing in it is laid out or worded anew."""  # @req HA-13
    most, document, n = TREE_VALUES[display.nodes > 100], screen["document"], screen["page"]
    if screen["pages"] < 2 or specs._values(document) <= most:
        return screen
    document = deepcopy(resolved(document, display))
    here = {screen["ids"][t["index"]] for t in screen["placed"][n]}
    gone = set(screen["ids"]) - here
    on = f"grid{sum(first <= n for first in screen['starts']) - 1}"
    document["root"]["children"] = [
        k for k in document["root"]["children"] if k.get("id") == on or k not in _grids(document)
    ]
    for grid in _grids(document):
        grid["children"] = [k for k in grid["children"] if k.get("id") not in gone]
    for layer in document.pop("layers", []):
        kids = layer["root"]["children"]
        layer["root"]["children"] = left = [k for k in kids if re.split(r"(?<=\d)\D", str(k.get("id")))[0] not in gone]
        if left:
            shut = {} if left == kids else {"hidden": calc(" && ".join(f"({k['hidden'][1:-1]})" for k in left))}
            document.setdefault("layers", []).append(layer | shut)
    document.pop("shared", None)
    if swipe := document.get("on", {}).get("swipe"):
        turns = zip(("left", "right"), specs.PAGE_VERBS, strict=False)
        swipe |= {way: {"emit": verb} for way, verb in turns if swipe.get(way, {}).get("emit") == specs.PAGE_VERBS[2]}
    for part in ("components", "components", "classes"):  # a component may hold another
        said = json.dumps([document["root"], document.get("layers"), list(document.get("components", {}).values())])
        document[part] = {k: v for k, v in document.get(part, {}).items() if f'"{k}"' in said or f"'{k}'" in said}
    mine = {key: {k: v for k, v in screen[key].items() if k.split(".")[0] not in gone} for key in ("bindings", "state")}
    return {k: v for k, v in screen.items() if k != "local"} | mine | {"document": document}
