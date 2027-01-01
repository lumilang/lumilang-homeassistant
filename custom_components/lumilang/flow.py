"""The `flow` layout: a design as ONE LumiLang document for every touch panel. Nothing in it is worked out for one
screen: the panel finds the columns by its own size class, scrolls what does not fit and turns the pages."""  # @req HA-311

from __future__ import annotations

import json
from typing import Any

from .values import calc

# A screen under 42 mm high has one column, one over 100 mm wide three, an upright one one (LumiLang's size classes).
COLUMNS = {"columns": 1, "when": {"regular": {"columns": 2}, "wide": {"columns": 3}, "portrait": {"columns": 1}}}
WIDE = {"regular": {"span": 2}, "wide": {"span": 2}, "portrait": {"span": 1}}
ROW_MM, GAP_MM = 12.0, 2.0
ASIDE = {"margin-left": "2.5mm", "margin-right": "2.5mm"}  # clear of the edge a swipe starts at
VALUE = {"font": "numeral", "color": "fg"}  # a reading's number
DPI = 160  # what a name's second line is reckoned with
GRID_ROWS = 16  # a panel's grid takes no more rows, and on a small screen each tile is one


def columns(width_mm: float, height_mm: float) -> int:
    """The columns a panel of this size finds, for the editor."""
    if height_mm > width_mm or min(width_mm, height_mm) < 42:
        return 1
    return 3 if width_mm > 100 else 2


class Cell:
    """The room every tile is made for, whatever the screen: one column, or two (a small screen's whole width)."""

    columns, rows, row_mm, column_mm, focus, room_mm = 2, 99, ROW_MM, 33.0, False, 0.0

    def width(self, span: int) -> float:
        return 45.0 if span > 1 else self.column_mm

    def tall(self, rows: int) -> float:
        return rows * ROW_MM + (rows - 1) * GAP_MM


def screens(tiles: list[Any], costs: list[tuple[int, int]], most: tuple[int, int]) -> list[list[Any]]:
    """A page's tiles in order, a new screen where the panel's widgets, its memory for them or a grid's rows end."""
    out: list[list[Any]] = [[]]
    nodes = pool = 0
    for tile, (n, b) in zip(tiles, costs, strict=True):
        if out[-1] and (nodes + n > most[0] or pool + b > most[1] or len(out[-1]) == GRID_ROWS):
            out.append([])
            nodes = pool = 0
        out[-1].append(tile)
        nodes, pool = nodes + n, pool + b
    return out


def page(grid_id: str, tiles: list[dict[str, Any]]) -> dict[str, Any]:
    """A page: its tiles in a grid that scrolls, each at least as high as its rows and as high as its neighbour."""
    kids = [
        {k: v for k, v in t.items() if k not in ("span", "height")}
        | ({} if t["type"] == "value" else {"min-height": t["height"]})  # a reading is as high as its large number
        | ({"when": WIDE} if t.get("span", 1) > 1 else {})
        for t in tiles
    ]
    grid = {"type": "row", "id": grid_id, "width": "fill", "height": "fill", "gap": f"{GAP_MM:g}mm", "scroll": "y"}
    return grid | COLUMNS | ASIDE | {"children": kids}


def settled(doc: dict[str, Any]) -> dict[str, Any]:
    """`doc` without a measure of the screen it was made on: its bands as wide as any screen and of one height, and
    its tiles' sheets in one layer for each edge they open from (a panel takes few layers, and one sheet is open)."""
    bands = {"head": 5.5, "dots": 3.5}
    kids = [{**k, **ASIDE, "width": "fill", "height": f"{bands[k['id']]}mm"} if k.get("id") in bands else k
            for k in doc["root"]["children"]]  # fmt: skip
    doc = {**doc, "root": {**doc["root"], "children": kids}}
    said = json.dumps([doc["root"], doc.get("components"), doc.get("layers")])
    classes = {**doc["classes"], "status": {**doc["classes"]["status"], "font": "body"}, "value": VALUE}
    doc["classes"] = {k: v for k, v in classes.items() if f'"{k}"' in said or f"'{k}'" in said}  # a panel holds each
    layers: list[dict[str, Any]] = []
    for anchor in dict.fromkeys(x["anchor"] for x in doc.get("layers", [])):
        same = [x for x in doc["layers"] if x["anchor"] == anchor]
        if len(same) > 1:
            shut = " && ".join(f"({x['hidden'][1:-1]})" for x in same)
            root = {"type": "col", "width": "fill", "gap": 0} | ({"height": "fill"} if anchor == "fill" else {})
            root["children"] = [{**x["root"], "hidden": x["hidden"]} for x in same]
            same = [{**same[0], "id": f"sheets_{anchor}", "hidden": calc(shut), "root": root}]
        layers += same
    return doc | ({"layers": layers} if layers else {})
