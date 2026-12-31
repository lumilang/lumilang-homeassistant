"""Screen specs compile into documents a panel accepts, bound and answered, at every size."""

from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import re

import pytest
import voluptuous as vol

from custom_components.lumilang import display as displays, spec as spec_mod
from custom_components.lumilang.bindings import parse_bindings
from custom_components.lumilang.lumilang import NODE_TYPES, check_document, count_nodes, emit_verbs, state_keys
from custom_components.lumilang.panel import ACTIONS_SCHEMA
from custom_components.lumilang.spec import (
    PAGE_VERBS,
    SPEC_SCHEMA,
    Context,
    Grid,
    SpecError,
    async_context,
    async_texts,
    compile_spec,
    entity_ids,
)
from custom_components.lumilang.tiles import COMPONENTS, Entity

from .pages import shown

GOLDEN = Path(__file__).parent / "golden"
ROOT = Path(__file__).parent.parent / "custom_components" / "lumilang"
SIZES = {
    "320x240": displays.Display(320, 240, 167),
    "480x320": displays.Display(480, 320, 165, nodes=200),
    "800x480": displays.Display(800, 480, 133, nodes=200),
}
MIXED = [
    "light.kitchen",
    "switch.coffee",
    "climate.living",
    "cover.blind",
    "media_player.speaker",
    "scene.evening",
    "sensor.outside",
]
ENTITIES = {
    "light.kitchen": Entity(
        "light.kitchen", "Kitchen", attributes={"brightness": 128, "supported_color_modes": ["color_temp", "hs"]}
    ),
    "switch.coffee": Entity("switch.coffee", "Coffee"),
    "climate.living": Entity(
        "climate.living",
        "Living",
        attributes={
            "temperature": 21,
            "min_temp": 7,
            "max_temp": 30,
            "target_temp_step": 0.5,
            "hvac_modes": ["off", "heat", "auto"],
        },
    ),
    "cover.blind": Entity("cover.blind", "Blind"),
    "cover.shade": Entity(
        "cover.shade",
        "Shade",
        attributes={"current_position": 40, "current_tilt_position": 50, "supported_features": 255},
    ),
    "cover.awning": Entity("cover.awning", "Awning", attributes={"current_position": 0, "supported_features": 15}),
    "media_player.speaker": Entity("media_player.speaker", "Speaker"),
    "scene.evening": Entity("scene.evening", "Evening"),
    "sensor.outside": Entity(
        "sensor.outside", "Outside", "mdi:thermometer", "temperature", {"unit_of_measurement": "°C"}
    ),
    "person.anna": Entity("person.anna", "Anna"),
    "weather.home": Entity("weather.home", "Home", attributes={"temperature": 14}),
    # The rest of the 26 domains a tile controls.
    "input_boolean.guests": Entity("input_boolean.guests", "Guests"),
    "script.good_night": Entity("script.good_night", "Good night"),
    "button.doorbell_test": Entity("button.doorbell_test", "Doorbell test"),
    "input_button.feed_cat": Entity("input_button.feed_cat", "Feed cat"),
    "fan.ceiling": Entity("fan.ceiling", "Ceiling fan", attributes={"percentage": 50}),
    "lock.front": Entity("lock.front", "Front door"),
    "binary_sensor.window": Entity("binary_sensor.window", "Window", device_class="window"),
    "sun.sun": Entity("sun.sun", "Sun"),
    "number.volume": Entity("number.volume", "Volume", attributes={"min": 0, "max": 100}),
    "input_number.target": Entity("input_number.target", "Target", attributes={"min": 0, "max": 10}),
    "select.mode": Entity("select.mode", "Mode", attributes={"options": ["eco", "comfort"]}),
    "input_select.scene": Entity("input_select.scene", "Scene", attributes={"options": ["day", "night"]}),
    "vacuum.robot": Entity("vacuum.robot", "Robot"),
    "timer.laundry": Entity("timer.laundry", "Laundry"),
    "alarm_control_panel.home": Entity(
        "alarm_control_panel.home", "Alarm", attributes={"code_format": "number", "supported_features": 3}
    ),
    "alarm_control_panel.shed": Entity("alarm_control_panel.shed", "Shed", attributes={"supported_features": 2}),
    "sensor.humidity": Entity("sensor.humidity", "Humidity", attributes={"unit_of_measurement": "%"}),
    "camera.door": Entity("camera.door", "Door camera"),
    "image.map": Entity("image.map", "Map"),
}
# The 26 domains a tile controls.
TILE_DOMAINS = {
    "light",
    "switch",
    "input_boolean",
    "scene",
    "script",
    "button",
    "input_button",
    "climate",
    "fan",
    "cover",
    "lock",
    "media_player",
    "sensor",
    "binary_sensor",
    "person",
    "sun",
    "weather",
    "number",
    "input_number",
    "select",
    "input_select",
    "vacuum",
    "timer",
    "alarm_control_panel",
    "camera",
    "image",
}
CTX = Context(ENTITIES, {"component.light.entity_component._.state.on": "On"}, "°C")


def _ok(screen: dict) -> None:
    """What every compiled screen must be: accepted, bound, and every verb answered."""
    doc = screen["document"]
    check_document(doc)
    ACTIONS_SCHEMA(screen["actions"])
    # The actions answer every page's verbs, so a tap from any page is answered: this page's are among them.
    assert emit_verbs(doc) - set(PAGE_VERBS) <= set(screen["actions"])
    # Every key a label or class reads is bound or declared; drags write theirs (lvl, vol) and read it back.
    assert state_keys(doc) <= set(screen["bindings"]) | set(screen["state"])


def _part(doc: dict, nid: str) -> dict:
    """A banded screen's part by id: the header's band `head`, the content `grid` (`grid<k>` a page's), `dots`."""
    return next(c for c in doc["root"]["children"] if c.get("id") == nid)


def _node(doc: dict, nid: str) -> dict:
    return next(n for n in _walk(doc["root"]) if n.get("id") == nid)


def _cell_mm(display, rows: int = 1) -> str:
    """A grid tile's height on `display`: `rows` of its shared rows, a pixel short."""
    g = Grid.for_display(display)
    return spec_mod._mm(g.tall(rows) - g.px_mm)


@pytest.mark.parametrize("size", SIZES)
async def test_mixed_spec_compiles_at_every_size(hass, size):
    screen = compile_spec({"title": "Home", "tiles": MIXED}, SIZES[size], CTX)
    _ok(screen)
    parse_bindings(hass, screen["bindings"])
    # Every glass pages by what it shows at once: each entity is on a page.
    pages = [compile_spec({"title": "Home", "tiles": MIXED}, SIZES[size], CTX, page=n) for n in range(screen["pages"])]
    assert sorted(t["index"] for p in screen["placed"] for t in p) == list(range(len(MIXED)))
    # Every page carries the same actions: each page's verbs, and no others.
    verbs = set().union(*(emit_verbs(p["document"]) for p in pages)) - set(PAGE_VERBS)
    assert all(set(p["actions"]) == verbs for p in pages)
    assert screen["pages"] == {"320x240": 5, "480x320": 2, "800x480": 1}[size]
    assert _part(shown(screen["document"], 0), "grid0" if screen.get("local") else "grid")["type"] == "box"
    assert Grid.for_display(SIZES[size]).columns == {"320x240": 1, "480x320": 2, "800x480": 4}[size]
    assert count_nodes(screen["document"]["root"], screen["document"]["components"]) <= SIZES[size].nodes


def test_every_tile_domain_has_a_golden():
    assert len(TILE_DOMAINS) == 26
    assert {e.split(".", 1)[0] for e in ENTITIES} >= TILE_DOMAINS


SCREEN_TILES = {"screen.clock": {"tile": "clock"}, "screen.page": {"tile": "page", "page": 1}}


@pytest.mark.parametrize("entity", sorted([*ENTITIES, *SCREEN_TILES]))
def test_tile_golden(entity):
    """One tile per kind at 480x320; UPDATE_GOLDEN=1 rewrites them after a deliberate change."""
    screen = compile_spec({"tiles": [SCREEN_TILES.get(entity, entity)]}, SIZES["480x320"], CTX)
    _ok(screen)
    got = {k: screen[k] for k in ("document", "bindings", "actions", "state")}
    path = GOLDEN / f"{entity}.json"
    if os.environ.get("UPDATE_GOLDEN"):
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(got, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    assert got == json.loads(path.read_text())


def _name_labels(screen: dict, tid: str) -> list[dict]:
    """The name labels an instance draws: its component's name label with the instance's params applied."""
    doc = screen["document"]
    node = _node(doc, tid)
    params = {**doc["components"][node["type"]].get("params", {}), **node}
    found: list[dict] = []

    def walk(v):
        if isinstance(v, dict):
            if v.get("class") == "name":
                lines = v["max-lines"]
                found.append({**v, "max-lines": params[lines["param"]] if isinstance(lines, dict) else lines})
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(doc["components"][node["type"]]["root"])
    return found


@pytest.mark.parametrize(("size", "lines"), [("800x480", 1), ("320x240", 2), ("480x320", 2)])
def test_a_long_name_wraps_only_where_the_glass_holds_two_lines(size, lines):
    """A one-row tile is 9 mm inside its padding: 47 px at 133 dpi is short of two name lines and the state."""
    tile = {"entity": "switch.coffee", "name": "Espresso machine by the window"}
    screen = compile_spec({"tiles": [tile]}, SIZES[size], CTX)
    _ok(screen)
    assert [n["max-lines"] for n in _name_labels(screen, "t0")] == [lines]
    assert all(n["text-overflow"] == "ellipsis" for n in _name_labels(screen, "t0"))


ROUND = displays.Display(466, 466, 461, shape="round", nodes=200)  # a 1.43" round AMOLED: little room per tile


@pytest.mark.parametrize("display", [*SIZES.values(), ROUND], ids=[*SIZES, "round"])
@pytest.mark.parametrize("name", ["Ceiling", "Wohnzimmerdeckenleuchte", "Schlafzimmer Rollladen links"])
def test_a_name_never_breaks_inside_a_word(display, name):
    """A second name line only where every word of the name fits a line beside the chip; else one line, cut by an
    ellipsis, so a word is never split across two lines ("Ce/il…")."""
    for entity in ("switch.coffee", "light.kitchen"):
        screen = compile_spec({"tiles": [{"entity": entity, "name": name}]}, display, CTX)
        _ok(screen)
        for label in _name_labels(screen, "t0"):
            assert label["text-overflow"] == "ellipsis"
            if label["max-lines"] > 1:
                span = _node(screen["document"], "t0").get("span", 1)
                width = spec_mod.Grid.for_display(display, None).width(span)
                line_px = (width - 2 * spec_mod.TILE_PAD - spec_mod.CHIP_MM - spec_mod.GAP) * display.dpi / 25.4
                assert max(len(w) for w in name.split()) * spec_mod.GLYPH_EM * spec_mod.LABEL_PX <= line_px


def test_a_long_compound_keeps_one_line_where_two_short_words_wrap():
    """At 480x320 a one-cell tile holds "Schlafzimmer" on a line, so the name wraps at its spaces; the 23-letter
    compound fits no line there, so it keeps one, ending in an ellipsis."""

    def lines(name: str) -> list[int]:
        screen = compile_spec({"tiles": [{"entity": "switch.coffee", "name": name}]}, SIZES["480x320"], CTX)
        return [n["max-lines"] for n in _name_labels(screen, "t0")]

    assert lines("Schlafzimmer Rollladen links") == [2]
    assert lines("Wohnzimmerdeckenleuchte") == [1]


def test_a_live_title_takes_two_lines_on_a_tile_tall_enough():
    """A long track title wraps rather than being cut inside a word; the keys under it move down a line then."""
    screen = compile_spec({"tiles": [{"entity": "media_player.speaker", "size": "2x2"}]}, SIZES["480x320"], CTX)
    assert [n["max-lines"] for n in _name_labels(screen, "t0")] == [2]


def test_spec_schema():
    assert SPEC_SCHEMA({"tiles": ["light.a"]})["tiles"] == [{"entity": "light.a"}]
    for bad in (
        {},
        {"tiles": [], "pages": []},
        {"tiles": [{"tile": "lumilang"}]},
        {"tiles": [{"entity": "light.a", "size": "3x3"}]},
        {"tiles": ["not an entity"]},
        {"tiles": [{"name": "no entity"}]},
    ):
        with pytest.raises(vol.Invalid):
            SPEC_SCHEMA(bad)
    assert entity_ids(SPEC_SCHEMA({"pages": [{"tiles": ["light.a"]}, {"tiles": ["sensor.b"]}]})) == {
        "light.a",
        "sensor.b",
    }


def test_pages_and_navigation():
    spec = {"header": "title"}
    spec |= {"pages": [{"title": "Lights", "tiles": ["light.kitchen"]}, {"title": "Media", "tiles": ["scene.evening"]}]}
    first = compile_spec(spec, SIZES["480x320"], CTX)
    second = compile_spec(spec, SIZES["480x320"], CTX, page=1)
    assert (first["pages"], first["page"], second["page"]) == (2, 0, 1)
    # One document holds both pages; the page shown is local state the panel turns itself.
    assert first["document"] == second["document"] and first["local"] is True
    assert (first["state"]["page"], second["state"]["page"]) == (0, 1)
    # The header is the page's title alone: a swipe turns the page on the panel, no key in the header takes a row.
    header = _part(shown(second["document"], 1), "head")
    assert [c.get("text") for c in header["children"]] == ["Media"]
    assert not [n for n in _walk(header) if "on" in n]
    assert "page.show" in emit_verbs(second["document"])
    _ok(second)


def test_pages_that_do_not_fit_one_document_are_sent_one_at_a_time():
    """The pages together past the panel's widget budget: each page is its own document again, and says why."""
    spec = {"pages": [{"title": "A", "tiles": ["light.kitchen"] * 3}, {"title": "B", "tiles": ["light.kitchen"] * 3}]}
    one = compile_spec(spec, displays.Display(480, 320, 165, nodes=200), CTX)
    assert one["local"] is True and "why" not in one
    nodes = count_nodes(one["document"]["root"], one["document"]["components"])
    tight = displays.Display(480, 320, 165, nodes=nodes - 1)
    first, second = (compile_spec(spec, tight, CTX, page=n) for n in (0, 1))
    assert first["local"] is False and "widgets" in first["why"] and "page" not in first["state"]
    assert (first["document"]["id"], second["document"]["id"]) == ("ha_a_1", "ha_a_2")
    assert compile_spec(spec, displays.Display(480, 320, 165, nodes=nodes), CTX)["local"] is True


def test_pages_past_the_panels_pool_or_parsed_tree_are_sent_one_at_a_time(monkeypatch):
    """Hidden pages are charged as if built (display-fleet #1445) and parsed in internal RAM (#1448)."""
    spec = {"pages": [{"title": "A", "tiles": ["light.kitchen"] * 3}, {"title": "B", "tiles": ["light.kitchen"] * 3}]}
    glass = displays.Display(480, 320, 165, nodes=200)
    one = compile_spec(spec, glass, CTX)
    doc = one["document"]
    pool = spec_mod._pool(doc["root"], doc["components"])
    assert one["local"] is True and 0 < pool <= spec_mod.POOL_BYTES
    monkeypatch.setattr(spec_mod, "POOL_BYTES", pool - 1)
    assert "pool" in compile_spec(spec, glass, CTX)["why"]
    monkeypatch.undo()
    monkeypatch.setattr(spec_mod, "TREE_VALUES", {True: spec_mod._values(doc) // 2, False: 0})
    tight = compile_spec(spec, glass, CTX)
    assert tight["local"] is False and "values" in tight["why"]


def test_the_mixed_fixture_charges_what_the_panel_does():
    """research/page-navigation.md §3: 193 widgets, ~101 KB of pool, 1,339 parsed values, as the old forms charged;
    the value strings charge less here, and the panel's own figure for them is to be measured on the new engine."""
    doc = json.loads((Path(__file__).parent / "fixtures/mixed_480x320.lumi.json").read_text())
    comps = doc["components"]
    layers = sum(spec_mod._pool(x["root"], comps) + 3 * 416 for x in doc["layers"])
    assert (spec_mod._pool(doc["root"], comps) + layers, spec_mod._values(doc)) == (99982, 1242)


def test_the_dots_show_the_page_and_a_swipe_turns_it():
    spec = {"title": "Kitchen", "tiles": KITCHEN}
    doc = compile_spec(spec, SIZES["480x320"], CTX)["document"]
    dots = _part(doc, "dots")["children"]
    # They show where the screen is; a swipe turns it. A dot to tap would be a 6.5 mm target: a row's worth of band.
    assert [d["class"] for d in dots] == [f"{{floor(page) == {k} ? 'page_dot_on' : 'page_dot'}}" for k in range(2)]
    assert not [d for d in dots if "on" in d] and set(doc["on"]["swipe"]) == {"left", "right"}


def test_a_push_always_differs_from_the_last():
    assert [spec_mod.pushed(2, b) for b in (0, 2.01, 1.99, None)] == [2.01, 2.02, 2.01, 2.01]
    assert all(int(spec_mod.pushed(p, 3.5)) == p for p in range(9))


def test_every_touch_panel_turns_its_pages_on_a_swipe_itself():
    """No round trip (HA-50): the swipe sets the page key and only reports it, whatever the panel announces."""
    spec = {"pages": [{"tiles": ["light.kitchen"]}, {"tiles": ["light.kitchen"]}]}
    new = compile_spec(spec, displays.Display(480, 320, 165, nodes=200), CTX)["document"]["on"]["swipe"]
    assert new["left"] == {"set": {"page": "{floor(page) >= 1 ? 0 : floor(page) + 1}"}, "emit": "page.show"}
    assert new["right"] == {"set": {"page": "{floor(page) <= 0 ? 1 : floor(page) - 1}"}, "emit": "page.show"}


def test_a_page_too_big_for_the_panel_is_split():
    small = displays.Display(320, 240, 167, nodes=20)
    spec = {"title": "All", "header": "title", "tiles": ["light.kitchen"] * 6}
    screen = compile_spec(spec, small, CTX)
    assert screen["pages"] > 1
    last = compile_spec(spec, small, CTX, page=screen["pages"] - 1)
    assert _part(last["document"], "head")["children"][0]["text"] == f"All ({screen['pages']})"
    with pytest.raises(SpecError):
        compile_spec({"tiles": ["media_player.speaker"]}, displays.Display(320, 240, 167, nodes=8), CTX)


def test_round_glass_shows_one_tile_per_page():
    # Five: past them a C3's 800 parsed values no longer hold every page with the header (each its own document).
    screen = compile_spec({"tiles": MIXED[:5]}, displays.BOARDS["gc9a01"], CTX)
    assert screen["pages"] == 5 and screen["local"]
    root = shown(screen["document"], 2)["root"]
    # The time over the tile and the dots under it, each in the inscribed square's margin.
    assert [c.get("id") for c in root["children"]] == ["head", None, "dots"] and root["children"][1]["height"] == "fill"
    assert screen["document"]["components"]["tile"]["root"]["type"] == "col"
    _ok(screen)


@pytest.mark.parametrize("header", ["status", "title", "none", None])
def test_the_header_is_the_time_the_title_or_nothing_and_takes_no_row(header):
    """HA-50: one line in a band inside the glass's top padding; the 3.5" keeps three rows under any of them,
    with the dots in the bottom padding. The time is the panel's own, hidden until its clock is synced."""
    spec = {"title": "Kitchen", "tiles": KITCHEN} | ({"header": header} if header else {})
    screen = compile_spec(spec, SIZES["480x320"], CTX)
    doc = screen["document"]
    head = _part(doc, "head")
    grid = Grid.for_display(SIZES["480x320"], header, titled=header == "title")  # HA-212: air
    assert grid.rows == 3 and screen["pages"] == 2 and _part(doc, "dots")["children"]
    # The time in `title`, the largest role that leaves the three rows; a title in `body`, with room for its air.
    assert head["height"] == spec_mod._mm(grid.top_mm)
    assert grid.head == {"none": "caption", "title": "body"}.get(header, "title")
    if header in ("status", None):
        assert head["children"] == [spec_mod.STATUS] and doc["globals"] == spec_mod.CLOCK_GLOBALS
        assert spec_mod.STATUS["hidden"] == "{g.time.valid == 0}"
    elif header == "title":
        # The page's title on its first screen, numbered from the second: "Page 1" never reads "Page 1 1".
        assert [c["text"] for c in head["children"]] == ["Kitchen", "Kitchen (2)"] and "globals" not in doc
    else:
        assert "children" not in head and "globals" not in doc and grid.top_mm == grid.pad_mm
    _ok(screen)
    with pytest.raises(vol.Invalid):
        SPEC_SCHEMA({"tiles": ["light.a"], "header": "clock"})


def test_a_tile_takes_the_first_free_cell_it_fits():
    # The climate is 2x2: on four columns the sensor after it takes the cell the climate left on the first row.
    spec = {"tiles": ["light.kitchen", "switch.coffee", "cover.blind", "climate.living", "sensor.outside"]}
    (placed,) = compile_spec(spec, SIZES["800x480"], CTX)["placed"]
    assert [(t["index"], t["col"], t["row"]) for t in placed] == [(0, 0, 0), (1, 1, 0), (2, 2, 0), (4, 3, 0), (3, 0, 1)]


def test_a_placed_tile_keeps_its_cell_and_spans_rows_there():
    """HA-50: a tile's `at` is its cell on the first screen of its page; a 2x2 spans two rows there, which a
    `columns` grid cannot. A cell taken or off the grid is the first free one."""
    tiles = [
        {"entity": "light.kitchen", "at": [1, 2]},
        {"entity": "cover.shade", "size": "2x2", "at": [2, 1]},
        {"entity": "switch.coffee", "at": [1, 2]},  # taken: the first free cell
        {"entity": "scene.evening", "at": [9, 9]},  # off this grid
    ]
    screen = compile_spec({"tiles": tiles}, SIZES["800x480"], CTX)
    (placed,) = screen["placed"]
    assert sorted((t["index"], t["col"], t["row"], t["span"], t["rows"]) for t in placed) == [
        (0, 1, 2, 1, 1),
        (1, 2, 1, 2, 3),  # position and tilt: three rows
        (2, 0, 0, 1, 1),
        (3, 1, 0, 1, 1),
    ]
    grid = Grid.for_display(SIZES["800x480"])
    box = _part(screen["document"], "grid")
    shade = next(n for n in box["children"] if n["id"] == "t1")
    x = 2 * (grid.column_mm + 2) + grid.width(2) / 2
    y = 1 * (grid.row_mm + 2) + grid.tall(3) / 2
    assert shade["at"] == [spec_mod._pct(x / grid.width(4) * 100), spec_mod._pct(y / grid.room_mm * 100)]
    assert "scroll" not in box and "columns" not in box
    with pytest.raises(vol.Invalid):
        SPEC_SCHEMA({"tiles": [{"entity": "light.a", "at": [1]}]})


# The editor's Kitchen demo: Blind, Ceiling, Coffee machine, Cooker hood, Counter strip, Kitchen heating.
KITCHEN = ["cover.awning", "light.kitchen", "switch.coffee", "fan.ceiling", "light.kitchen", "climate.living"]


def _pages_placed(spec: dict, size: str) -> list[list[dict]]:
    return compile_spec(spec, SIZES[size], CTX)["placed"]


def _cells(page: list[dict]) -> int:
    return sum(t["span"] * t["rows"] for t in page)


@pytest.mark.parametrize(
    ("size", "pages"),
    # 9 cells (three of the tiles are 2x1) on the 3.5"'s 2x3: 2 pages; the 2.4"'s one column of two rows, where the
    # 2x1s are two rows tall: 5; all on the 7"'s 4x6.
    [("480x320", 2), ("320x240", 5), ("800x480", 1)],
)
def test_the_kitchen_demo_pages_as_few_times_as_its_tiles_allow(size, pages):
    placed = _pages_placed({"title": "Kitchen", "tiles": KITCHEN}, size)
    assert len(placed) == pages
    assert sorted(t["index"] for p in placed for t in p) == list(range(len(KITCHEN)))


def test_the_kitchen_demo_fills_the_first_pages_of_the_3_5_inch():
    placed = _pages_placed({"title": "Kitchen", "tiles": KITCHEN}, "480x320")
    # Blind, hood and heating are one row. Three rows: page 1 is full with four of them, page 2 holds the rest.
    assert [_cells(p) for p in placed] == [6, 3]
    assert [t["index"] for t in placed[0]] == [0, 1, 2, 3]
    # Six one-cell tiles take one full page; a seventh starts another.
    one_cell = ["light.kitchen", "switch.coffee", "scene.evening", "sensor.outside", "light.kitchen", "switch.coffee"]
    assert [_cells(p) for p in _pages_placed({"tiles": one_cell}, "480x320")] == [6]
    assert [_cells(p) for p in _pages_placed({"tiles": [*one_cell, "fan.ceiling"]}, "480x320")] == [6, 2]


PROPERTY_TILES = [
    "light.kitchen",
    {"entity": "light.kitchen", "size": "2x1"},
    "switch.coffee",
    "climate.living",
    "cover.awning",
    "media_player.speaker",
    {"entity": "media_player.speaker", "size": "2x2"},
    "fan.ceiling",
    "sensor.outside",
    {"entity": "cover.shade", "size": "2x2"},
]


@pytest.mark.parametrize("size", ["320x240", "480x320", "800x480"])
@pytest.mark.parametrize("seed", range(16))
def test_a_grid_page_puts_each_tile_in_the_first_free_cell(size, seed):
    """HA-50: each tile in a cell inside the grid, none overlapping, in the first screen with a free cell it fits (the
    tiles before it in spec order already placed). Every page keeps to the widget budget and the sheet limit."""
    import random

    rng = random.Random(seed)
    tiles = [rng.choice(PROPERTY_TILES) for _ in range(rng.randint(3, 14))]
    display = SIZES[size]
    grid = Grid.for_display(display)
    screen = compile_spec({"tiles": tiles}, display, CTX)
    placed = screen["placed"]
    assert sorted(t["index"] for p in placed for t in p) == list(range(len(tiles)))
    for n in range(len(placed)):
        doc = compile_spec({"tiles": tiles}, display, CTX, page=n)["document"]
        assert count_nodes(doc["root"], doc.get("components") or {}) <= display.nodes
        assert len(doc.get("layers") or []) <= spec_mod.MAX_SHEETS

    def cells(t: dict) -> set[tuple[int, int]]:
        return {(t["col"] + x, t["row"] + y) for x in range(t["span"]) for y in range(t["rows"])}

    for page in placed:
        taken: set[tuple[int, int]] = set()
        for t in page:
            assert t["col"] + t["span"] <= grid.columns and t["row"] + t["rows"] <= grid.rows
            assert not cells(t) & taken
            taken |= cells(t)
    # Where the budget does not bind, a tile is on a later screen only because no earlier one had room for it then.
    roomy = displays.Display(display.w, display.h, display.dpi, nodes=10_000)
    placed = compile_spec({"tiles": tiles}, roomy, CTX)["placed"]
    on = {t["index"]: (n, t) for n, p in enumerate(placed) for t in p}
    for index, (n, t) in on.items():
        for earlier in placed[:n]:
            taken = set().union(*(cells(u) for u in earlier if u["index"] < index))
            fits = [
                (c, r)
                for c in range(grid.columns - t["span"] + 1)
                for r in range(grid.rows - t["rows"] + 1)
                if not cells({**t, "col": c, "row": r}) & taken
            ]
            assert not fits, (seed, index, n)
    assert compile_spec({"tiles": tiles}, roomy, CTX)["placed"] == placed


def test_a_paged_screen_shows_where_it_is():
    spec = {"title": "Kitchen", "tiles": KITCHEN}
    for n in range(2):
        doc = shown(compile_spec(spec, SIZES["480x320"], CTX, page=n)["document"], n)
        dots = doc["root"]["children"][-1]
        assert dots["id"] == "dots" and len(dots["children"]) == 2
        assert [d["class"] for d in dots["children"]] == ["page_dot_on" if k == n else "page_dot" for k in range(2)]
        assert {"page_dot", "page_dot_on"} <= set(doc["classes"])
        check_document(doc)
    one = compile_spec({"tiles": ["light.kitchen"]}, SIZES["480x320"], CTX)["document"]
    # One screen: its dots' band is empty, kept so the grid is the same as a paged screen's.
    assert "page_dot" not in one["classes"] and "children" not in _part(one, "dots")
    # Past eight pages the dots become a count.
    many = compile_spec({"tiles": ["light.kitchen"] * 20}, SIZES["320x240"], CTX, page=2)["document"]
    assert [c["text"] for c in shown(many, 2)["root"]["children"][-1]["children"]] == ["3 / 10"]


def test_the_dots_of_an_empty_page_stay_at_the_foot():
    """Its text takes the grid's room; the dots stood right under the text, in the middle of the glass.  @req HA-60"""
    spec = {"pages": [{"tiles": ["light.kitchen"]}, {"tiles": []}]}
    doc = shown(compile_spec(spec, SIZES["480x320"], CTX, page=1)["document"], 1)
    _, note, dots = doc["root"]["children"]
    assert note["height"] == "fill" and note["children"][0]["text"]
    assert dots["id"] == "dots" and len(dots["children"]) == 2
    check_document(doc)


@pytest.mark.parametrize("theme", ["ha", "ha_dark", "ha_light", "panel", "seed"])
def test_themes(theme):
    doc = compile_spec({"tiles": ["light.kitchen"], "theme": theme}, SIZES["480x320"], CTX)["document"]
    tile = doc["classes"]["tile"]
    assert tile["background-color"] == "surface-1"  # the panel takes the colours as a theme (UI-61)
    assert ("border-width" in tile) == theme.startswith("ha")  # HA's ha-card hairline, light and dark


def test_lumilang_tile_passes_through():
    node = {"type": "button", "id": "hi", "text": "Hi", "on": {"tap": "hi.tap"}}
    spec = {"tiles": [{"tile": "lumilang", "node": node, "actions": {"hi.tap": [{"action": "script.turn_on"}]}}]}
    screen = compile_spec(spec, SIZES["480x320"], CTX)
    assert screen["actions"] == {"hi.tap": [{"action": "script.turn_on"}]}
    # Nothing answers its tap: a warning on its tile (display-fleet HA-12), never a refusal (HA-13).
    dead = compile_spec({"tiles": [{"tile": "lumilang", "node": node}]}, SIZES["480x320"], CTX)["dead"]
    assert dead == [{"part": "control", "name": "hi.tap", "index": 0}]


def test_grid():
    assert Grid.for_display(SIZES["320x240"]).columns == 1
    assert Grid.for_display(displays.BOARDS["gc9a01"]).focus


async def test_context_reads_names_and_translated_states(hass):
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen light", "icon": "mdi:ceiling-light"})
    ctx = await async_context(hass, SPEC_SCHEMA({"tiles": ["light.kitchen", "light.gone"]}))
    assert ctx.entity("light.kitchen").name == "Kitchen light"
    assert ctx.entity("light.gone").name == "Gone"
    assert ctx.labels("light", None)["on"] == "On"


def test_display_resolution():
    board = displays.BOARDS["dlc35010r"]
    announce = {"model": "dlc35010r"}
    assert displays.resolve(announce) == board
    assert displays.resolve({"model": "esp32c3"}) == displays.BOARDS["esp32c3"]
    assert displays.resolve({}) == displays.DEFAULT
    glass = displays.resolve({**announce, "display": {"w": 800, "h": 480, "dpi": 133, "shape": "rect"}})
    assert (glass.w, glass.nodes) == (800, board.nodes)
    assert displays.resolve(announce, "gc9a01").shape == "round"
    assert displays.resolve(announce, {"w": 100, "h": 100, "dpi": 100, "shape": "round"}).w == 100
    assert displays.resolve({"display": {"w": "x"}}) == displays.DEFAULT


def test_display_from_the_dev18_announce():
    """DEV-18's announce: `display` is the glass, `board` (when stored) picks the widget budget."""
    glass = {"w": 320, "h": 240, "dpi": 167, "shape": "rect", "touch": False, "color": "mono"}
    d = displays.resolve({"model": "esp32c3", "display": glass})
    assert (d.w, d.h, d.dpi, d.touch, d.color, d.nodes) == (320, 240, 167, False, "mono", 100)
    assert displays.resolve({"model": "esp32c3", "board": "dlc35010r", "display": glass}).nodes == 200


def test_a_larger_budget_leaves_a_page_that_fitted_as_it_was():  # @req HA-306
    """A browser panel's new figure joins what was split; a page arranged by hand keeps its tiles, places and order."""
    pages = [
        {"title": "A", "tiles": [{"entity": "light.kitchen", "size": "2x1"}, {"entity": "switch.fan"}]},
        {"title": "B", "tiles": [{"entity": "climate.living"}, {"entity": "lock.front"}, {"entity": "cover.shade"}]},
    ]
    glass = displays.Display(1280, 800, 96)
    small, large = (compile_spec({"pages": pages}, replace(glass, nodes=n), CTX) for n in (100, 200))
    assert small["placed"] == large["placed"] and len(large["placed"]) == 2


# Each control, as the component and the verbs it answers.
CONTROLS = {
    "light.kitchen": ("2x1", "dimmer_more", {"tap", "lvl", *(f"c{i}" for i in range(9))}),
    "climate.living": (None, "climate", {"sp", "o0", "o1", "o2"}),
    "cover.shade": (None, "blind", {"tap", "lvl", "tilt"}),
    "cover.awning": (None, "dimmer", {"tap", "lvl"}),
    "fan.ceiling": (None, "dimmer", {"tap", "lvl"}),
    "number.volume": (None, "setting", {"lvl"}),
    "input_number.target": (None, "setting", {"lvl"}),
    "select.mode": (None, "opener", {"o0", "o1"}),
    "input_select.scene": (None, "opener", {"o0", "o1"}),
    "vacuum.robot": (None, "vacuum", {"go", "stop", "dock"}),
    "timer.laundry": (None, "timer", {"pp", "cancel"}),
    "alarm_control_panel.home": (None, "opener", {"disarm", "arm_home", "arm_away"}),
    "alarm_control_panel.shed": (None, "opener", {"disarm", "arm_away"}),
    "lock.front": (None, "tile", {"tap"}),  # Home Assistant asks (HA-103); the sheet is a latch's choice
    "sensor.humidity": ("2x1", "trend", set()),
    "screen.clock": (None, "clock", set()),
    "screen.page": (None, "action", {"tap"}),
}


@pytest.mark.parametrize("entity", sorted(CONTROLS))
def test_each_gap_has_its_control(entity):
    size, component, verbs = CONTROLS[entity]
    tile = dict(SCREEN_TILES.get(entity) or {"entity": entity})
    if size:
        tile["size"] = size
    # Four columns: a 2x1 tile has its feature row below the name (the 3.5"'s compact row is tested below).
    screen = compile_spec({"tiles": [tile]}, SIZES["800x480"], CTX)
    _ok(screen)
    assert _node(screen["document"], "t0")["type"] == component
    assert set(screen["actions"]) == {f"t0.{v}" for v in verbs}


COMPACT = {
    "climate.living": "climate_row",
    "cover.awning": "dimmer_row",
    "fan.ceiling": "dimmer_row",
    "media_player.speaker": "media_row",
    "light.kitchen": "dimmer_more_row",
}


@pytest.mark.parametrize("entity", sorted(COMPACT))
def test_a_2x1_tile_on_two_columns_is_one_row_with_the_same_controls(entity):
    """On the 3.5" (two columns, two rows) a 2x1 tile's feature sits beside its name: one row, no control lost."""
    tile = {"entity": entity, "size": "2x1"}
    wide = compile_spec({"tiles": [tile]}, SIZES["800x480"], CTX)
    screen = compile_spec({"tiles": [tile]}, SIZES["480x320"], CTX)
    _ok(screen)
    node = _node(screen["document"], "t0")
    assert node["type"] == COMPACT[entity]
    assert node["height"] == _cell_mm(SIZES["480x320"]) and screen["placed"][0][0]["span"] == 2
    assert set(screen["actions"]) == set(wide["actions"])
    assert screen["placed"][0][0]["rows"] == 1


GESTURES = ("tap", "hold", "change", "drag-end")


def _emits(action) -> int:
    """How many emits one gesture's action sends: a verb, or a `set` with or without an `emit` beside it."""
    return 1 if isinstance(action, str) else int("emit" in action)


@pytest.mark.parametrize("entity", sorted([*CONTROLS, *ENTITIES]))
def test_one_gesture_is_one_emit(entity):
    """#41: a tile used once fires its device trigger once, so no gesture on it may send two emits."""
    tile = dict(SCREEN_TILES.get(entity) or {"entity": entity})
    if size := CONTROLS.get(entity, (None,))[0]:
        tile["size"] = size
    for node in (n for n in _walk(compile_spec({"tiles": [tile]}, SIZES["480x320"], CTX)["document"]) if "type" in n):
        on = node.get("on", {})
        assert all(_emits(on[g]) <= 1 for g in GESTURES if g in on), node
        if "drag" in node:  # its release is the one report; a tap or change beside it would be a second
            assert not {"tap", "hold", "change"} & set(on), node
        if "checked" in node and "tap" in on:  # the valued tap: the panel sends !checked with this one emit
            assert _emits(on["tap"]) == 1, node


def test_a_sheet_is_a_layer_the_panel_opens_itself():
    screen = compile_spec({"tiles": ["select.mode"]}, SIZES["480x320"], CTX)
    doc = screen["document"]
    (layer,) = doc["layers"]
    assert layer["hidden"] == "{t0.sheet < 1}" and screen["state"]["t0.sheet"] == 0
    assert doc["components"]["opener"]["root"]["on"]["tap"] == {"set": {"sheet": 1}}
    keys = layer["root"]["children"][1]["children"]
    assert [k["text"] for k in keys] == ["eco", "comfort"]
    assert keys[1]["on"]["tap"] == {"set": {"t0.sheet": 0}, "emit": "t0.o1"}
    assert keys[1]["checked"] == "{t0.sel == 1}"
    assert screen["actions"]["t0.o1"][0]["data"] == {"option": "comfort"}
    # The close button is the way out: a tap on the scrim only emits, and a set there would be dropped.
    assert layer["dismiss"] == "button"


def test_a_hold_opens_the_tiles_sheet():
    """HA's button card: a tap toggles, a hold opens more-info, here the tile's own sheet."""
    for size, component in (("480x320", "dimmer_more_row"), ("800x480", "dimmer_more")):
        doc = compile_spec({"tiles": [{"entity": "light.kitchen", "size": "2x1"}]}, SIZES[size], CTX)["document"]
        head = doc["components"][component]["root"]["children"][0]
        assert head["on"] == {"tap": "tap", "hold": {"set": {"sheet": 1}}}


def test_a_page_budgets_for_every_sheet_as_the_panel_does():
    """The panel charges each layer, hidden or not, and a button's label: lumilang_budget.inc's cost_doc."""
    one = compile_spec({"tiles": ["select.mode"]}, SIZES["480x320"], CTX)["document"]
    tile = count_nodes(_node(one, "t0"), one["components"])
    sheet = count_nodes(one["layers"][0]["root"], {}) + 3
    chrome = spec_mod.CHROME["status"]
    # 480x320: two 1x1 tiles fit its glass, so the widget budget alone decides.
    fits = displays.Display(480, 320, 165, nodes=chrome + 2 * (tile + sheet))
    assert compile_spec({"tiles": ["select.mode", "select.mode"]}, fits, CTX)["pages"] == 1
    tight = displays.Display(480, 320, 165, nodes=chrome + 2 * (tile + sheet) - 1)
    assert compile_spec({"tiles": ["select.mode", "select.mode"]}, tight, CTX)["pages"] == 2
    with pytest.raises(SpecError):
        compile_spec({"tiles": ["select.mode"]}, displays.Display(320, 240, 167, nodes=chrome + tile + sheet - 1), CTX)


def test_a_page_leaves_a_layer_free_for_an_alert():
    """lumilangcheck refuses more than 4 layers; three sheets a page, so lumilang.alert always fits."""
    screen = compile_spec({"tiles": ["select.mode"] * 4}, SIZES["800x480"], CTX)
    assert screen["pages"] == 2 and len(screen["document"]["layers"]) == 3


def test_components_are_not_named_like_a_core_type():
    """The panel refuses one (SPEC §6 Components); `slider` did, and rendered its warnings only."""
    assert not set(COMPONENTS) & NODE_TYPES


def test_the_node_count_agrees_with_the_panel():
    """Padded with 193 boxes, the render harness refused this as "a 386-node document" (lumilang_budget.inc)."""
    doc = json.loads((Path(__file__).parent / "fixtures" / "mixed_480x320.lumi.json").read_text())
    layers = sum(count_nodes(x["root"], {}) + 3 for x in doc["layers"])
    assert count_nodes(doc["root"], doc["components"]) + layers == 386 - 193


def test_a_page_tile_goes_to_where_its_spec_page_landed():
    small = displays.Display(320, 240, 167, nodes=20)
    spec = {
        "pages": [
            {"title": "Home", "tiles": [{"tile": "page", "page": 2}, *["light.kitchen"] * 4]},
            {"title": "Evening", "tiles": ["scene.evening"]},
        ]
    }
    screen = compile_spec(spec, small, CTX)
    assert screen["pages"] > 2  # Home was split
    (tap,) = screen["actions"]["t0.tap"]
    # The services' page is the spec's (0-based): page 2 of the spec, wherever its first screen landed.
    assert tap == {"action": "lumilang.page", "data": {"device_id": "{{ device_id }}", "page": 1}}
    assert screen["starts"][1] == screen["pages"] - 1
    evening = compile_spec(spec, small, CTX, design_page=1)
    assert evening["page"] == screen["pages"] - 1
    assert screen["document"]["root"]["children"][1]["children"][0]["name"] == "Evening"
    with pytest.raises(SpecError):
        compile_spec({"tiles": [{"tile": "page", "page": 3}]}, SIZES["480x320"], CTX)
    with pytest.raises(vol.Invalid):
        SPEC_SCHEMA({"tiles": [{"tile": "page"}]})


def _walk(v):
    if isinstance(v, dict):
        yield v
        for x in v.values():
            yield from _walk(x)
    elif isinstance(v, list):
        for x in v:
            yield from _walk(x)


def test_a_panel_without_touch_gets_read_only_tiles_and_turns_its_pages():
    glass = displays.Display(320, 240, 167, nodes=40, touch=False)
    tiles = [*MIXED, "select.mode", "alarm_control_panel.home", "lock.front", {"tile": "page", "page": 1}]
    screen = compile_spec({"title": "Home", "header": "title", "tiles": tiles}, glass, CTX)
    doc = screen["document"]
    _ok(screen)
    assert screen["pages"] > 1 and screen["rotate"] == 10
    assert screen["actions"] == {} and emit_verbs(doc) == set()
    assert "layers" not in doc and "on" not in doc
    nodes = list(_walk(doc))
    assert not [n for n in nodes if n.get("type") == "button" or "drag" in n or "on" in n]
    assert _part(doc, "head")["children"][0]["text"] == "Home"
    # What it reads stays: the setpoint and the state texts.
    on = next(n for n, p in enumerate(screen["placed"]) if any(t["index"] == 2 for t in p))
    third = compile_spec({"title": "Home", "tiles": tiles}, glass, CTX, page=on)
    assert {"t2.sp", "t2.txt"} <= set(third["bindings"]) and emit_verbs(third["document"]) == set()
    assert "rotate" not in compile_spec({"tiles": ["light.kitchen"]}, glass, CTX)
    assert "rotate" not in compile_spec({"title": "Home", "tiles": tiles}, displays.Display(320, 240, 167), CTX)


def test_a_read_only_tile_is_one_row():
    """Without touch nothing can use a feature, so no tile is taller than its name row."""
    tiles = [*MIXED, {"entity": "light.kitchen", "size": "2x1"}, "fan.ceiling", "vacuum.robot", "number.volume"]

    def heights(touch: bool) -> set[str]:
        glass = displays.Display(480, 320, 165, nodes=200, touch=touch)
        pages = compile_spec({"tiles": tiles}, glass, CTX)["pages"]
        docs = [compile_spec({"tiles": tiles}, glass, CTX, page=p)["document"] for p in range(pages)]
        return {n["height"] for d in docs for n in _walk(d["root"]) if re.fullmatch(r"t\d+", n.get("id", ""))}

    assert heights(touch=False) == {_cell_mm(displays.Display(480, 320, 165, nodes=200, touch=False))}
    # With touch, featured tiles are two rows where the grid has room beside them (a 7"); on the 3.5"'s two
    # columns a 2x1 featured tile is one row, its feature beside its name.
    wide = displays.Display(800, 480, 133, nodes=200)
    pages = compile_spec({"tiles": tiles}, wide, CTX)["pages"]
    docs = [compile_spec({"tiles": tiles}, wide, CTX, page=p)["document"] for p in range(pages)]
    tall = _cell_mm(wide, 2)
    assert tall in {n["height"] for d in docs for n in _walk(d["root"]) if re.fullmatch(r"t\d+", n.get("id", ""))}
    assert heights(touch=True) == {_cell_mm(SIZES["480x320"])}


def test_glass_texts_come_in_the_language_given():
    de = json.loads((ROOT / "translations" / "de.json").read_text())["config_panel"]["panel"]
    ctx = Context(ENTITIES, {}, "°C", de)
    assert _label_texts(compile_spec({"tiles": [], "header": "none"}, SIZES["480x320"], ctx)) == [
        "Noch nichts anzuzeigen"
    ]
    ctx.entities = {**ENTITIES, "lock.front": replace(ENTITIES["lock.front"], attributes={"supported_features": 1})}
    lock = compile_spec({"tiles": ["lock.front"]}, SIZES["480x320"], ctx)["document"]["layers"][0]
    assert _label_texts(lock["root"])[0] == "Front door entriegeln?"


def _label_texts(v) -> list:
    return [n["text"] for n in _walk(v) if n.get("type") == "label" and isinstance(n.get("text"), str)]


async def test_texts_follow_ha_language(hass):
    hass.config.language = "de"
    assert (await async_texts(hass))["empty"] == "Noch nichts anzuzeigen"
    hass.config.language = "fr"  # none of ours: English
    assert (await async_texts(hass))["empty"] == "Nothing to show yet"


def test_a_page_without_touch_shows_every_tile_without_scrolling():
    """A page is a fixed grid: every tile in its cells, inside the grid's rows, and nothing scrolls."""
    glass = displays.Display(480, 320, 165, nodes=200, touch=False)
    grid = Grid.for_display(glass)
    first = compile_spec({"title": "Home", "tiles": MIXED}, glass, CTX)
    assert first["pages"] == 2 and grid.rows == 3
    assert all(t["row"] + t["rows"] <= grid.rows for p in first["placed"] for t in p)
    assert not [n for n in _walk(first["document"]["root"]) if "scroll" in n]
    # A touch glass pages the same way (it swipes), with its 2x1 tiles one row tall.
    assert compile_spec({"title": "Home", "tiles": MIXED}, SIZES["480x320"], CTX)["pages"] == 2


@pytest.mark.parametrize("board", sorted(displays.BOARDS))
def test_no_slider_starts_inside_an_edge_swipe_zone(board):
    """A swipe in from a touch glass's edge pages (TOUCH.md, UI-57); a slider under it would take the drag.
    Tiles, the only place sliders are, start past the zone: the grid's inset and a tile's own padding."""
    from custom_components.lumilang import spec as spec_mod

    display = displays.BOARDS[board]
    grid = Grid.for_display(display)
    tiles = [*MIXED, {"entity": "light.kitchen", "size": "2x1"}, {"entity": "cover.shade", "size": "2x2"}]
    pages = compile_spec({"tiles": tiles}, display, CTX)["pages"]
    for n in range(pages):
        doc = compile_spec({"tiles": tiles}, display, CTX, page=n)["document"]
        if not grid.focus:  # the content as wide as the glass less its inset; the bands at least as deep
            content = next(c for c in doc["root"]["children"] if c.get("id", "").startswith("grid"))
            assert content["width"] == spec_mod._mm(grid.width(grid.columns))
            assert min(grid.top_mm, grid.bottom_mm) >= grid.pad_mm
        # No sheet (a layer, drawn edge to edge) holds a slider.
        assert not [x for layer in doc.get("layers") or [] for x in _walk(layer) if x.get("class") == "rail"]
    if display.touch:
        assert grid.pad_mm + spec_mod.TILE_PAD >= spec_mod.EDGE_ZONE


@pytest.mark.parametrize(
    ("entity", "kept"),
    [
        ("light.kitchen", {"t0.lvl"}),  # brightness beside the name, its colour card a sheet still
        ("fan.ceiling", {"t0.lvl"}),
        ("cover.awning", {"t0.lvl"}),
        ("cover.shade", {"t0.lvl"}),  # position; tilt needs a second row
        # Three 9 mm keys would leave the name no room: the tile's tap plays or starts it; the setpoint is its sheet's.
        ("media_player.speaker", {"t0.tap"}),
        ("vacuum.robot", {"t0.tap"}),
        ("climate.living", {"t0.sp"}),
    ],
)
def test_a_one_row_glass_keeps_a_tiles_feature_beside_its_name(entity, kept):
    """A glass of one grid row (a 2.4" strip): a featured tile goes one row, its feature beside its name where the
    name keeps NAME_MIN_MM, before it's made smaller and loses the feature."""
    glass = ONE_ROW
    screen = compile_spec({"tiles": [{"entity": entity, "size": "2x1"}]}, glass, CTX)
    assert kept <= set(screen["actions"]), sorted(screen["actions"])
    (tile,) = screen["placed"][0]
    assert tile["rows"] == 1 and tile.get("short")


# A 2.4"'s width over one grid row: 320x180 at 167 dpi.
ONE_ROW = displays.Display(320, 180, 167)
assert Grid.for_display(ONE_ROW).rows == 1

NONTOUCH_SPEC = {
    "pages": [
        {
            "title": "Home",
            "tiles": [
                *MIXED,
                {"entity": "light.kitchen", "size": "2x1"},
                {"entity": "cover.shade", "size": "2x2"},
                "fan.ceiling",
                "vacuum.robot",
                "number.volume",
            ],
        },
        {"title": "Evening", "tiles": ["scene.evening", "lock.front"]},
    ]
}


def test_a_glass_without_touch_is_sent_every_page_in_spec_order():
    """nm-epd-420 (e-paper, no touch): every page, frozen. Touch paging, the dots, the edge inset and the one-row
    tiles leave it alone: it rotates its pages in spec order. Since the tiles' tint classes went (745 values parsed,
    under 800), every page is one document it turns itself, where it was a document a page."""
    golden = json.loads((GOLDEN / "nontouch_nm-epd-420.json").read_text())
    glass = displays.BOARDS["nm-epd-420"]
    first = compile_spec(NONTOUCH_SPEC, glass, CTX)
    got = {"pages": first["pages"], "titles": first["titles"], "screens": []}
    for n in range(first["pages"]):
        s = compile_spec(NONTOUCH_SPEC, glass, CTX, page=n)
        got["screens"].append({k: s[k] for k in ("document", "bindings", "state", "page")})
    if os.environ.get("UPDATE_GOLDEN"):
        (GOLDEN / "nontouch_nm-epd-420.json").write_text(
            json.dumps(got, indent=1, ensure_ascii=False, sort_keys=True) + "\n"
        )
        golden = got
    assert json.loads(json.dumps(got)) == golden


def test_a_lit_tile_is_its_states_colour_with_the_glyph_in_the_grounds():
    """One state colour logic, the `ha` library tile's: the circle whole in the state's colour, the glyph `bg` on it."""
    doc = compile_spec({"tiles": ["light.kitchen"]}, displays.BOARDS["dlc35010r"], CTX, "panel")["document"]
    assert doc["classes"]["tone_light"] == {"background-color": "light"}
    assert doc["classes"]["lit"] == {"color": "bg"}
    assert not [c for c in doc["classes"] if c.startswith("tint_")]


@pytest.mark.parametrize("entity", ["climate.living", "media_player.speaker", "vacuum.robot", "light.kitchen"])
def test_a_round_face_shows_a_featured_tile_plain(entity):
    """Nothing fits below the name on a 1.28" disc: the tile's tap does it, or its sheet; no node is clipped."""
    screen = compile_spec({"tiles": [{"entity": entity, "size": "2x1"}]}, displays.BOARDS["gc9a01"], CTX)
    node = _node(screen["document"], "t0")
    assert COMPONENTS[node["type"]]["root"]["type"] == "row", node["type"]  # stacked on the face: name under icon


def test_a_thermostat_with_no_room_for_its_keys_has_them_in_its_sheet():
    glass = ONE_ROW
    screen = compile_spec({"tiles": [{"entity": "climate.living", "size": "2x1"}]}, glass, CTX)
    assert next(n for n in _walk(screen["document"]["root"]) if n.get("id") == "t0")["type"] == "thermostat_more"
    keys = [n for layer in screen["document"]["layers"] for n in _walk(layer) if n.get("id") in ("t0s_dn", "t0s_up")]
    assert [k["on"]["tap"]["emit"] for k in keys] == ["t0.sp", "t0.sp"] and "t0.sp" in screen["actions"]


@pytest.mark.parametrize(("board", "beside"), [("dlc35010r", True), ("esp32_2432s024", False)])
def test_keys_sit_beside_a_name_only_where_the_name_keeps_its_room(board, beside):
    glass = displays.BOARDS[board]
    width = spec_mod.Grid.for_display(glass).width(2 if board == "dlc35010r" else 1)
    assert spec_mod._beside("media", width) is beside


def test_a_screen_title_is_numbered_from_the_second_screen_on():
    assert [spec_mod._part("Page 1", k) for k in (1, 2, 3)] == ["Page 1", "Page 1 (2)", "Page 1 (3)"]
    assert [spec_mod._part(None, k) for k in (1, 2)] == ["1", "2"]


@pytest.mark.parametrize("size", ["480x320", "800x480"])
def test_a_drawn_tile_asks_for_no_more_rows_than_the_glass_has(size):  # @req HA-160
    """A `tile: lumilang` of more rows than the glass shows would be cut at its bottom: it gets the glass's rows."""
    raw = {"tile": "lumilang", "rows": 12, "node": {"type": "label", "text": "porch"}}
    glass = SIZES[size]
    screen = compile_spec({"tiles": [raw, "switch.coffee"]}, glass, CTX)
    (node,) = [n for n in _walk(screen["document"]) if n.get("text") == "porch"]
    assert float(node["height"].removesuffix("mm")) <= Grid.for_display(glass).room_mm


@pytest.mark.parametrize("card", ["one", "pages"])
@pytest.mark.parametrize("header", ["status", "none"])
def test_a_cards_rows_are_never_lower_than_a_tile(card: str, header: str) -> None:
    """The icon and both lines of text stand whole at every height of a dashboard card.  @req HA-115"""
    least = spec_mod.CHIP_MM + 2 * spec_mod.TILE_PAD
    for rows in range(2, 13):
        for frame in (0, 2, 8):  # px a theme's frame takes
            glass = displays.Display(498, rows * 64 - 8 - frame, 119, nodes=200, card=card)
            grid = Grid.for_display(glass, header)
            assert grid.row_mm >= least or grid.rows == 1, (rows, frame, grid.rows, grid.row_mm)
            assert grid.tall(grid.rows) + grid.top_mm + grid.bottom_mm <= glass.mm[1] + 1e-6


def test_five_tiles_stay_on_one_card_of_five_rows() -> None:
    """The five tiles of a 480x320 design, a thermostat among them, share one page of their card.  @req HA-115"""
    tiles = [{"entity": e} for e in ("light.kitchen", "switch.coffee", "cover.blind", "scene.evening")]
    screen = SPEC_SCHEMA({"pages": [{"title": "Home", "tiles": [*tiles, {"entity": "climate.living"}]}]})
    assert compile_spec(screen, displays.Display(498, 310, 119, nodes=200, card="one"), CTX)["pages"] == 1
