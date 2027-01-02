"""A design saved as one LumiLang document (the layout `flow`): what is saved is what the editor changes and what every
touch panel gets. Beside it `parts` holds each tile's bindings, actions and state, and the choices it was made from;
`screens` says which of the document's pages are one page of the design.

`settle` makes the tiles: once, when one is added, its choices change or its device does. A tile a person changed by
hand is never made again. `show` only fills in the colours and icons of the panel. Where a tile stands, and on which
page, is in the document once for each of LumiLang's size classes; the panel takes its own."""  # @req HA-311

from __future__ import annotations

from collections.abc import Iterable, Iterator
from copy import deepcopy
from dataclasses import dataclass, replace
import hashlib
from itertools import count
import json
import math
import re
from typing import Any

from homeassistant.core import HomeAssistant
import voluptuous as vol

from . import icons, spec as specs
from .display import Display
from .lumilang import state_keys
from .stamps import STATE_STAMP_CAP
from .tiles import (
    CARD_WEAR,
    CHART_CLASSES,
    CHART_COMPONENTS,
    CHIP_MM,
    CLOCK_GLOBALS,
    COMPONENTS,
    KEYS,
    ROW_KEY,
    ROWS,
    SEG_CLASSES,
    TILE_PAD_MM,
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
KEPT = (*OWN, "grouped", "frame", "language")  # all: whether groups have headings, the mark around the tiles, its words
MOST_VALUES = 5_100  # a document's, parsed: what a C3 and a 3.5" board without extra memory hold (HA-311.md)
# The grid of a page by size class: its columns and rows, as many as the screen has room for. LumiLang's own classes
# first, which a node names in its `when`; what differs on another stands beside the document.
SHAPES = {"compact": (1, 2), "regular": (2, 3), "wide": (3, 4), "portrait": (1, 4)}
DESK = ((6, 11), (6, 13), (6, 16))  # a browser window's: its rows stay low, and its header is large
ROOMY = {
    f"{c}x{r}": (c, r)
    for c, r in (
        (1, 1),
        (1, 3),
        (1, 6),
        (1, 7),
        (2, 1),
        (2, 2),
        (2, 4),
        (2, 10),
        (3, 11),
        (3, 15),
        (4, 5),
        (4, 6),
        (4, 7),
        (4, 13),
        (5, 8),
        (5, 10),
        (6, 4),
        (6, 8),
        (6, 9),
        *DESK,
    )
}
ROOMY |= {"round": (1, 1), "tiny": (1, 1)}  # a tile a page: inside a circle, and with no room for the bands
SHAPES |= ROOMY
COLUMN_MM, ROW_MM, GAP_MM = 34, 12.0, 2.0  # a 3.5" or 7" screen's column, and a row
CARD_PAD = 1.0  # mm: a dashboard card's edge is no glass edge, so nothing swipes in from it  @req HA-110
CARD_ROW = (
    CHIP_MM + 2 * TILE_PAD_MM + 0.4
)  # mm: a card's row holds a tile's icon, as high as its two lines, and its edge
CARD_GAP = 0.8  # mm between a card's rows, so that as many fit as Home Assistant counts in its height
READS = 8  # the most state keys LumiLang reads in one value; past it a layer's `hidden` would say that it is open
# What a panel's parsed document may hold of a design's pages: on one of few nodes (no extra memory) about a page of a
# design, so that its settings and an update still have room beside it (HA-311.md, "measured").
TREE_VALUES = {True: 1_600, False: 550}
CARD = "card "  # before the name of a dashboard card's class
PLACE = ("at", "width", "height", "hidden", "when")  # a tile's keys that are its place


PAGED = "floor(page)"  # in a document that pages on some size class
LAST = "last"  # the state key with the number of the last page, which differs by size class
ASIDE = {"margin-left": "2.5mm", "margin-right": "2.5mm"}  # clear of the edge a swipe starts at
BANDS = {"head": "4.5mm", "dots": "3.5mm"}
DESK_HEAD = 2.5  # mm: how much higher the header of a browser window is
BARE = 2.5  # the edge over the tiles where the header is nothing


def _bands(card: Display, header: str | None) -> dict[str, float]:
    """The mm over and under a dashboard card's tiles: its header and its dots where it has them, else its edge."""
    return {"head": CARD_PAD if header == "none" else 5.6, "dots": CARD_PAD if card.card == "one" else 4.8}


PAGE_DOTS = {
    "page_dot": {"background-color": "surface-3", "border-radius": "0.75mm", "width": "1.5mm", "height": "1.5mm"},
    "page_dot_on": {"background-color": "fg", "border-radius": "0.75mm", "width": "1.5mm", "height": "1.5mm"},
    "page_dot_far": {"background-color": "surface-3", "border-radius": "0.45mm", "width": "0.9mm", "height": "0.9mm"},
}
# On a round glass both bands are low and what they say stands at their inner edge, where the circle is wider; the
# tile between them has no frame, for a box that fills the circle would lose its corners.  @req HA-99
ROUND_BAND, ROUND_WIDE = 12.5, 84  # % of the glass
CLEAR = {
    "head": {"round": {"height": f"{ROUND_BAND}%", "justify": "center", "align": "end"}, "tiny": {"hidden": True}},
    "dots": {"round": {"type": "box", "height": f"{ROUND_BAND}%"}, "tiny": {"hidden": True}},
}
# What the tiles are made for, whatever the screen: touch, and what a panel needs to draw the document.
CAPS = frozenset({"mdi", "tint_state", WHILE_CAP})
UNDER = {*KEYS.values()} - {"clock_large_key"}  # the keys under a bedside page's clock
MADE_ON = Display(800, 480, 160, nodes=32767, caps=CAPS)


def _grid(shape: str) -> tuple[int, int]:
    """A class's columns and rows: a dashboard card's are its name."""
    columns, rows = SHAPES.get(shape) or map(int, shape.removeprefix(CARD).split("x"))
    return columns, rows


def _row(shape: str) -> tuple[float, float]:
    """The mm a class's row is high, and the gap under it."""
    return (CARD_ROW, CARD_GAP) if shape.startswith(CARD) else (ROW_MM, GAP_MM)


def header_of(spec: dict[str, Any]) -> str:
    """What stands over the tiles: nothing where every page is a large clock over its keys, whatever is chosen."""
    pages = spec.get("pages") or spec.get("screens") or []  # @req HA-47
    return "none" if pages and all(p.get("keys") for p in pages) else spec.get("header") or specs.HEADERS[0]


def size_class(display: Display, header: str | None = None) -> str:
    """The class of a screen: the grid with the most columns it has room for, then the most rows. A dashboard card
    has one of its own: its rows are as low as Home Assistant's, but never so low that a tile's icon and texts are
    cut."""  # @req HA-50 @req HA-110
    wide, high = display.mm
    if display.card:
        room = high - sum(_bands(display, header).values())
        rows = min((display.h + 16) // 64, int((room + CARD_GAP) // (CARD_ROW + CARD_GAP)))
        return f"{CARD}{1 + (wide >= 50)}x{max(1, rows)}"
    if display.shape == "round":
        return "round"
    line = 381 / display.dpi + 1.5  # mm: a line of text over the tiles, and the dots under them as high
    columns, rows = int((wide - 3) // 34), int((high - 2 * max(line, 2.5) + GAP_MM) // (ROW_MM + GAP_MM))
    if high < 20:
        return "tiny"
    fits = {k: (c, r) for k, (c, r) in SHAPES.items() if c <= max(1, columns) and r <= max(1, rows)}
    return max(fits, key=lambda k: fits[k])


def room(display: Display, header: str | None = None) -> tuple[float, float]:
    """The mm a page has on a screen, between the edges and the two bands."""
    wide, high = display.mm
    bands = BARE + 3.5 if header == "none" else 8.0
    if display.card:
        return (wide - 2 * CARD_PAD, high - sum(_bands(display, header).values()))
    if display.shape == "round":
        return ((wide - 2) * 0.7, (high - 2) * 0.7)  # the square inside the circle, clear of its edge
    desk = DESK_HEAD if header != "none" and _grid(size_class(display, header)) in DESK else 0
    return (wide - 5.0, high - bands - 0.5 - desk)


GONE = -1  # the page of a heading that a screen has no room for


@dataclass
class Place:
    """Where one size class shows a tile: its page of the design's page, and its cells there, in units of a row (of half
    a row where the page has headings)."""

    page: int
    col: int
    row: int
    span: int
    rows: int
    cols: int  # the columns and rows its page is divided into
    of: int
    low: int  # 1: its slider or keys beside its name; -1: one key, its icon over its name
    seat: tuple[int, int]  # its own columns and rows, before it grew on a filled page


def arrange(
    sizes: list[tuple[int, int, int]],
    shape: str,
    cells: list[Any] | None = None,
    fill: bool | str = False,
    keys: bool = False,
    form: str | None = None,
) -> list[Place]:
    """The places of a design page's tiles on one size class, from each tile's columns, rows (none: a heading) and
    the rows two columns hold it in. A tile with a cell of its own keeps it where that is free; each other one takes
    the first free cells in reading order, so none is on a later page while an earlier one has room. `fill`: a page
    is divided into the rows its tiles take, and where there are more than two columns, into as many as give the tiles
    the best shape ("columns": none fewer, as up to 0.4.12); each tile grows right, then down, over the cells left free.
    `keys`: up to three tiles of 1x1 in a row under the large one. `form`: the first tile across the page ("wide") or as
    high as it ("tall"), one column ("list"), or a tile a page ("one"); then no tile has a cell of its own, and
    one goes to an earlier page than a tile before it only where that saves a page, in a list never."""
    # @req HA-50 @req HA-47
    most, lines = _grid(shape)
    if not all(rows for _, rows, _ in sizes):
        form = None  # a page of groups keeps its headings
    if form == "one" and lines > 1:  # there is room for its controls under its name
        sizes = [(span, rows, 0) for span, rows, _ in sizes]
    if form in ("list", "one"):
        most, lines = 1, 1 if form == "one" else lines
    rest = most  # the columns beside a tall tile
    if form == "wide" and most > 1 and sizes:
        sizes = [(most, sizes[0][1], 0), *sizes[1:]]
    elif form == "tall" and most > 1 and sizes:
        rest = most - most // 2
        sizes = [
            (most // 2, lines, 0),
            *((min(span, rest) if rows else span, rows, low) for span, rows, low in sizes[1:]),
        ]
    if keys := keys and (most * lines > 1 or shape == "round"):
        small = sum(size == (1, 1, 0) for size in sizes)
        most, lines, fill = max(1, min(3, small)), 5, True
        sizes = [(1, 2, 0) if size == (1, 1, 0) else (3, 3, 0) for size in sizes]
    headed = lines > 2 and not all(rows for _, rows, _ in sizes)  # two rows are for two tiles, not for a heading
    unit = 2 if headed else 1
    lines *= unit
    own = {i: tuple(cell) for i, cell in enumerate(cells or []) if cell and not form and most * lines > 1}

    def tall(i: int) -> tuple[int, bool]:
        _, rows, low = sizes[i]
        beside = low > 0 and (rest == 2 or lines == unit)
        return min((low if beside else rows) * unit, lines - headed) or 1, beside

    def seat(
        ids: Iterable[int], columns: int, own: dict[int, Any], ordered: bool = False
    ) -> tuple[dict[int, Place], set[Any]]:
        taken: set[tuple[int, int, int]] = set()
        out: dict[int, Place] = {}

        def take(i: int, page: int, col: int, row: int) -> bool:
            (span, rows, low), (high, beside) = sizes[i], tall(i)
            wide = min(span, columns) if rows else columns
            p = Place(page, col, row, wide, high, columns, lines, 1 if beside else min(low, 0), (wide, high))
            if col + p.span > columns or row + p.rows > lines or _held(p) & taken:
                return False
            taken.update(_held(p))
            out[i] = p
            return True

        for i, cell in own.items():
            take(i, 0, *cell)
        first = (0, 0)  # the page and row under the last heading
        for i in (i for i in ids if i not in out):
            if not sizes[i][1] and not headed:
                out[i] = Place(GONE, 0, 0, 1, 1, columns, lines, 0, (1, 1))
                continue
            if not sizes[i][1]:  # a heading stands under all before it, with room for its first tile below
                page = max((p for p, *_ in taken), default=0)
                row = max((r + 1 for p, _, r in taken if p == page), default=0)
                first = (page, row) if row + 1 + tall(i + 1)[0] <= lines else (page + 1, 0)
            free = ((p, c, r) for p in count(first[0]) for r in range(lines) for c in range(columns) if (p, r) >= first)
            next(at for at in free if take(i, *at))
            first = (out[i].page, 0) if ordered else first
        return out, taken

    out, taken = seat(range(len(sizes)), most, own, form == "list")
    if form in ("wide", "tall"):
        in_order = seat(range(len(sizes)), most, own, True)
        if max((p.page for p in in_order[0].values()), default=0) == max((p.page for p in out.values()), default=0):
            out, taken = in_order
    best_shape = most > 2 and fill != "columns" and not headed and not keys
    for page in sorted({p.page for p in out.values()} - {GONE}) if fill else ():
        here = {i: p for i, p in out.items() if p.page == page}
        _grow(here, taken)
        best = _shapely(here, shape)
        kept = (
            {i: cell for i, cell in own.items() if i in here and (here[i].col, here[i].row) == cell}
            if page == 0
            else {}
        )
        for columns in range(most - 1, 0, -1) if best_shape else ():
            tried, cells_taken = seat(sorted(here), columns, kept)
            if all(p.page == 0 for p in tried.values()) and all(
                (tried[i].col, tried[i].row) == cell for i, cell in kept.items()
            ):
                _grow(tried, cells_taken)
                if (score := _shapely(tried, shape)) < best:
                    best = score
                    out |= {i: replace(p, page=page) for i, p in tried.items()}
    return [out[i] for i in range(len(sizes))]


def _held(p: Place) -> set[tuple[int, int, int]]:
    return {(p.page, p.col + x, p.row + y) for x in range(p.span) for y in range(p.rows)}


def _grow(page: dict[int, Place], taken: set[tuple[int, int, int]]) -> None:
    """Each tile of a page over the cells left free, and the page divided into the rows they take."""
    last = max(p.row + p.rows for p in page.values())
    for p in sorted(page.values(), key=lambda p: (p.row, p.col)):
        while p.col + p.span < p.cols and not taken & (new := _held(replace(p, col=p.col + p.span, span=1))):
            taken |= new
            p.span += 1
        while p.row + p.rows < last and not taken & (new := _held(replace(p, row=p.row + p.rows, rows=1))):
            taken |= new
            p.rows += 1
        p.of = last


def _shapely(page: dict[int, Place], shape: str) -> float:
    """How far a page's tiles are from twice as wide as high, the shape their texts and controls fill best."""
    (columns, rows), (row, gap) = _grid(shape), _row(shape)
    wide, high = columns * (COLUMN_MM + GAP_MM), rows * (row + gap)
    sides = [(p.span * wide / p.cols - GAP_MM, p.rows * high / p.of - gap) for p in page.values()]
    return round(sum(abs(math.log(w / h / 2)) for w, h in sides), 6)


def _box(p: Place, shape: str) -> dict[str, Any]:
    """A place in % of its page, as if its class's columns were COLUMN_MM wide and its rows ROW_MM high."""
    (columns, rows), (row, gap) = _grid(shape), _row(shape)
    wide, high = columns * (COLUMN_MM + GAP_MM) - GAP_MM, rows * (row + gap) - gap
    column, row = (wide + GAP_MM) / p.cols, (high + gap) / p.of
    w, h = p.span * column - GAP_MM, p.rows * row - gap
    # The outer columns and rows end inside the page, however their pixels round: else the edge of a tile is cut.
    edge = 0.1 if p.rows < p.of else 0
    left, top = p.col * column + (0 if p.col else 0.2), p.row * row + (0 if p.row else edge)
    w -= (0 if p.col else 0.2) + (0.3 if p.col + p.span == p.cols else 0)
    h -= edge if p.row == 0 or p.row + p.rows == p.of else 0
    at = [round(100 * (left + w / 2) / wide, 2), round(100 * (top + h / 2) / high, 2)]
    return {"at": at, "width": f"{100 * w / wide:.2f}%", "height": f"{100 * h / high:.2f}%"}


class Cell:
    """The room every tile is made for: one column, or two (a small screen's whole width)."""

    columns, rows, row_mm, column_mm, wide_mm, whole, room_mm = 3, 99, ROW_MM, 33.0, 45.0, False, 0.0

    def width(self, span: int) -> float:
        return self.wide_mm if span > 1 else self.column_mm

    def tall(self, rows: int) -> float:
        return rows * (ROW_MM + GAP_MM) - GAP_MM


class Whole(Cell):
    """The room of a design's only tile, where it fills its page: all of it, down to a 2.4" screen's."""

    columns, rows, column_mm, whole, room_mm = 1, 1, 50.0, True, 31.0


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
    node = {k: v for k, v in node.items() if k not in PLACE}
    if part["span"] > 1:
        node["span"] = part["span"]
    return Tile(
        node, part["bindings"], part["actions"], part["rows"], sheets, part["state"], size=part["size"], low=part["low"]
    )


def _sheet(child: dict[str, Any]) -> dict[str, Any]:
    root = {k: v for k, v in child.items() if k not in ("id", "hidden")}
    return {"id": child["id"], "hidden": child["hidden"], "root": root}


def _drawn(part: dict[str, Any]) -> bool:
    return part["tile"].get("tile") == "lumilang"


def _renamed(tile: Tile, new: str, drawn: bool) -> list[Any]:
    """A tile's node, sheets, bindings, actions and state under the name of another place. Only its own ids and keys
    change: never a name, a text, an entity or a template of a person, and of a drawing nothing but the tile's id."""
    tid, parts = tile.node["id"], [tile.node, tile.layers, tile.bindings, tile.actions, tile.state]
    if drawn:
        return [{**tile.node, "id": new}, *parts[1:]]
    key = re.compile(rf"(?<![\w.]){tid}(?=\.[a-z])")
    own = re.compile(rf"{tid}(?=$|[a-z_])")  # its id, its sheet's and those of what is in them

    def named(d: dict[str, Any]) -> dict[str, Any]:
        return {re.sub(rf"^{tid}(?=\.)", new, k): v for k, v in d.items()}

    def said(text: str) -> str:
        """In the expressions of a text, which stand in braces."""
        depth, out = 0, []
        for bit in re.split(r"([{}])", text):
            depth += (bit == "{") - (bit == "}")
            out.append(key.sub(new, bit) if depth > 0 else bit)
        return "".join(out)

    def walk(v: Any, field: str = "") -> Any:
        if isinstance(v, dict):
            return {k: walk(x, k) for k, x in named(v).items()}
        if isinstance(v, list):
            return [walk(x, field) for x in v]
        if not isinstance(v, str):
            return v
        if field in ("id", "from", "to") and own.match(v):
            return new + v[len(tid) :]
        if field not in ("name", "text", "label") and re.fullmatch(rf"{tid}\.[a-z]\w*", v):
            return new + v[len(tid) :]
        return said(v)

    return [walk(tile.node), walk(tile.layers), named(tile.bindings), _acts(tile.actions, tid, new), named(tile.state)]


def _acts(actions: dict[str, Any], tid: str, new: str) -> dict[str, Any]:
    """A tile's actions under another name: their verbs, and where a template reads the tile's own state."""

    def reads(v: Any) -> Any:
        if isinstance(v, dict):
            return {k: reads(x) for k, x in v.items()}
        if isinstance(v, list):
            return [reads(x) for x in v]
        return v.replace(f"state.get('{tid}.", f"state.get('{new}.") if isinstance(v, str) else v

    return {re.sub(rf"^{tid}(?=\.)", new, verb): reads(steps) for verb, steps in actions.items()}


def _mark(tile: Tile, part: dict[str, Any]) -> str:
    """What a tile is now, to see later whether a person changed it; its place and its entity left out, for they may
    change."""
    return _digest(_renamed(tile, "t", _drawn(part)), part["tile"].get("entity") or "\0")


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
    hand = {t for t, p in parts.items() if _mark(_taken(whole, t, p), p) != p["mark"]}
    return hand | ({""} if "frame" in spec and _frame(whole, parts) != spec["frame"] else set())


def remark(spec: dict[str, Any], hand: set[str]) -> None:
    """Marks a saved document anew after entities in it got other names; `hand` is what was changed by hand before."""
    whole, parts = _joined(spec["document"], spec["places"]) or {}, spec["parts"]
    for tid in parts.keys() - hand:
        parts[tid]["mark"] = _mark(_taken(whole, tid, parts[tid]), parts[tid])
    if "" not in hand:
        spec["frame"] = _frame(whole, parts)


def _but_place(tile: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in tile.items() if k != "at"}


def _facts(ctx: specs.Context, tile: dict[str, Any], titles: list[str | None]) -> Any:
    """What a tile's look takes from its device (or the page it opens); None while Home Assistant cannot say."""
    if "entity" not in tile:
        return titles[tile["page"] - 1 :][:1] if "page" in tile else []
    e = ctx.entities.get(tile["entity"])
    if e is None or e.state in (None, "unavailable", "unknown"):
        return None
    return [e.name, e.icon, e.device_class, e.made_for]


def settle(
    spec: dict[str, Any], ctx: specs.Context, card: Display | None = None, lost: list[str] | None = None
) -> dict[str, Any]:
    """`spec`, its `pages` now in its document: a tile it has is moved, a new one made, one no longer there dropped.
    `card`: a dashboard card, whose tiles open Home Assistant's own dialogs, so they are made for it. `lost`
    gets the name of each tile changed by hand that is not taken over, and "" for a change around the tiles."""
    old, left = _joined(spec.get("document"), spec.get("places") or {}), dict(spec.get("parts") or {})
    asked = specs._pages(spec)
    titles = [p.get("title") for p in asked]
    kept: dict[int, dict[str, Any]] = {}  # id(Tile) -> the part it was
    moved: dict[str, str] = {}  # a kept tile's id -> the one of its place now
    parts: dict[str, dict[str, Any]] = {}
    screens: list[tuple[dict[str, Any], list[Tile]]] = []
    hand = by_hand(spec) if old else set()
    spoken = spec.get("language", ctx.language) == ctx.language  # else its tiles are made again, in the language now
    shapes = [size_class(card, header_of(spec))] if card else list(SHAPES)
    (columns, lines), dpi = _grid(shapes[0]), (card or MADE_ON).dpi

    def make(tile: dict[str, Any], tid: str) -> Tile:
        cell = Whole() if alone else Cell()
        if card:  # as wide as it is there
            cell.wide_mm = card.mm[0] - 2 * CARD_PAD
            cell.rows, cell.column_mm = lines, (cell.wide_mm + GAP_MM) / columns - GAP_MM
        t = specs._tile(tile, tid, cell, ctx, titles, dpi, bool(card))
        if page.get("keys") and (t.size in (None, "1x1") or "clock" in t.node["type"]) and t.node["type"] in KEYS:
            t.node["type"] = KEYS[t.node["type"]]
        t.low = int(t.rows == 2 and t.size == "2x1" and t.node["type"] in ROWS and not card)
        kids = COMPONENTS.get(t.node["type"], {}).get("root", {}).get("children") or []
        if alone and (t.size == "1x1" or (t.rows == 1 and len(kids) == 2 and _headed(kids))):  # @req HA-46
            t.low = -1
        return t

    def part_of(tile: dict[str, Any]) -> str | None:
        """The part a tile already is: the first left that was made from the same choices."""
        return next((k for k, p in left.items() if _but_place(p["tile"]) == _but_place(tile)), None)

    for page in asked:
        tiles, fresh, titled = [], [], page.get("title")
        alone = not card and len(asked) == 1 and page.get("fill") and len(page["tiles"]) == 1
        for k, tile in enumerate(page["tiles"]):
            if tile.get("page", 0) > len(asked):
                raise specs.SpecError(f"a page tile shows page {tile['page']}; the design has {len(asked)}")
            if (facts := _facts(ctx, tile, titles)) is not None and alone:
                facts = [*facts, "alone"]  # one that is no longer so is made again
            elif facts is not None and page.get("keys"):
                facts = [*facts, "key"]
            tid = part_of(tile)
            part = left.pop(tid) if tid else None
            place = f"t{len(parts)}"
            if part and (tid in hand or (not card and (facts is None or (spoken and facts == part["facts"])))):
                tiles.append(deepcopy(_taken(old, tid, part)))
                kept[id(tiles[-1])] = part
                moved[tid] = place
            else:
                tiles.append(make(tile, place))
                fresh.append(k)
            parts[place] = {"tile": tile, "facts": part["facts"] if part and facts is None else facts}
        names, title = {}, titled
        if not card:
            names, title = specs._own_names(page["tiles"], tiles, ctx, title, header_of(spec))
        titles[len(screens)] = title
        for k in names.keys() & set(fresh):  # a name that would be cut is the device's own  @req HA-211
            tiles[k] = make({**page["tiles"][k], "name": names[k]}, tiles[k].node["id"])
        for k in fresh:
            span = specs._span(tiles[k])
            settle_camera(tiles[k], Cell().width(span), Cell().tall(tiles[k].rows), MADE_ON.mm, MADE_ON.dpi)
            if (goto := tiles[k].goto) is not None:
                to = {"device_id": "{{ device_id }}", "page": goto - 1}
                tiles[k].actions = {f"{tiles[k].node['id']}.tap": [{"action": f"{specs.DOMAIN}.page", "data": to}]}
        more = {k: v for k, v in (("title", title), *((k, page.get(k)) for k in ("fill", "keys", "form"))) if v}
        screens.append((more, tiles))
    every = [t for _, ts in screens for t in ts]
    for t in every:
        part = parts[moved.get(t.node["id"], "") if id(t) in kept else t.node["id"]]
        if "page" in part["tile"] and (named := titles[part["tile"]["page"] - 1]) and part["facts"] != [named]:
            part["facts"] = [named]  # the page got its title after this tile was made
            t.node |= {} if part["tile"].get("name") else {"name": named}
        if id(t) in kept:
            t.node, t.layers, t.bindings, t.actions, t.state = _renamed(t, moved[t.node["id"]], _drawn(part))
    if lost is not None:
        lost += [_named(left[k]["tile"], ctx) if k else k for k in sorted(hand - moved.keys())]
    specs._apart(every)
    document = _document(spec, screens, parts, ctx, old or {}, [t for t in every if id(t) in kept], shapes, card)
    for t in every:
        tid = t.node["id"]
        part = parts[tid]
        part |= {
            "bindings": t.bindings,
            "actions": t.actions,
            "state": t.state,
            "size": t.size or "1x1",
        }
        was = kept.get(id(t))
        part["mark"] = was["mark"] if was else _mark(_taken(document, tid, part), part)
    frame = _frame(document, parts)
    places = _beside(document)
    rest = {k: v for k, v in spec.items() if k not in ("tiles", "pages", *(() if "pages" in spec else ("title",)))}
    own = {"document": document, "parts": parts, "screens": [s for s, _ in screens], "places": places}
    return {**rest, **own, "frame": frame, **({"language": ctx.language} if ctx.language else {})}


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


def _arranged(
    nodes: list[list[dict[str, Any]]], screens: list[dict[str, Any]], parts: dict[str, dict[str, Any]], shape: str
) -> tuple[list[list[Place]], list[int]]:
    """Each design page's places on one size class, and the page it starts at there, with the number of pages last."""
    places, ends = [], [0]
    for page, screen in zip(nodes, screens, strict=True):
        own = [parts.get(k.get("id")) for k in page]
        sizes = [(p["span"], p["rows"], p["low"]) if p else (1, 0, 0) for p in own]
        cells = None if None in own else [p["tile"].get("at") for p in own if p]  # none where headings part the tiles
        fill, keys, form = (screen.get(k) for k in ("fill", "keys", "form"))
        places.append(arrange(sizes, shape, cells, fill or False, bool(keys), form))
        ends.append(ends[-1] + max((p.page + 1 for p in places[-1]), default=1))
    return places, ends


def _place(
    nodes: list[dict[str, Any]], places: list[Place], n: int, shape: str, first: int, paged: bool, drawn: set[str]
) -> None:
    """Puts each node of a design page where the `n`th size class shows it."""
    for node, place in zip(nodes, places, strict=True):
        off = specs._on_page(first + place.page) if paged else False
        at = _box(place, shape) | {"hidden": off if place.page != GONE else True}
        if shape == "round" and place.of > 1:  # a clock over its keys, the outer ones where the circle is wide
            x, y, width, height = (50, 34, 94, 56) if place.rows > 2 else (round(5 + 0.9 * at["at"][0], 2), 74, 28, 44)
            at |= {"at": [x, y], "width": f"{width}%", "height": f"{height}%"}
        if shape == "round" and node.get("id") in drawn:
            at |= {"width": "78%", "height": "87%"}  # `room`'s square
        if place.low > 0:
            at["type"] = "row"
        elif node.get("when", {}).get("regular", {}).get("type"):
            at["type"] = "col"
        if shape == "round" and seated(COMPONENTS.get(str(node.get("type")), {})):
            at.pop("type", None)  # `_round` says where its parts are
        elif place.low < 0 or (shape == "round" and node.get("class") != "state"):  # its icon over its name
            at |= {"type": "col", "align": "center", "justify": "center"}
        _patch(node, n, shape, at)


def _patch(node: dict[str, Any], n: int, shape: str, at: dict[str, Any]) -> None:
    """What a node is on the `n`th size class: its own keys for the first, else its `when`. A wide or an upright screen
    may be a regular one too, whose keys its own then undo."""
    if not n:
        node |= {k: v for k, v in at.items() if k != "type"}
        if "type" in at:  # written here it would take the component's name away
            node.setdefault("when", {})[shape] = {"type": at["type"]}
        return
    for was in (node, node.get("when", {}).get("regular", {})):
        if other := {k: v for k, v in at.items() if was.get(k) != v}:
            node.setdefault("when", {}).setdefault(shape, {}).update(other)


def _centred(component: dict[str, Any], page: bool) -> dict[str, Any]:
    """A tile of one row, alone on its `page`: its texts in the middle, its name large under its icon."""  # @req HA-46
    root = component["root"]
    for texts in root["children"] if page and root["type"] == "row" else []:
        if "class" in texts or texts["type"] != "col":
            continue
        for x in texts["children"]:
            large = {"class": "big"} if x.get("class") == "name" else {}
            if x["type"] == "label":
                x |= {"text-align": "center", **large}
    return component


def seated(component: dict[str, Any]) -> str:
    """How a tile sits in a circle (HA-99): "key", its icon large in the middle between its name and its state; "part",
    what it has beside them there, a line or a key; "control", its slider or keys there, its name and state over them
    and its icon below; else "", as it is but in the middle."""
    kids = component.get("root", {}).get("children") or []
    if _headed(kids):
        return {2: "key", 3: "part"}.get(len(kids), "")
    return "control" if len(kids) > 1 and _headed(kids[0].get("children") or []) and _controls(kids[1]) else ""


def _headed(kids: list[dict[str, Any]]) -> bool:
    """An icon, then a name over a state."""
    return (
        len(kids) > 1
        and "chip" in kids[0].get("class", ())
        and {k["type"] for k in kids[1].get("children", [])} == {"label"}
    )


def _controls(v: dict[str, Any]) -> list[dict[str, Any]]:
    return [k for k in (v, *(v.get("children") or [])) if k.get("class") in ("feature", "rail")]


def _round(component: dict[str, Any], under: bool) -> dict[str, Any]:
    """A component with its parts where a round glass has the most room for each. `under`: a key under a clock, which
    has room for its icon or its reading."""  # @req HA-99 @req HA-47
    how, kids = seated(component), component["root"].get("children") or []

    def on(node: dict[str, Any], **at: Any) -> None:
        node["when"] = {**node.get("when", {}), "round": {**node.get("when", {}).get("round", {}), **at}}

    if not how:
        for texts in (
            k for v in kids for k in (v, *(v.get("children") or [])) if k["type"] == "col" and "class" not in k
        ):
            for line in texts.get("children", []):
                if line["type"] in ("label", "row"):
                    on(line, **({"text-align": "center"} if line["type"] == "label" else {"justify": "center"}))
        return component
    on(component["root"], type="box", padding=0)
    if under:
        reads = kids[1]["children"][0].get("class") == "big"
        on(kids[reads], at=[50, 50], **({} if reads else {"width": "7.5mm", "height": "7.5mm"}))
        on(kids[not reads], hidden=True)
        return component
    chip, texts = (kids[0]["children"] if how == "control" else kids)[:2]
    lines = texts["children"]
    for line in lines:
        on(line, **{"text-align": "center"})
    if how == "key":
        on(texts, at=[50, 48.5], width="76%", height="95%", justify="space-between")
        on(chip, at=[50, 53], width="10.5mm", height="10.5mm")
        if lines[-1].get("class") != "big":  # no reading, which alone is large there
            on(lines[0], **{"class": "big"})
            on(lines[-1], **{"class": "big" if len(lines) < 2 else "status"})
            return component
    else:
        on(texts, at=[50, 50.5], width="76%", height="99%", justify="start", gap=0)
        on(lines[0], **{"max-lines": 1})
    on(lines[0], **{"class": "status"})
    if how == "part":
        on(chip, hidden=True)
        on(kids[2], at=[50, 64], **({"width": "83%", "height": "42%"} if kids[2]["type"] == "line" else {}))
    if how == "control":
        on(chip, at=[50, 81], width="9mm", height="9mm")
        if "mode" in component.get("params", {}):  # a thermostat's mode, a key that opens the choice of it
            mode = {"type": "label", "class": "name", "width": "fill", "text-align": "center", "max-lines": 1}
            on(chip, at=[50, 79], width="60%", children=[mode | {"text": {"param": "mode"}}], **{"class": "feature"})
            on(next(k for k in kids[1]["children"][1]["children"] if k.get("hidden")), hidden=False)
        on(kids[0], type="box", width="fill", height="fill", at=[50, 50])
        for more in kids[2:]:
            on(more, hidden=True)
        rails = [k for k in _controls(kids[1]) if k["class"] == "rail"]
        closer = {} if kids[1]["type"] == "box" else {"gap": 0}
        on(kids[1], at=[50, 41.5], **closer, **({"width": "83%"} if rails else {}))
        for part in kids[1]["children"] if rails and kids[1] is not rails[0] else []:
            if part is not rails[0]:  # what a slider is called, and a second one: the device's sheet has them
                on(part, hidden=True)
    return component


def _smaller(v: Any) -> Any:
    """A component on a tiny screen, which leaves out what it has no room for."""
    if isinstance(v, list):
        return [_smaller(x) for x in v]
    if not isinstance(v, dict):
        return v
    v = {k: _smaller(x) for k, x in v.items()}
    kids, row = v.get("children") or [], v.get("type") == "row"
    keys = row and any(k.get("class") == "feature" for k in kids)
    more = {"round": {"class": "open", "padding": "2.8mm", "gap": "1mm"}} if v.get("class") == "tile" else {}
    if (row and any(k.get("class") == "rail" for k in kids)) or keys or v.get("class") == "rail":
        more["tiny"] = {"hidden": True}
    if keys and any(k.get("type") == "spacer" for k in kids):
        v["gap"] = "0.5mm"
    return {**v, "when": {**v.get("when", {}), **more}} if more else v


def _document(
    spec: dict[str, Any],
    screens: list[tuple[dict[str, Any], list[Tile]]],
    parts: dict[str, dict[str, Any]],
    ctx: specs.Context,
    old: dict[str, Any],
    kept: list[Tile],
    shapes: list[str],
    card: Display | None,
) -> dict[str, Any]:
    """The document around the tiles: header, a grid a page, dots, swipes, and every sheet in one layer for each way
    they open (a panel takes few layers, and one sheet is open)."""
    header = header_of(spec)
    titles = [s.get("title") for s, _ in screens]
    for _, ts in screens:
        for t in ts:
            parts[t.node["id"]] |= {"rows": t.rows, "low": t.low, "span": specs._span(t)}
    nodes = [list(_groups(ts, parts, ctx.texts)) if spec.get("grouped") else [t.node for t in ts] for _, ts in screens]
    arranged = {shape: _arranged(nodes, [s for s, _ in screens], parts, shape) for shape in shapes}
    ends = {shape: end for shape, (_, end) in arranged.items()}
    most = max(e[-1] for e in ends.values())
    head = _head(header, titles)
    grids = []
    drawn = {tid for tid, p in parts.items() if p["tile"].get("tile") == "lumilang"}
    for k, page in enumerate(nodes):
        if page:
            for n, (shape, (places, end)) in enumerate(arranged.items()):
                _place(page, places[k], n, shape, end[k], end[-1] > 1, drawn)
            for node in page:
                node.pop("span", None)
            grid = {"type": "box", "width": "fill", "height": "fill", "children": page}
        else:
            note = {"type": "label", "class": "state", "width": "fill", "text-align": "center", "max-lines": 6}
            note |= {"text": spec.get("empty") or ctx.texts["empty"]}
            grid = {"type": "col", "class": "state", "width": "fill", "height": "fill", "children": [note]}
        grids.append({**grid, **ASIDE, "id": f"grid{k}"})
        _patch(grids[-1], 1, "round", {"width": f"{ROUND_WIDE}%", "margin-left": 0, "margin-right": 0})
        for shown in [grids[-1], *(head["children"][k : k + 1] if header == "title" else [])] if len(nodes) > 1 else []:
            for n, (shape, end) in enumerate(ends.items()):  # a design page is hidden while another one is shown
                before = [f"{specs.SHOWN} < {end[k]}"] if k else []
                after = [f"{specs.SHOWN} >= {end[k + 1]}"] if k + 1 < len(nodes) else []
                _patch(shown, n, shape, {"hidden": calc(" || ".join(before + after))})
    foot = {
        "type": "row",
        "id": "dots",
        "align": "center",
        **(_dots(most, ends["round"][-1] if "round" in ends else 0) if most > 1 else {}),
    }
    if bare := [k for k, (page, _) in enumerate(screens) if page.get("keys")] if head.get("children") else []:
        for n, (shape, end) in enumerate(ends.items()):  # a page that is a clock tells the time itself  @req HA-47
            on = " || ".join(f"({specs.SHOWN} >= {end[k]} && {specs.SHOWN} < {end[k + 1]})" for k in bare)
            _patch(head, n, shape, {"hidden": calc(on)})
    kids = [head, *grids, foot]
    kids = [{**k, **ASIDE, "width": "fill", "height": BANDS[k["id"]]} if k["id"] in BANDS else k for k in kids]
    if card:
        kids = [{**k, **dict.fromkeys(ASIDE, f"{CARD_PAD:g}mm")} for k in kids]
        for k, high in zip((kids[0], kids[-1]), _bands(card, header).values(), strict=True):
            k["height"] = f"{high:g}mm"
    if head.get("children"):
        kids[0]["min-height"] = 22  # px: its line of text on a browser panel's 96 dpi
        desk = {f"{c}x{r}": {"height": f"{float(BANDS['head'][:-2]) + DESK_HEAD:g}mm"} for c, r in DESK}
        kids[0]["when"] = CLEAR["head"] | ({} if card else desk)
    elif not card:
        kids[0]["height"] = f"{BARE:g}mm"
    kids[-1]["when"] = CLEAR["dots"]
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
            **(SEG_CLASSES if used & {"clock_large", "clock_large_key"} else {}),
        },
        "root": {"type": "col", "width": "fill", "height": "fill", "align": "center", "gap": 0}
        | {"style": {"background-color": "bg"}, "children": kids},
    }
    if own := waited(pictured({k: v for k, v in COMPONENTS.items() if k in used}, [t.node for t in tiles])):
        doc["components"] = own
    if most > 1:
        doc["on"] = {"swipe": {"left": specs._turn(1, LAST), "right": specs._turn(-1, LAST)}}
    if header == "status" or used & {"clock", "clock_large", "clock_large_key"}:
        doc["globals"] = dict(CLOCK_GLOBALS)
    doc = as_mdi(marked(doc, ctx.texts["decimal"]))
    made = doc.get("components") or {}
    doc["components"] = {k: _centred(_round(c, k in UNDER), tiles[0].low < 0) for k, c in _smaller(made).items()}
    _keep_components(doc, old, kept)
    if layers := list(_layers(tiles)):
        doc["layers"] = as_mdi({"layers": layers})["layers"]
    said = json.dumps([doc["root"], doc.get("components"), doc.get("layers")])
    status = {shape: {"font": "title"} for shape in ("compact", "regular", *(f"{c}x{r}" for c, r in DESK))}
    status = {"font": "title"} if card else {"font": "body", "when": status}  # the largest its band has room for
    classes = {**doc["classes"], "status": {"color": "fg", **status}}
    classes["open"] = {"background-opacity": 0}  # a tile on a round glass, where a frame would lose its corners
    classes |= {k: {**classes[k], "border-radius": "12mm"} for k in ("chip", "feature")}  # round at either size
    classes["feature"] |= dict.fromkeys(("width", "height"), ROW_KEY)  # whole in a line of one row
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
        return band | {"children": [specs.STATUS | {"when": {"round": {"height": "fill", "align": "end"}}}]}
    if header == "title":
        line = {"type": "label", "class": "status", "width": "fill", "max-lines": 1}
        line |= {
            "when": {"round": {"class": "name", "width": "38%", "text-align": "center", "text-overflow": "ellipsis"}}
        }
        return band | {"children": [deepcopy(line) | {"text": t or ""} for t in titles]}
    return band


def _ground(tile: Tile, header: str) -> dict[str, Any] | None:
    """The colour of a screen that is one drawing: it reaches the edge, not ending in a black frame.  @req HA-270"""
    drawing = (tile.node.get("children") or [{}])[0]
    look = drawing.get("style") or {}
    colour = look.get("background-color")
    whole = drawing.get("height") == "fill" and isinstance(colour, str) and not any(f in look for f in specs.FRAME)
    return {"background-color": colour} if whole and header == "none" else None


def _dots(most: int, on_round: int = 0) -> dict[str, Any]:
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
    if on_round:
        _window(kids, on_round)
    return {"justify": "center", "gap": "1.5mm", "children": kids}


ROUND_DOTS = 5  # as many as the lower edge of a round glass has room for


def _window(kids: list[dict[str, Any]], pages: int) -> None:
    """The dots on a round glass: a window on its pages which moves with the one shown, so that one is always in it,
    and which ends in a small dot where there are more."""  # @req HA-99
    shown, more = specs.SHOWN, pages - ROUND_DOTS
    first = f"clamp({shown} - {ROUND_DOTS // 2}, 0, {more})"
    for k, kid in enumerate(kids):
        row = min(pages, ROUND_DOTS)
        here: dict[str, Any] = {"hidden": True} if k >= row or pages < 2 else {"hidden": False}
        here |= {"at": [50 + (k - (row - 1) / 2) * 8.5, 32]}
        if more > 0 and not here["hidden"]:
            far = {0: f"{first} > 0", ROUND_DOTS - 1: f"{first} < {more}"}.get(k)
            rest = f"{far} ? 'page_dot_far' : 'page_dot'" if far else "'page_dot'"
            here["class"] = f"{{{shown} == {first} + {k} ? 'page_dot_on' : {rest}}}"
        kid["when"] = {"round": here}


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
    parts = [(way, sheets[k : k + READS]) for way, sheets in groups.values() for k in range(0, len(sheets), READS)]
    for n, (way, sheets) in enumerate(parts):
        root = {"type": "col", "width": "fill", "gap": 0} | ({"height": "fill"} if way["anchor"] == "fill" else {})
        yield {**way, "id": f"sheets{n}", "hidden": _shut(sheets), "root": root | {"children": sheets}}


def _shut(sheets: list[dict[str, Any]]) -> str:
    return calc(" && ".join(f"({s['hidden'][1:-1]})" for s in sheets))


def beside(spec: dict[str, Any], saved: dict[str, Any] | None) -> dict[str, Any]:
    """An edited design's spec with the document it was saved with, which its tiles are then put into; one that had its
    tiles in groups under headings keeps them."""
    if "document" in spec or "area" in spec or not saved:
        return spec
    if "document" not in saved:
        return spec | ({"grouped": True} if "grouped" in saved else {})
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
    room's own screen is made when it is shown. Raises vol.Invalid where the document cannot be made, or got too large;
    one that was (before every design was a document) stays, for a panel gets it a page at a time."""
    if "area" in spec:
        return {k: v for k, v in spec.items() if k not in KEPT}
    spec = beside(spec, before)
    if "document" in spec and not spec.keys() & {"pages", "tiles"} and "" in by_hand(spec):
        return spec  # changed by hand around its tiles: none of it is made again
    ctx = await specs.async_context(hass, spec)
    try:
        made = settle(specs.SPEC_SCHEMA(spec), ctx)
    except specs.SpecError as err:
        raise vol.Invalid(str(err)) from err
    held = len((before or {}).get("parts") or [t for p in specs._pages(before or {}) for t in p["tiles"]])
    if (values := specs._values(made["document"])) > MOST_VALUES and len(made["parts"]) > held:
        raise vol.Invalid(ctx.texts["too_much"].format(percent=math.ceil(100 * values / MOST_VALUES)))
    return made


async def async_lost(hass: HomeAssistant, spec: dict[str, Any]) -> list[str]:
    """What a person changed by hand that saving `spec` leaves out, as `settle` names it."""
    lost: list[str] = []
    if "document" in spec:
        settle(specs.SPEC_SCHEMA(spec), await specs.async_context(hass, spec), lost=lost)
    return lost


async def async_read(hass: HomeAssistant, spec: dict[str, Any]) -> dict[str, Any]:
    """Marks a document from a file by what its settings make here, for its own marks are the file's word, and gives
    it with only the actions it has beyond that, for the person to be asked about."""
    plain = {k: v for k, v in spec.items() if k not in (*OWN, "frame", "language")} | {"pages": pages(spec)}
    made = await async_settled(hass, plain)
    grids = [{k.get("id") for k in g["children"]} for g in _grids(spec["document"])]
    more = dict(spec["parts"])  # one on no page too, whole
    for (tid, part), (own, mine) in zip(
        [(t, p) for here in grids for t, p in spec["parts"].items() if t in here], made["parts"].items(), strict=True
    ):
        part |= {"mark": mine["mark"], "facts": mine["facts"]}
        ours = mine["actions"] if _drawn(part) else _acts(mine["actions"], own, tid)
        extra = {verb: steps for verb, steps in part["actions"].items() if steps != ours.get(verb)}
        more[tid] = {**part, "actions": extra}
    spec["frame"] = made["frame"]
    return {**spec, "parts": more}


NESTED = ("sequence", "then", "else", "default", "choose", "repeat", "parallel")  # what of a step holds more steps
WAITS = {"delay", "wait_template", "wait_for_trigger", "stop", "variables", "condition"}  # steps that only wait or read
ACTS = {"action", "service", "service_template", "event", "scene", "device_id"}
AROUND = ("alias", "enabled", "continue_on_error", "if", "conditions", "count", "while", "until", "for_each")


def calls(actions: dict[str, Any]) -> set[str]:
    """Every step these actions can take, of whatever kind, as a person reads it: the name of a service with what it is
    for, and any other step as it is written."""
    return {name for steps in actions.values() for name in _steps(steps)}


def written(tile: dict[str, Any]) -> dict[str, Any]:
    """The actions a tile's settings hold step by step, beside those LumiLang makes for its device."""
    return {**(tile.get("actions") or {}), **{k: tile[k] for k in ("tap", "hold") if isinstance(tile.get(k), list)}}


def _steps(steps: Any) -> set[str]:
    if isinstance(steps, list):
        return {name for step in steps for name in _steps(step)}
    if not isinstance(steps, dict):
        return set()  # a condition written as a template
    inner = {name for k in NESTED if k in steps for name in _steps(steps[k])}
    own = {k: v for k, v in steps.items() if k not in (*NESTED, *AROUND)}
    if not own or (own.keys() & WAITS and not own.keys() & ACTS):
        return inner
    if not (service := own.get("action", own.get("service"))):
        return inner | {json.dumps(own, ensure_ascii=False)}
    where = [own.get("target"), own.get("data"), own.get("entity_id")]
    return inner | {f"{service} {json.dumps(w, ensure_ascii=False)}" if (w := [x for x in where if x]) else service}


def resolved(
    document: dict[str, Any], display: Display, places: dict[str, Any] | None = None, shape: str | None = None
) -> dict[str, Any]:
    """The document with this screen's own places in it: where LumiLang has no class for it, and for the editor, which
    marks the tiles."""
    shape = shape or size_class(display)
    beside = (places or {}).get(shape, {})

    def own(v: Any, at: str) -> Any:
        if isinstance(v, list):
            kids = (own(x, f"{at}/{n}") for n, x in enumerate(v))
            return [x for x in kids if not (isinstance(x, dict) and x.get("hidden") is True)]
        if not isinstance(v, dict):
            return v
        when = v.get("when") if isinstance(v.get("when"), dict) else {}
        out = {k: own(x, f"{at}/{k}") for k, x in v.items() if k != "when" or not when}
        rest = {k: x for k, x in when.items() if k not in SHAPES and k != shape}
        out |= when.get(shape, {}) | beside.get(at, {})
        if out.get("type") in ("row", "col") and v.get("type") != out["type"]:  # a component's: only `when` changes it
            turned = {k: out.pop(k) for k in ("type", "align", "justify") if k in out}
            rest |= dict.fromkeys(("landscape", "portrait"), turned)
            out["type"] = v["type"]
        elif out.get("type") == "box" != v.get("type"):  # a panel refuses a box what only a row or a column reads
            out = {k: x for k, x in out.items() if k not in ("gap", "align", "justify")}
        return out | ({"when": rest} if rest else {})

    out = own(document, "")
    said = json.dumps({k: v for k, v in out.items() if k != "classes"})  # what another class of screen alone wears goes
    return out | {"classes": {k: v for k, v in out.get("classes", {}).items() if f'"{k}"' in said or f"'{k}'" in said}}


# How many times the size they are made for the tiles of a page are drawn, where each has the room: by the name of the
# step, its least px (the fonts are px, and the largest text font is `title`) for a tile of one column, of two, and
# of height. Past 2.5 an icon is 19 mm: no larger on a wall.  @req HA-50
STEPS = {"m": (1.25, 215, 315, 84), "l": (1.5, 260, 380, 96), "xl": (2.0, 330, 440, 130), "xxl": (2.5, 360, 480, 130)}
PRESS_MM = 9  # the height of what is pressed beside a card's name (tiles.py: its icon, its switch)
LARGE_MM = 15.0  # an icon beside two lines of text, with the tile's edges
GLYPH_SHARE = 0.6  # of an icon's circle, as Home Assistant's
LINE_PX, READING_PX = 16, 26  # a line of a name or a state, and of a reading, half a mm apart (tiles.py `_texts`)
LABEL_AT_MM = CHIP_MM + 2 * TILE_PAD_MM + 2 * GAP_MM  # what a tile has beside its texts, and the gap after it
DIGIT_PX = 12.5  # a letter of a reading
LEAD_PX = 4  # what two or three lines have free over and under their letters
ROWS_TIGHT_MM = 35.0  # a name over two rows of controls, as far apart as they are made
LARGER = {"caption": "label", "label": "body", "body": "title"}  # `numeral` has digits only
SIGNS = {
    icons.glyph(k): f"mdi:{name}"
    for k, name in (("minus", "minus"), ("plus", "plus"), ("play", "play"), ("pause", "pause"), ("house", "home"))
}


def _roomy(tiles: list[tuple[dict[str, Any] | None, Place]], display: Display, shape: str) -> Iterator[tuple[int, str]]:
    """The tiles of a design page, by number, that stand on a page where each has more room than it is made for, and the
    largest of STEPS that all there have: in mm for their controls, and in px, as the fonts are, for their texts."""
    if shape not in SHAPES or display.shape == "round":
        return
    wide, high = room(display)
    px, cell, names = display.dpi / 25.4, Cell(), list(STEPS)
    least: dict[int, int] = {}  # a page -> how many of the steps it has the room for
    for part, p in tiles:
        w, h = ((mm + GAP_MM) * k / of - GAP_MM for mm, k, of in ((wide, p.span, p.cols), (high, p.rows, p.of)))
        fits = 0
        if part and part["tile"].get("tile") != "lumilang" and p.page != GONE:
            made, tall = cell.width(part["span"]), max(cell.tall(part["rows"]), LARGE_MM)
            for times, one, two, line in STEPS.values():
                if w < times * made or h < times * tall or w * px < (two if part["span"] > 1 else one) or h * px < line:
                    break
                fits += 1
        least[p.page] = min(fits, least.get(p.page, fits))
    yield from ((n, names[least[p.page] - 1]) for n, (_, p) in enumerate(tiles) if least[p.page])


def _control_rows(component: dict[str, Any] | None) -> int:
    rows = [json.dumps(k) for k in ((component or {}).get("root") or {}).get("children", ())]
    return sum('"rail"' in row or '"feature"' in row for row in rows)


def _unit(ctx: specs.Context, tile: dict[str, Any]) -> str:
    entity = ctx.entities.get(tile.get("entity", ""))
    return str(entity.attributes.get("unit_of_measurement") or "") if entity else ""


def _within(document: dict[str, Any], heights: dict[str, float], narrow: set[str], dpi: int) -> dict[str, Any]:
    """The document with the texts of its low tiles, by their px of height, inside them: a name on one line where two
    do not fit over what follows, and a reading in the font of a text where its own is too high or too wide; and two
    rows of controls closer together; what is pressed in a card's low tile no higher than its icon."""  # @req HA-211
    out, components = None, document.get("components") or {}
    for k, grid in enumerate(_grids(document)):
        for n, node in enumerate(grid["children"]):
            high = heights.get(node.get("id"), math.inf)
            reads = node.get("type") in (*specs.READING_TYPES, "trend")
            last = READING_PX if reads else LINE_PX
            spare = high - (2 * TILE_PAD_MM + 0.5) * dpi / 25.4 - 2 - LINE_PX - last  # 2: its edge
            long = node.get("lines") == 2 and spare < LINE_PX - LEAD_PX
            low = reads and (spare < -LEAD_PX or node["id"] in narrow)
            tight = high < ROWS_TIGHT_MM * dpi / 25.4 and _control_rows(components.get(node.get("type"))) > 1
            tight = tight and not node["type"].startswith("card_")  # Home Assistant's rows, as high as their controls
            flat = node["type"].startswith("card_") and high < (PRESS_MM + 2 * TILE_PAD_MM) * dpi / 25.4
            if not (long or low or tight or flat):
                continue
            if out is None:
                out = {**document, "root": deepcopy(document["root"]), "components": dict(components)}
            node = _grids(out)[k]["children"][n]
            if long:
                node["lines"] = 1
            if tight:
                component = deepcopy(components[node["type"]])
                component["root"]["gap"] = "0.7mm"
                node["type"] += "_s"
                out["components"][node["type"]] = component
            if flat:
                lower = json.dumps(components[node["type"]]).replace(
                    f'"height": "{PRESS_MM}mm"', f'"height": "{CHIP_MM}mm"'
                )
                node["type"] += "_s"
                out["components"][node["type"]] = part = json.loads(lower)
                part["root"]["padding"] = f"{TILE_PAD_MM - 0.3:g}mm"  # its icon is whole, however its row rounds
            if low:
                small = json.dumps(components[node["type"]])
                small = small.replace('"class": "big"', '"class": "big", "style": {"font": "body"}')
                small = small.replace('"gap": "0.5mm"', '"gap": 0')
                node["type"] += "_s"
                out["components"][node["type"]] = json.loads(small)
    if out is None:
        return document
    said = json.dumps(
        [out["root"], document.get("layers"), [v for k, v in out["components"].items() if k[-2:] == "_s"]]
    )
    return {**out, "components": {k: v for k, v in out["components"].items() if f'"{k}"' in said}}


def enlarged(document: dict[str, Any], large: dict[str, str], dpi: int) -> dict[str, Any]:
    """The document with the tiles `large` drawn by their step of STEPS: their components and classes once more, so."""
    classes, made = document["classes"], {}
    components, used = document.get("components") or {}, {}

    def grown(v: Any, step: str) -> Any:
        times = STEPS[step][0]
        glyph = max(round(24 * min(times, 1.5)), round(GLYPH_SHARE * CHIP_MM * times * dpi / 25.4))

        def wear(name: Any) -> Any:
            if not isinstance(name, str):
                return name
            if "{" in name:  # one chosen by a value
                return re.sub(r"'(\w+)'", lambda m: f"'{wear(m[1])}'", name)
            if name not in classes or (body := more(classes[name])) == classes[name]:
                return name
            made[f"{name}_{step}"] = body
            return f"{name}_{step}"

        def more(v: Any) -> Any:
            if isinstance(v, list):
                return [more(x) for x in v]
            if isinstance(v, str) and re.fullmatch(r"[\d.]+mm", v):
                return f"{round(times * float(v[:-2]), 2):g}mm"
            if not isinstance(v, dict):
                return v
            out = {k: more(x) for k, x in v.items()}
            if (
                v.get("type") == "button" and str(v.get("text")) in SIGNS
            ):  # a button's own sign is a font's, of one size
                sign = {"type": "image", "src": SIGNS[v["text"]], "alt": "icon", "tint": "fg", "width": glyph}
                sign |= {"height": glyph, "fit": "contain"}
                out = {k: x for k, x in out.items() if k != "text"} | {"type": "col", "align": "center"}
                out |= {"justify": "center", "children": [sign]}
            if out.get("font") in LARGER:
                out["font"] = LARGER[out["font"]]
            if cls := v.get("class"):
                out["class"] = [wear(c) for c in cls] if isinstance(cls, list) else wear(cls)
                if "glyph" in cls and v.get("type") in ("image", "shapes"):
                    out |= {"width": glyph, "height": glyph} | ({"fit": "contain"} if v["type"] == "image" else {})
            return out

        return more(v)

    root = deepcopy(document["root"])
    for grid in _grids({"root": root}):
        for n, node in enumerate(grid["children"]):
            if (step := large.get(node.get("id", ""))) is None:
                continue
            if node["type"] not in components:
                grid["children"][n] = grown(node, step)
                continue
            name = f"{node['type']}_{step}"
            used.setdefault(name, grown(components[node["type"]], step))
            node["type"] = name
    if not used and root == document["root"]:
        return document
    rest = {k: v for k, v in components.items() if f'"{k}"' in json.dumps([root, document.get("layers"), used])}
    return {**document, "root": root, "classes": {**made, **classes}, "components": rest | used}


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


def one_page(screen: dict[str, Any], display: Display) -> dict[str, Any]:
    """The screen as it is where the panel can hold every page; else the document with the page shown alone, and Home
    Assistant sends the next one when it is asked for: nothing in it is laid out or worded anew."""  # @req HA-13
    document, n, ids = screen["document"], screen["page"], screen["ids"]
    small = len(document.get("layers", [])) <= specs.MAX_SHEETS
    if screen["pages"] < 2 or (small and specs._values(document) <= TREE_VALUES[display.nodes > 100]):
        return screen
    here = {ids[t["index"]] for t in screen["placed"][n]}
    gone, on = set(ids) - here, f"grid{sum(first <= n for first in screen['starts']) - 1}"
    document = {**document, "root": {**document["root"], "children": []}}
    for node in screen["document"]["root"]["children"]:
        if node.get("id") == on:
            kids = [{k: v for k, v in x.items() if k != "hidden"} for x in node["children"] if x.get("id") not in gone]
            node = {**node, "hidden": False, "children": kids}
        elif str(node.get("id")).startswith("grid"):
            continue
        document["root"]["children"].append(node)
    document["layers"] = []
    for layer in screen["document"].get("layers", []):
        kids = [k for k in layer["root"]["children"] if re.split(r"(?<=\d)\D", str(k.get("id")))[0] not in gone]
        if kids:
            layer = {**layer, "hidden": _shut(kids), "root": {**layer["root"], "children": kids}}
            document["layers"].append(layer)
    document.pop("shared", None)
    if swipe := document.get("on", {}).get("swipe"):
        turns = zip(("left", "right"), specs.PAGE_VERBS, strict=False)
        document["on"] = {**document["on"], "swipe": swipe | {way: {"emit": verb} for way, verb in turns}}
    for part in ("components", "components", "classes"):  # a component may hold another
        said = json.dumps([document["root"], document["layers"], list(document.get("components", {}).values())])
        document[part] = {k: v for k, v in document.get(part, {}).items() if f'"{k}"' in said or f"'{k}'" in said}
    document = {k: v for k, v in document.items() if k != "layers" or v}
    mine = {key: {k: v for k, v in screen[key].items() if k.split(".")[0] not in gone} for key in ("bindings", "state")}
    return {k: v for k, v in screen.items() if k != "local"} | mine | {"document": document}


def show(
    spec: dict[str, Any], display: Display, ctx: specs.Context, page: int, design_page: int | None
) -> dict[str, Any]:
    """The saved document as a screen, as `compile_spec` answers; the caller puts the look's colours in."""
    lost: list[str] = []
    if "document" not in spec or "pages" in spec or "tiles" in spec or display.card:  # as it would be saved
        spec = settle(spec, ctx, display if display.card else None, lost)
    elif ctx.language and spec.get("language", ctx.language) != ctx.language and "" not in by_hand(spec):
        spec = settle(spec | {"pages": pages(spec)}, ctx)  # Home Assistant speaks another one since  @req HA-310
    document, parts = spec["document"], spec["parts"]
    shape = size_class(display, header_of(spec))
    nodes = [g["children"] if g["type"] == "box" else [] for g in _grids(document)]
    arranged, begin = _arranged(nodes, spec["screens"], parts, shape)
    n = begin.pop()
    if design_page is not None:
        page = begin[max(0, min(design_page, len(begin) - 1))]
    page = max(0, min(page, n - 1))
    document = resolved(document, display, spec["places"], shape)  # a panel holds only its own places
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
    if display.shape != "round":
        gap, px = _row(shape)[1], display.dpi / 25.4
        high = room(display, header_of(spec))[1] + gap
        heights = {
            node["id"]: (high * p.rows / p.of - gap) * px
            for kids, places in zip(nodes, arranged, strict=True)
            for node, p in zip(kids, places, strict=True)
            if node.get("id") in parts
        }
        wide = (room(display, header_of(spec))[0] + GAP_MM) * px
        narrow = {
            node["id"]
            for kids, places in zip(nodes, arranged, strict=True)
            for node, p in zip(kids, places, strict=True)
            if node.get("id") in parts
            and len(unit := _unit(ctx, parts[node["id"]]["tile"])) > 2
            and wide * p.span / p.cols - LABEL_AT_MM * px < (7 + len(unit)) * DIGIT_PX  # as "1234,5 kWh"
        }
        document = _within(document, heights, narrow, display.dpi)
    index = {tid: k for k, tid in enumerate(parts)}
    placed: list[list[dict[str, Any]]] = [[] for _ in range(n)]
    titles: list[str | None] = [None] * n
    for first, last, screen, kids, places in zip(begin, [*begin[1:], n], spec["screens"], nodes, arranged, strict=True):
        for k in range(first, last):
            titles[k] = specs._part(screen.get("title"), k - first + 1) if last - first > 1 else screen.get("title")
        for node, p in zip(kids, places, strict=True):
            if (tid := node.get("id")) in parts:
                at = {k: getattr(p, k) for k in ("col", "row", "span", "rows", "cols", "of")} | {"seat": [*p.seat]}
                placed[first + p.page].append(
                    {"index": index[tid], "size": parts[tid]["size"], **at}
                    | _too_big(parts[tid]["tile"], display, header_of(spec))
                )
    for page_placed in placed:
        page_placed.sort(key=lambda t: (t["row"], t["col"]))
    return out | {
        "document": document,
        "nodes": sorted((k for p in nodes for k in p if k.get("id") in index), key=lambda k: index[k["id"]]),
        "pages": n,
        "page": page,
        "starts": begin,
        "titles": titles,
        "page_names": specs.page_names([titles[k] for k in begin], ctx.texts.get("page") or specs.TEXTS["page"]),
        "placed": placed,
        "columns": _grid(shape)[0],
        "shape": shape,
        "ids": list(parts),
        "large": {
            kids[i]["id"]: step
            for kids, places in zip(nodes, arranged, strict=True)
            for i, step in _roomy(
                [(parts.get(k.get("id")), p) for k, p in zip(kids, places, strict=True)], display, shape
            )
        },
        "lost": lost,
        **({"local": True} if n > 1 else {}),
    }
