"""A page lays its tiles out as the design chooses (docs/ux/layouts.md; none is grid)."""  # @req HA-24

from __future__ import annotations

import json

import pytest

from custom_components.lumilang import display as displays
from custom_components.lumilang.lumilang import count_nodes
from custom_components.lumilang.spec import (
    GRID_ROWS,
    LAYOUTS,
    PAGE_VERBS,
    POOL_BYTES,
    SECTION_H,
    SPEC_SCHEMA,
    Grid,
    _pool,
    compile_spec,
    pick,
)
from custom_components.lumilang.websocket import layout

from .pages import shown
from .test_spec import CTX, ENTITIES, KITCHEN, MIXED, _ok

BOARDS = [b["id"] for b in displays.catalogue()]
MANY = [{"entity": "light.kitchen"}] * 40


def _doc(screen: dict) -> str:
    return json.dumps(screen["document"], sort_keys=True)


def _strip(screen: dict) -> dict:
    page = screen["page"]
    kids = shown(screen["document"], page)["root"]["children"]
    return next(k for k in kids if k.get("id") in ("grid", f"grid{page}"))


@pytest.mark.parametrize("board", BOARDS)
def test_a_design_that_chooses_nothing_is_a_grid(board):
    display = displays.BOARDS[board]
    asked = compile_spec({"tiles": MIXED * 3}, display, CTX)
    grid = compile_spec({"tiles": MIXED * 3, "layout": "grid"}, display, CTX)
    assert _doc(asked) == _doc(grid) and "layouts" not in asked and "layouts" not in grid


@pytest.mark.parametrize("board", BOARDS)
@pytest.mark.parametrize("kind", [x for x in LAYOUTS if x != "flow"])  # one document: what fits is the panel's to say
def test_every_layout_compiles_on_every_board_within_its_node_budget(board, kind):
    display = displays.BOARDS[board]
    spec = {"layout": kind, "pages": [{"tiles": [*MIXED, {"entity": "cover.shade", "size": "2x2"}, *MANY]}]}
    screen = compile_spec(spec, display, CTX)
    for page in range(screen["pages"]):
        one = compile_spec(spec, display, CTX, page=page)
        _ok(one)
        doc = one["document"]
        layers = sum(count_nodes(x["root"], {}) + 3 for x in doc.get("layers") or [])
        assert count_nodes(doc["root"], doc.get("components") or {}) + layers <= display.nodes


def test_scroll_is_one_grid_without_pages_or_dots():
    display = displays.BOARDS["dlc35010r"]
    paged = compile_spec({"tiles": MANY}, display, CTX)
    scroll = compile_spec({"layout": "scroll", "tiles": MANY[:20]}, display, CTX)
    assert paged["pages"] > 1 and scroll["pages"] == 1 and scroll["dots"] is None
    strip = _strip(scroll)
    assert (strip["scroll"], strip["columns"], len(strip["children"])) == ("y", 2, 20)
    assert "on" not in scroll["document"] and scroll["layouts"] == ["scroll"]
    _ok(scroll)


def test_a_scrolling_page_holds_as_many_tiles_as_the_node_budget_does_and_no_more():
    display = displays.BOARDS["dlc35010r"]  # 100 nodes
    scroll = compile_spec({"layout": "scroll", "tiles": MANY}, display, CTX)
    assert scroll["pages"] > 1 and scroll["dots"] is not None  # over budget: split, with the dots that says so
    held = [len(p) for p in scroll["placed"]]
    assert held[0] > 8  # the grid shows 4 at once on this board: a scroller holds what the budget does
    assert sum(held) == len(MANY)


@pytest.mark.parametrize("board", BOARDS)
@pytest.mark.parametrize("kind", ["grid", "scroll"])
def test_no_page_charges_more_pool_than_the_panel_has(board, kind):
    """A page is cut by the panel's widget pool as well as its widget count (display-fleet-ha #16): 200 sliders'
    widgets on an S3 are ~110 KB, and the panel refuses what its pool cannot hold."""
    display = displays.BOARDS[board]
    spec = {"layout": kind, "tiles": [{"entity": "cover.blind", "size": "2x1"}] * 60}
    first = compile_spec(spec, display, CTX)
    for page in range(first["pages"]):
        doc = compile_spec(spec, display, CTX, page=page)["document"]
        comps = doc.get("components") or {}
        pool = _pool(doc["root"], comps) + sum(_pool(x["root"], comps) + 3 * 416 for x in doc.get("layers") or [])
        assert pool <= POOL_BYTES, f"page {page + 1} of {first['pages']} charges {pool} B"


def test_a_hero_spans_the_glass_and_a_list_is_one_scrolling_column():  # @req HA-7
    display = displays.BOARDS["esp32_8048s070c"]
    hero = compile_spec({"layout": "hero", "tiles": MIXED * 2}, display, CTX)
    first, *rest = hero["placed"][0]
    assert (first["span"], first["rows"]) == (Grid.for_display(display).columns, 2) and all(t["span"] < 4 for t in rest)
    listed = compile_spec({"layout": "list", "tiles": MIXED * 2}, display, CTX)
    assert listed["pages"] == 1 and _strip(listed)["columns"] == 1 and _strip(listed)["scroll"] == "y"


@pytest.mark.parametrize("kind", LAYOUTS)
def test_a_layout_switched_keeps_every_tile(kind):
    spec = {"layout": kind, "tiles": MIXED * 2}
    placed = [t for p in compile_spec(spec, displays.BOARDS["dlc35010r"], CTX)["placed"] for t in p]
    assert sorted(t["index"] for t in placed) == list(range(len(MIXED) * 2))


def test_a_small_board_scrolls_where_it_pages_one_tile_at_a_time():
    display = displays.BOARDS["esp32_2432s024"]
    assert compile_spec({"tiles": MANY[:10]}, display, CTX)["pages"] == 5  # one column of two rows
    assert compile_spec({"layout": "scroll", "tiles": MANY[:10]}, display, CTX)["pages"] == 1


def test_a_carousel_is_a_strip_that_snaps_to_each_tile():
    display = displays.BOARDS["esp32_8048s070c"]
    screen = compile_spec({"layout": "carousel", "tiles": [*KITCHEN, "switch.coffee"]}, display, CTX)
    strip = _strip(screen)
    assert (strip["scroll"], strip["scroll-snap"]) == ("x", "child")
    assert "columns" not in strip and len(strip["children"]) == len(KITCHEN) + 1
    assert all(c["width"].endswith("mm") and "span" not in c for c in strip["children"])
    assert "on" not in screen["document"]  # the strip owns a sideways drag
    assert [t["index"] for t in screen["placed"][0]] == list(range(len(KITCHEN) + 1))  # spec order: no dense packing
    _ok(screen)


def test_a_card_is_as_wide_as_the_cells_of_its_grid():
    display = displays.BOARDS["esp32_8048s070c"]
    grid = Grid.for_display(display)
    screen = compile_spec({"layout": "carousel", "tiles": [{"entity": "light.kitchen", "size": "2x1"}]}, display, CTX)
    assert _strip(screen)["children"][0]["width"] == f"{int(grid.width(2) * 10) / 10:g}mm"


def test_focus_on_a_wide_board_shows_one_tile_as_wide_as_the_glass():
    display = displays.BOARDS["esp32_8048s070c"]
    screen = compile_spec({"layout": "focus", "tiles": MIXED}, display, CTX)
    assert screen["pages"] == len(MIXED) and screen["layouts"] == ["focus"] * len(MIXED)
    kids = shown(screen["document"], 0)["root"]["children"]
    # The header's band, the tile as tall as the room, and the dots' band.
    assert [k.get("id") for k in kids] == ["head", None, "dots"] and kids[1]["height"] == "fill" and screen["dots"]
    assert screen["document"]["components"]["tile"]["root"]["type"] == "col"
    assert screen["document"]["on"]["swipe"]["left"]["emit"] in PAGE_VERBS
    _ok(screen)


def test_a_page_chooses_over_its_design():
    spec = {
        "layout": "scroll",
        "pages": [{"title": "A", "tiles": MIXED}, {"title": "B", "layout": "grid", "tiles": MIXED}],
    }
    display = displays.BOARDS["esp32_8048s070c"]
    screen = compile_spec(spec, display, CTX)
    assert screen["layouts"] == ["scroll", "grid"]
    assert _strip(screen)["scroll"] == "y" and "columns" in _strip(screen)
    second = compile_spec(spec, display, CTX, page=1)
    assert "on" in second["document"] and second["pages"] == 2
    second = compile_spec({**spec, "header": "title"}, display, CTX, page=1)
    header = shown(second["document"], 1)["root"]["children"][0]
    assert [c["text"] for c in header["children"]] == ["B"]  # the title of the page shown


def test_a_mixed_design_draws_the_dots_on_every_page():
    """A focus page has the header's and the dots' bands too: its tile fills the room between them."""
    spec = {"pages": [{"layout": "focus", "tiles": MIXED[:2]}, {"tiles": MANY}]}
    display = displays.BOARDS["dlc35010r"]
    screen = compile_spec(spec, display, CTX, page=0)
    assert screen["dots"] is not None
    assert screen["document"]["root"]["children"][-1]["children"]  # the dots, in their band
    last = compile_spec(spec, display, CTX, page=screen["pages"] - 1)
    assert last["document"]["root"]["children"][-1]["id"] == "dots"


def test_the_schema_takes_a_layout_of_the_design_or_a_page_and_nothing_else():
    assert SPEC_SCHEMA({"layout": "carousel", "tiles": []})["layout"] == "carousel"
    assert SPEC_SCHEMA({"pages": [{"layout": "focus", "tiles": []}]})["pages"][0]["layout"] == "focus"
    for bad in ({"layout": "masonry", "tiles": []}, {"pages": [{"layout": "auto", "tiles": []}]}):
        with pytest.raises(Exception, match=r"layout|masonry|auto"):
            SPEC_SCHEMA(bad)


@pytest.mark.parametrize(
    ("board", "asked", "kind", "why"),
    [
        ("dlc35010r", "scroll", "scroll", None),
        ("dlc35010r", "focus", "focus", None),
        ("dlc35010r", None, "grid", None),
        ("nm-epd-420", "scroll", "grid", "touch"),
        ("nm-epd-420", "carousel", "grid", "touch"),
        ("nm-epd-420", "focus", "focus", None),
        ("gc9a01", "carousel", "focus", "round"),
        ("gc9a01", None, "focus", None),
        ("gc9a01", "grid", "focus", None),
        ("esp32_2432s024", "scroll", "scroll", None),
        ("gc9a01", "hero", "focus", "round"),  # an arrangement asked for and lost is said
        ("gc9a01", "sections", "focus", "round"),
        ("esp32_2432s024", "split", "grid", "narrow"),  # one column: nothing goes beside the first tile
        ("esp32_2432s024", "sections", "sections", None),
        ("nm-epd-420", "sections", "grid", "touch"),
        ("nm-epd-420", "split", "split", None),
    ],
)
def test_a_board_takes_the_layout_it_can(board, asked, kind, why):
    display = displays.BOARDS[board]
    assert pick(asked, Grid.for_display(display), display) == (kind, why)


def test_a_glass_narrower_than_a_column_says_narrow():
    display = displays.Display(120, 320, 165, nodes=200)
    assert pick("scroll", Grid.for_display(display), display) == ("focus", "narrow")


def _answer(spec: dict, board: str) -> dict:
    display = displays.BOARDS[board]
    full = SPEC_SCHEMA(spec)
    screen = compile_spec(full, display, CTX)
    screen |= {"full": full, "grid": Grid.for_display(display), "ctx": CTX, "display": display}
    return layout(screen, lambda e: e in ENTITIES)


def test_the_answer_says_a_layout_a_board_cannot_have():
    answer = _answer({"layout": "scroll", "tiles": MIXED}, "nm-epd-420")
    found = [f for f in answer["findings"] if f["code"] == "layout_fallback"]
    assert [(f["page"], f["layout"], f["to"], f["why"]) for f in found] == [(0, "scroll", "grid", "touch")]
    assert answer["verdict"] != "scrolls" and "layout" not in answer["layout"][0]
    round_face = _answer({"pages": [{"layout": "carousel", "tiles": MIXED}]}, "gc9a01")
    assert [f["why"] for f in round_face["findings"] if f["code"] == "layout_fallback"] == ["round"]
    assert round_face["verdict"] == "focus"


def test_the_answer_says_what_the_node_budget_cut():
    answer = _answer({"layout": "carousel", "tiles": MANY}, "dlc35010r")
    (found,) = (f for f in answer["findings"] if f["code"] == "layout_budget")
    assert found["pages"] == answer["pages"] > 1 and found["tiles"] == len(answer["layout"][0]["tiles"])
    assert answer["verdict"] == "split"


def test_a_scroller_that_fits_says_so_and_a_carousel_is_one_line():
    answer = _answer({"layout": "scroll", "tiles": MIXED}, "dlc35010r")
    assert answer["verdict"] == "scrolls" and not [f for f in answer["findings"] if f["code"].startswith("layout")]
    assert answer["layout"][0]["layout"] == "scroll"
    line = _answer({"layout": "carousel", "tiles": MIXED}, "esp32_8048s070c")["layout"][0]["tiles"]
    assert {t["row"] for t in line} == {0} and [t["col"] for t in line] == sorted(t["col"] for t in line)
    assert len({t["col"] for t in line}) == len(line)


def test_a_split_page_holds_its_first_tile_as_tall_as_the_page_beside_a_grid():  # @req HA-7
    wide = displays.BOARDS["esp32_8048s070c"]
    screen = compile_spec({"layout": "split", "tiles": ["media_player.speaker", *MIXED]}, wide, CTX)
    row = _strip(screen)
    lead, beside = row["children"]
    columns = Grid.for_display(wide).columns
    assert (lead["id"], lead["height"], "span" not in lead) == ("t0", "fill", True)
    assert lead["width"] == f"{int(Grid.for_display(wide).width(columns // 2) * 10) / 10:g}mm"
    assert (beside["columns"], beside["scroll"]) == (columns - columns // 2, "y")
    first = screen["placed"][0][0]
    assert (first["index"], first["span"], first["size"], first["lead"]) == (0, 2, "2x2", True)
    # Two columns: the first tile keeps one, a 1x1 drawn tall (a two-column component would not fit it).
    spec = {"layout": "split", "tiles": ["media_player.speaker", *MIXED]}
    small = compile_spec(spec, displays.BOARDS["dlc35010r"], CTX)
    lead, beside = _strip(small)["children"]
    assert lead["type"] == "media_compact" and small["placed"][0][0]["size"] == "1x1"
    assert beside["columns"] == 1 and all("span" not in k for k in beside["children"])
    assert small["placed"][1][0].get("lead") is None  # its continuation is a grid of every column
    _ok(screen)
    _ok(small)


def test_a_split_page_without_a_column_beside_is_a_grid():
    answer = _answer({"layout": "split", "tiles": MIXED}, "esp32_2432s024")
    (found,) = (f for f in answer["findings"] if f["code"] == "layout_fallback")
    assert (found["to"], found["why"]) == ("grid", "narrow") and "one column" in found["message"]


def test_sections_group_a_page_by_domain_under_headings():  # @req HA-7
    tiles = ["sensor.outside", "light.kitchen", "switch.coffee", "sensor.outside", "light.kitchen", "scene.evening"]
    screen = compile_spec({"layout": "sections", "tiles": tiles}, displays.BOARDS["esp32_8048s070c"], CTX)
    kids = _strip(screen)["children"]
    heads = [k["text"] for k in kids if k["type"] == "label"]
    assert heads == ["Sensors", "Lights", "Switches", "Scenes and scripts"]  # in the order each group first appears
    assert all(k["height"] == f"{SECTION_H:g}mm" and k["span"] == 4 for k in kids if k["type"] == "label")
    assert [t["index"] for t in screen["placed"][0]] == [0, 3, 1, 4, 2, 5]  # spec order within a group
    assert [t["index"] for t in screen["placed"][0] if t.get("section")] == [0, 1, 2, 5]
    lines = _answer({"layout": "sections", "tiles": tiles}, "esp32_8048s070c")["layout"][0]["tiles"]
    assert [(t["col"], t["row"]) for t in lines] == [(0, 0), (1, 0), (0, 1), (1, 1), (0, 2), (0, 3)]  # a group, a line
    _ok(screen)


@pytest.mark.parametrize("board", BOARDS)
@pytest.mark.parametrize("kind", LAYOUTS)
def test_no_grid_holds_more_rows_than_the_panel_lays_out(board, kind):
    """display-fleet lumilang/SPEC.md: a `columns` grid of more than 16 rows is laid out as one row, and refused."""
    display = displays.BOARDS[board]
    spec = {"layout": kind, "tiles": [*MIXED, *MANY[:30], "sensor.outside", "switch.coffee"]}
    for page in range(compile_spec(spec, display, CTX)["pages"]):
        doc = shown(compile_spec(spec, display, CTX, page=page)["document"], page)

        def grids(node):
            if isinstance(node, dict):
                if "columns" in node:
                    yield node
                for kid in node.get("children") or []:
                    yield from grids(kid)

        for grid in grids(doc["root"]):
            lines, free = 0, 0
            for kid in grid["children"]:
                if free < kid.get("span", 1):
                    lines, free = lines + 1, grid["columns"]
                free -= kid.get("span", 1)
            assert lines <= GRID_ROWS, f"page {page + 1}: {lines} rows"


def test_a_list_longer_than_the_panels_rows_goes_on():
    screen = compile_spec({"layout": "list", "tiles": MANY[:20]}, displays.BOARDS["esp32_8048s070c"], CTX)
    assert [len(p) for p in screen["placed"]] == [GRID_ROWS, 4]


def test_each_page_of_a_document_of_every_page_has_its_own_grid():
    plain = ["light.kitchen", "switch.coffee", "cover.blind", "scene.evening", "sensor.outside"]  # no sheets
    spec = {"pages": [{"layout": "list", "tiles": plain}, {"tiles": plain}]}
    display = displays.BOARDS["dlc35010r"]
    screen = compile_spec(spec, display, CTX)
    assert screen["local"]
    kids = screen["document"]["root"]["children"]
    columns = {k["id"]: k.get("columns") for k in kids if str(k.get("id", "")).startswith("grid")}
    # A list page is one column; a grid page's tiles sit in their cells of a box.
    assert columns["grid0"] == 1 and kids[screen["pages"]]["type"] == "box"
    # A page's tiles are placed as its own grid lays them, whichever page is shown.
    assert screen["placed"] == compile_spec(spec, display, CTX, page=screen["pages"] - 1)["placed"]
