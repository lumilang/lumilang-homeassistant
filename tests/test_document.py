"""The `flow` layout: a design as one document for every touch screen.  @req HA-311"""

from __future__ import annotations

import asyncio
import copy
from dataclasses import replace
import itertools
import json
import os
from pathlib import Path
import random
import re
from typing import Any
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
import voluptuous as vol
import yaml

from custom_components.lumilang import (
    display as displays,
    document as documents,
    library,
    picture_sources,
    spec as specs,
    tiles as builders,
)
from custom_components.lumilang.bindings import async_values, parse_bindings
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS, ControlsAsked, PicturesAsked, pages_of
from custom_components.lumilang.lumilang import check_document, emit_verbs, state_keys
from custom_components.lumilang.panel import ACTIONS_SCHEMA
from custom_components.lumilang.repairs import BindingsFlow
from custom_components.lumilang.spec import SPEC_SCHEMA, Context, SpecError, async_context, compile_spec

from . import documents as drawn
from .conftest import ANNOUNCE, fire
from .test_spec import CTX

CAPS = frozenset({*library.CAPS, "mdi"})
BOARDS = {
    "c3": replace(displays.BOARDS["esp32c3"], caps=CAPS),
    "seven": replace(displays.BOARDS["esp32_8048s070c"], caps=CAPS),
    "three": replace(displays.BOARDS["esp32s3"], caps=CAPS),
    "wall": displays.Display(1280, 800, 170, nodes=200, caps=CAPS),
    "small": displays.Display(320, 240, 143, nodes=200, caps=CAPS),  # a 2.8": regular, with no room for three rows
    "tab5": displays.Display(1280, 720, 294, nodes=200, caps=CAPS),
    "upright": displays.Display(480, 800, 133, nodes=200, caps=CAPS),
}
CELSIUS = {"unit_of_measurement": "°C", "device_class": "temperature"}
HEATING = {"min_temp": 7, "max_temp": 30, "target_temp_step": 0.5, "hvac_modes": ["off", "heat"]}
DIMS = {"supported_color_modes": ["brightness"], "color_mode": "brightness"}
HOME = {
    "light.ceiling": ("on", DIMS | {"brightness": 163, "friendly_name": "Deckenlampe"}),
    "light.desk": ("off", DIMS | {"friendly_name": "Schreibtisch"}),
    "sensor.outside": ("4.2", CELSIUS | {"friendly_name": "Außen"}),
    "sensor.humidity": ("47", {"unit_of_measurement": "%", "device_class": "humidity", "friendly_name": "Feuchte"}),
    "climate.living": (
        "heat",
        HEATING
        | {"friendly_name": "Heizung", "temperature": 21, "current_temperature": 20.5, "hvac_action": "heating"},
    ),
    "light.kitchen": ("on", DIMS | {"brightness": 102, "friendly_name": "Küche"}),
    "sensor.power": ("1234567.8", {"unit_of_measurement": "W", "friendly_name": "Verbrauch"}),
    "climate.kitchen": (
        "off",
        HEATING
        | {"friendly_name": "Heizung Küche", "temperature": None, "current_temperature": 19, "hvac_action": "off"},
    ),
}  # fmt: skip
SPEC: dict[str, Any] = {
    "layout": "flow",
    "header": "title",
    "pages": [
        {
            "title": "Wohnzimmer",
            "tiles": [
                {"entity": "light.ceiling", "size": "2x1"},
                "sensor.outside",
                "sensor.humidity",
                "climate.living",
                "light.desk",
            ],
        },
        {"title": "Küche", "tiles": ["light.kitchen", "sensor.power", "climate.kitchen"]},
    ],
}


async def _screens(
    hass: HomeAssistant, spec: dict[str, Any], language: str = "de", page: int = 0
) -> dict[str, dict[str, Any]]:
    hass.config.language = language
    for entity_id, (state, attributes) in HOME.items():
        hass.states.async_set(entity_id, state, attributes)
    ctx = await async_context(hass, spec)
    return {name: compile_spec(spec, board, ctx, page=page) for name, board in BOARDS.items()}


def _values(hass: HomeAssistant, screen: dict[str, Any]) -> dict[str, Any]:
    return async_values(hass, parse_bindings(hass, screen["bindings"]))


async def _drawn_from(hass: HomeAssistant, out: str) -> None:
    """What the pictures of today's grid and the new design are drawn from, by hand: FLOW_OUT=<folder>."""
    for kind, layout in (("new", "flow"), ("today", "grid")):
        for page in (0, 1):
            for name, screen in (await _screens(hass, {**SPEC, "layout": layout}, page=page)).items():
                data = {"document": screen["document"], "state": {**screen["state"], **_values(hass, screen)}}
                Path(out, f"{kind}-{name}-{page}.json").write_text(json.dumps(data, ensure_ascii=False))  # noqa: ASYNC240


PAGES = {  # the tiles of each page, by their place in the design
    **{name: [[0], [1, 2], [3], [4], [5, 6], [7]] for name in ("c3", "small")},
    "three": [[0, 1, 2, 3], [4], [5, 6, 7]],
    **{name: [[0, 1, 2, 3, 4], [5, 6, 7]] for name in ("seven", "tab5", "upright")},
    "wall": [[0, 1, 2, 4, 3], [5, 6, 7]],  # the lamp is beside the heating
}


async def test_every_screen_gets_its_own_places_of_one_document(hass: HomeAssistant) -> None:
    if out := os.environ.get("FLOW_OUT"):
        await _drawn_from(hass, out)
    screens = await _screens(hass, SPEC)
    first = screens["three"]
    ACTIONS_SCHEMA(first["actions"])
    assert not first["dead"]
    pages = {}
    for name, screen in screens.items():
        document = screen["document"]
        check_document(document)
        assert not re.search(
            rf'"({"|".join(documents.SHAPES.keys() - {"portrait"})})": ', json.dumps(document["root"])
        ), name
        assert screen["bindings"] == first["bindings"] and screen["actions"] == first["actions"]
        pages[name] = [[t["index"] for t in page] for page in screen["placed"]]
        assert screen["local"] and screen["state"]["last"] == screen["pages"] - 1  # the panel turns them itself
        assert not emit_verbs(document) - set(first["actions"]) - {"page.show", "page.next", "page.prev"}
        unfed = state_keys(document) - set(first["bindings"]) - set(screen["state"])
        assert all(key.endswith(".busy") for key in unfed)  # never sent for a reading: it has nothing to wait for
    assert pages == PAGES, pages


# Columns, rows, and rows where a page has two columns (0: as many): a switch, a lamp, a chart, a list, a high drawing.
KINDS = ((1, 1, 0), (1, 1, 0), (2, 2, 1), (2, 2, 0), (2, 3, 0), (1, 2, 0))


@pytest.mark.parametrize("shape", documents.SHAPES)
def test_every_tile_stands_in_cells_of_its_own_on_one_page(shape: str) -> None:
    rng, (columns, lines) = random.Random(shape), documents.SHAPES[shape]
    for _ in range(300):
        sizes = [rng.choice(KINDS) for _ in range(rng.randint(1, 20))]
        for k in sorted(rng.sample(range(len(sizes)), rng.randint(0, 2) % len(sizes)), reverse=True):
            sizes.insert(k, (1, 0, 0))  # a heading
        headed = not all(rows for _, rows, _ in sizes)  # then in order, in half rows; else a tile may fill a gap
        cells = None if headed else [rng.choice([None, [rng.randint(0, 5), rng.randint(0, 5)]]) for _ in sizes]
        form = rng.choice([None, "wide", "tall", "list", "one"])
        places = documents.arrange(sizes, shape, cells, fill := rng.random() < 0.3, form=form)
        most = max(p.page for p in places)
        assert {p.page for p in places} - {documents.GONE} == {*range(most + 1)}
        headed = headed and lines > 2  # two rows are for two tiles, not for a heading
        sizes, places = zip(*[x for x in zip(sizes, places, strict=True) if x[1].page != documents.GONE], strict=True)
        held = [(p.page, p.col + x, p.row + y) for p in places for x in range(p.span) for y in range(p.rows)]
        assert len(held) == len(set(held))
        for p in places:
            assert p.col + p.span <= columns and p.row + p.rows <= p.of <= lines * (1 + headed)
            assert fill or (p.span, p.rows) == p.seat
        under = (0, 0)
        for (_, rows, _), a, b in zip(sizes, places, places[1:], strict=False):
            assert (a.page, a.row) >= under  # after its heading
            if not rows:
                under = (a.page, a.row)
                assert (b.page, b.row, b.col) == (a.page, a.row + 1, 0)  # which is never alone


def test_a_tile_keeps_the_cell_it_was_given_and_the_others_go_around_it() -> None:  # @req HA-50
    small, wide = (1, 1, 0), (2, 2, 1)
    at = lambda *a, **k: [(p.page, p.col, p.row, p.span, p.rows) for p in documents.arrange(*a, **k)]  # noqa: E731
    assert at([small, small, wide], "4x6", [[2, 3], None, [1, 1]]) == [
        (0, 2, 3, 1, 1),
        (0, 0, 0, 1, 1),
        (0, 1, 1, 2, 2),
    ]
    assert at([small, small], "4x6", [[1, 1], [1, 1]]) == [
        (0, 1, 1, 1, 1),
        (0, 0, 0, 1, 1),
    ]  # taken: the first free one
    assert at([small], "regular", [[3, 5]]) == [(0, 0, 0, 1, 1)]  # a smaller screen has no such cell
    # filled: as many rows as the tiles take, each grown to the right, then down, over what is free
    assert at([wide, small, small], "4x6", fill=True) == [(0, 0, 0, 2, 2), (0, 0, 2, 1, 1), (0, 1, 2, 1, 1)]
    assert at([small], "4x6", fill=True) == [(0, 0, 0, 4, 1)]


def test_the_editor_arranges_as_the_document() -> None:
    """The browser's copy (frontend/src/model/layout.ts `arrange`) is checked against the same file."""
    rng, cases = random.Random(1), []
    boards = {"compact": (48, 36), "regular": (74, 50), "4x6": (153, 92), "portrait": (50, 74), "round": (32, 32)}
    boards |= {"2x10": (92, 153), "1x1": (30, 22), "tiny": (41, 18), "6x9": (215, 135)}
    for shape, mm in boards.items():
        screen = displays.Display(*(10 * x for x in mm), 254, shape="round" if shape == "round" else "rect")
        assert documents.size_class(screen) == shape
        for n in (0, 1, 2, 3, 5, 8, 13, 20):
            sizes = [rng.choice(KINDS) for _ in range(n)]
            cells = [rng.choice([None, None, [rng.randint(0, 3), rng.randint(0, 3)]]) for _ in sizes]
            for how in ({"fill": n % 2 == 1}, {"form": "wide"}, {"form": "tall"}, {"form": "list"}, {"form": "one"}):
                places = documents.arrange(sizes, shape, cells, **how)
                said = [[p.page, p.col, p.row, p.span, p.rows, p.cols, p.of, *p.seat] for p in places]
                cases.append({"mm": mm, "round": shape == "round", "sizes": sizes, "at": cells, **how, "places": said})
            if n:
                keyed = [(2, 2, 0), *[(1, 1, 0)] * n]
                places = documents.arrange(keyed, shape, keys=True)
                said = [[p.page, p.col, p.row, p.span, p.rows, p.cols, p.of, *p.seat] for p in places]
                case = {"mm": mm, "round": shape == "round", "sizes": keyed, "at": [None] * (n + 1)}
                cases.append({**case, "keys": True, "places": said})
    said = json.dumps(cases) + "\n"
    path = Path(__file__).parent / "fixtures/arranged.json"
    if os.environ.get("WRITE"):
        path.write_text(said)
    assert path.read_text() == said


def test_the_editor_knows_a_tiles_rows_before_the_answer() -> None:
    """Its copy (frontend/src/model/tiles.ts `shape`) says the same of every device of the example house, so that a
    design laid out in the browser does not change when Home Assistant answers.  @req HA-315"""
    fixtures = Path(__file__).parent / "fixtures"
    house = json.loads((fixtures / "browser_compiler.json").read_text())["states"]
    ents = {s["entity_id"]: builders.Entity(s["entity_id"], "S", attributes=s["attributes"]) for s in house}
    wanted = [{"tile": "clock", "size": "2x2"}, {"tile": "clock"}, {"tile": "energy"}, {"tile": "energy_today"}]
    for e in ents:
        for more in ({}, {"features": []}, {"tap": "none"}):
            wanted += [{"entity": e, "size": size, **more} for size in builders.SIZES]
    cases = []
    for tile in wanted:
        spec = {"layout": "flow", "pages": [{"tiles": [tile, {"tile": "clock"}]}]}  # one alone has its page to itself
        part = documents.settle(SPEC_SCHEMA(spec), Context(ents))["parts"]["t0"]
        cases.append([tile, part["rows"], part["low"]])
    said, path = json.dumps(cases) + "\n", fixtures / "rows.json"
    if os.environ.get("WRITE"):
        path.write_text(said)
    assert path.read_text() == said


MARKED = {  # design pages whose marks the editor lays over the document: a page with tiles, one more, an empty one
    "two": [
        {"tiles": ["light.ceiling", "light.desk", "climate.living"]},
        {"tiles": ["sensor.outside", "light.kitchen"]},
    ],
    "empty": [{"tiles": ["light.ceiling"]}, {"tiles": []}],
}


async def test_the_editor_finds_a_page_in_the_document(hass: HomeAssistant) -> None:
    """frontend/test/flow.test.ts lays its marks over these documents, each page of each."""
    cases = []
    for pages in MARKED.values():
        for name in ("three", "small", "seven", "upright"):
            page, last = 0, 0
            while page <= last:
                screen = (await _screens(hass, {"layout": "flow", "pages": pages}, page=page))[name]
                root = documents.resolved(screen["document"], BOARDS[name])["root"]
                last = screen["pages"] - 1
                tiles = [t["index"] for t in screen["placed"][page]]
                cases.append({"page": page, "shape": screen["shape"], "tiles": tiles, "root": root})
                page += 1
    said = json.dumps(cases, ensure_ascii=False) + "\n"
    path = Path(__file__).parent / "fixtures/marked.json"
    if os.environ.get("WRITE"):
        path.write_text(said)
    assert path.read_text() == said


def _asked(rng: random.Random, tile: dict[str, Any]) -> dict[str, Any]:
    """The tile after one change in the editor: a setting given, or taken back."""
    key = rng.choice(["size", "name", "icon", "features", "tap"])
    values = {"size": ["1x1", "2x1", "2x2"], "name": ["Licht", "x"], "icon": ["mdi:lamp"], "tap": ["toggle", "none"]}
    value = rng.choice(values[key]) if key in values else rng.sample(list(builders.OPTIONAL_PARTS), rng.randint(0, 2))
    return {k: v for k, v in tile.items() if k != key} | ({key: value} if rng.random() < 0.8 else {})


@pytest.mark.parametrize("seed", range(20))
def test_what_the_editor_did_is_never_by_hand(seed: int) -> None:
    """Every kind of tile, set, moved, added and removed in any order, and saved each time."""
    rng, ctx = random.Random(seed), drawn.context(None)
    some = [[{"entity": e} for e in rng.sample(sorted(ctx.entities), 4)] for _ in range(2)]
    own: dict[str, Any] = {}
    for _ in range(12):
        for entity in rng.sample(sorted(ctx.entities), 5):
            ctx.entities[entity].state = rng.choice(["on", "off", "unavailable", "5"])
        pages = [{"tiles": copy.deepcopy(p)} for p in some]
        saved = json.loads(json.dumps(documents.settle(SPEC_SCHEMA({"layout": "flow", "pages": pages, **own}), ctx)))
        own = {k: saved[k] for k in (*documents.OWN, "frame")}
        assert not documents.by_hand(saved)
        page = rng.choice(some)
        match rng.choice(["set", "set", "set", "add", "move", "remove"]):
            case "set" if page:
                k = rng.randrange(len(page))
                page[k] = _asked(rng, page[k])
            case "add":
                page.insert(rng.randint(0, len(page)), {"entity": rng.choice(sorted(ctx.entities))})
            case "move" if page:
                rng.choice(some).append(page.pop(0))
            case "remove" if page:
                page.pop()


async def test_words_and_readings_are_those_of_the_grid(hass: HomeAssistant) -> None:
    new, grid = [(await _screens(hass, {**SPEC, "layout": k}))["seven"] for k in ("flow", "grid")]
    values, old = _values(hass, new), _values(hass, grid)
    for key in [k for k in old if k not in values]:  # a number stands apart from its words
        tid = key.removesuffix(".txt")
        if f"{tid}.num" in values:
            parts = [values.pop(f"{tid}.{k}") for k in ("num", "unit")]
            values[key] = " ".join(p for p in parts if p)
        else:
            now, mode = (values.pop(f"{tid}.{k}") for k in ("now", "mode"))
            values[key] = f"{mode.removeprefix('· ')} · {now}"
    assert values == old


async def test_a_target_of_half_a_degree_is_shown_as_it_is_set(hass: HomeAssistant) -> None:  # @req HA-50
    for target in (20.5, 21.5, 20):
        for name, screen in (await _screens(hass, {"layout": "flow", "tiles": ["climate.living"]})).items():
            state = hass.states.get("climate.living")
            hass.states.async_set("climate.living", "heat", {**state.attributes, "temperature": target})
            assert _values(hass, screen)["t0.sp"] == target, name
            assert "round(abs(sp) * 100)" in json.dumps(screen["document"]), name


async def test_a_reading_that_is_no_number_is_words_and_a_player_always_has_its_key(hass: HomeAssistant) -> None:
    spec = {"layout": "flow", "tiles": ["sensor.outside", {"entity": "media_player.tv", "size": "2x1"}]}
    hass.states.async_set("media_player.tv", "playing", {"supported_features": 152461})
    screen = (await _screens(hass, spec))["wall"]
    for state, said in {"-4.25": ("-4,25", "°C"), "unavailable": ("", "Nicht verfügbar"), "12": ("12", "°C")}.items():
        hass.states.async_set("sensor.outside", state, CELSIUS)
        values = _values(hass, screen)
        assert (values["t0.num"], values["t0.unit"]) == said
    for state in ("playing", "paused", "idle", "off", "standby", "buffering", "unavailable", "unknown"):
        hass.states.async_set("media_player.tv", state, {})
        assert _values(hass, screen)["t1.pp"].strip(), state
    hass.states.async_remove("media_player.tv")
    assert _values(hass, screen)["t1.pp"].strip()


async def test_the_sheets_of_many_tiles_are_one_layer(hass: HomeAssistant) -> None:
    screen = (await _screens(hass, {"layout": "flow", "tiles": ["climate.living"] * 5}))["tab5"]
    check_document(screen["document"])
    assert len(screen["document"]["layers"]) == 1  # a panel takes four


async def test_groups_keep_their_headings_and_the_editor_its_order(hass: HomeAssistant) -> None:
    hass.config.language = "de"
    tiles = ["sensor.outside", "light.desk", "sensor.humidity"]
    await _screens(hass, SPEC)
    before = await documents.async_settled(hass, {"layout": "sections", "tiles": tiles})
    saved = await documents.async_settled(hass, {"layout": "flow", "tiles": tiles}, before)
    again = await documents.async_settled(hass, {"layout": "flow", "tiles": tiles}, saved)
    assert again == saved and [t["entity"] for t in pages_of(saved)[0]["tiles"]] == tiles
    kids = documents._grids(saved["document"])[0]["children"]
    assert [k.get("id") or k["text"] for k in kids] == ["Sensoren", "t0", "t2", "Licht", "t1"]
    shown = (await _screens(hass, saved))["seven"]
    assert [t["index"] for t in shown["placed"][0]] == [0, 2, 1]


async def _settled(hass: HomeAssistant, spec: dict[str, Any], before: dict[str, Any] | None = None) -> dict[str, Any]:
    await _screens(hass, SPEC)
    return await documents.async_settled(hass, spec, before)


def _nodes(spec: dict[str, Any]) -> dict[str, Any]:
    return {k["id"]: k for g in documents._grids(spec["document"]) for k in g["children"]}


async def test_what_is_saved_is_what_every_screen_gets(hass: HomeAssistant) -> None:
    saved = await _settled(hass, SPEC)
    assert "pages" not in saved and await _settled(hass, saved) == saved
    sent = (await _screens(hass, saved))["seven"]
    assert sent["bindings"] == {k: v for p in saved["parts"].values() for k, v in p["bindings"].items()}
    assert _nodes(saved).keys() == {f"t{n}" for n in range(8)}
    assert sent["document"] == (await _screens(hass, SPEC))["seven"]["document"]


async def test_a_moved_tile_stays_and_a_new_one_is_made(hass: HomeAssistant) -> None:
    saved = await _settled(hass, SPEC)
    pages = pages_of(saved)
    pages[0]["tiles"] = [*pages[0]["tiles"][::-1][:-1], {"entity": "light.kitchen", "name": "Neu"}]
    saved["parts"]["t1"]["bindings"]["t1.num"]["template"] = "meins"  # by hand
    _nodes(saved)["t1"]["min-height"] = "30mm"
    moved = await _settled(hass, {**SPEC, "pages": pages}, saved)
    assert sorted(k["id"] for k in documents._grids(moved["document"])[0]["children"]) == [f"t{n}" for n in range(5)]
    assert (
        _nodes(moved)["t3"]["min-height"] == "30mm"
        and moved["parts"]["t3"]["bindings"]["t3.num"]["template"] == "meins"
    )
    assert moved["parts"]["t4"]["tile"]["name"] == "Neu" and not (await _screens(hass, moved))["seven"]["dead"]
    back = await _settled(hass, {**SPEC, "pages": [{**p, "tiles": p["tiles"][::-1]} for p in pages_of(moved)]}, moved)
    assert _nodes(back)["t1"]["min-height"] == "30mm" and back["parts"]["t1"]["mark"] == saved["parts"]["t1"]["mark"]


async def test_a_changed_device_renews_its_tile_but_not_one_changed_by_hand(hass: HomeAssistant) -> None:
    saved = await _settled(hass, {"layout": "flow", "tiles": ["light.desk", "light.ceiling", "sensor.outside"]})
    _nodes(saved)["t0"]["label"] = "Meins"
    for entity_id in ("light.desk", "light.ceiling"):
        hass.states.async_set(entity_id, "on", DIMS | {"friendly_name": "Anders"})
    hass.states.async_set("sensor.outside", "unavailable", {})
    renewed = await documents.async_settled(hass, saved)
    nodes = _nodes(renewed)
    assert nodes["t0"] == _nodes(saved)["t0"] and nodes["t2"] == _nodes(saved)["t2"]
    assert "Anders" in json.dumps(nodes["t1"]) and "Deckenlampe" in json.dumps(_nodes(saved)["t1"])
    asked = {
        "layout": "flow",
        "pages": [{"tiles": [{"entity": "light.desk", "name": "X"}, *pages_of(saved)[0]["tiles"][1:]]}],
    }
    assert await documents.async_lost(hass, documents.beside(asked, saved)) == ["Anders"]  # said before it is saved
    assert "Meins" not in json.dumps(await _settled(hass, asked, saved))


SAVED_HOME = {
    "light.kitchen": (
        "on",
        {
            "friendly_name": "Kitchen",
            "supported_color_modes": ["brightness"],
            "color_mode": "brightness",
            "brightness": 128,
        },
    ),
    "switch.coffee": ("on", {"friendly_name": "Coffee"}),
    "lock.door": ("locked", {"friendly_name": "Front door", "supported_features": 1}),
    "camera.garden": ("idle", {"friendly_name": "Garden"}),
    "sensor.outside": ("4.2", {"friendly_name": "Outside", "unit_of_measurement": "°C", "device_class": "temperature"}),
    "climate.living": (
        "heat",
        {
            "friendly_name": "Heating",
            "min_temp": 7,
            "max_temp": 30,
            "target_temp_step": 0.5,
            "hvac_modes": ["off", "heat"],
            "temperature": 21,
            "current_temperature": 20.5,
        },
    ),
    "cover.blind": ("open", {"friendly_name": "Blind", "supported_features": 15, "current_position": 40}),
}
CORPUS = Path(__file__).parent / "fixtures/designs_v0.4.11.json"  # written by 0.4.11; main wrote the same bytes


def _steps(actions: dict[str, Any]) -> set[str]:
    return {json.dumps(step, sort_keys=True) for steps in actions.values() for step in steps}


def _bare(tile: Any) -> Any:
    return {k: v for k, v in tile.items() if k != "at"} if isinstance(tile, dict) else tile  # a chosen cell


async def test_saved_designs_become_documents_and_what_they_were_again(
    hass: HomeAssistant, hass_storage: dict[str, Any], hass_ws_client: Any
) -> None:
    stored = json.loads(CORPUS.read_text("utf-8"))
    hass_storage[stored["key"]] = copy.deepcopy(stored)
    reg = er.async_get(hass)
    for n, (entity_id, (state, attributes)) in enumerate(SAVED_HOME.items()):
        domain, name = entity_id.split(".")
        reg.async_get_or_create(domain, "demo", f"u{n}", suggested_object_id=name)
        hass.states.async_set(entity_id, state, attributes)
    assert await async_setup_component(hass, DOMAIN, {})
    client, store = await hass_ws_client(hass), hass.data[DESIGNS]

    async def send(**msg: Any) -> Any:
        await client.send_json_auto_id(msg)
        answer = await client.receive_json()
        assert answer["success"], answer
        return answer["result"]

    def bare(pages: list[dict[str, Any]]) -> list[Any]:
        return [
            {k: v for k, v in p.items() if k not in ("layout", "fill")} | {"tiles": [_bare(t) for t in p["tiles"]]}
            for p in pages
        ]

    for design_id, was in stored["data"]["designs"].items():
        before = store.get(design_id)
        old = compile_spec(before["spec"], BOARDS["tab5"], await async_context(hass, before["spec"]))
        got = await send(type="lumilang/designs/get", design_id=design_id)
        new = await send(type="lumilang/designs/update", design_id=design_id, design={**got, "layout": "flow"})
        spec = store.get(design_id)["spec"]
        assert "document" in spec and "pages" not in spec, was["name"]
        check_document(spec["document"])
        assert bare(new["pages"]) == bare(got["pages"])
        shown = compile_spec(spec, BOARDS["tab5"], await async_context(hass, spec))
        ACTIONS_SCHEMA(shown["actions"])
        assert _steps(shown["actions"]) <= _steps(old["actions"]), was["name"]  # no design gains an action
        assert not shown["dead"], (was["name"], shown["dead"])
        for n in range(3):  # changed since
            await store.async_update(design_id, {"name": f"{was['name']} {n}"})
        await store._versions.async_remove(design_id)  # as if a hundred saves had pushed every version out
        rev = (await send(type="lumilang/designs/history", design_id=design_id))["versions"][-1]["rev"]
        await send(type="lumilang/designs/restore", design_id=design_id, rev=rev)
        again = store.get(design_id)["spec"]  # made again, from the tiles as they were
        assert bare(documents.pages(again)) == bare(got["pages"]), was["name"]


async def test_a_design_that_cannot_be_converted_stays_and_says_why(hass: HomeAssistant) -> None:
    clash = [{"tile": "lumilang", "node": {"type": "label", "text": "{a}"}, "bindings": {"a": e}} for e in HOME][:2]
    assert await async_setup_component(hass, DOMAIN, {})
    made = await hass.data[DESIGNS].async_create({"name": "K", "spec": {"pages": [{"tiles": [clash[0]]}]}})
    with pytest.raises(vol.Invalid, match="two drawings"):
        await hass.data[DESIGNS].async_update(made["id"], {"spec": {"pages": [{"tiles": [t]} for t in clash]}})
    assert hass.data[DESIGNS].get(made["id"]) == made


@pytest.fixture
def announce() -> dict[str, Any]:
    return {k: v for k, v in ANNOUNCE.items() if k != "caps"}


async def test_a_panel_with_old_software_is_not_sent_it_and_says_why(hass: HomeAssistant, panel_entry: Any) -> None:
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"layout": "flow", "tiles": ["light.desk"]})  # never heard: it may be new enough
    fire(hass, "up/health", {"version": "0.2.0", "up_ms": 5000})
    await hass.async_block_till_done()
    with pytest.raises(SpecError, match="needs newer software"):
        await panel.async_show_spec({"layout": "flow", "tiles": ["light.desk"]})
    made = await hass.data[DESIGNS].async_create({"name": "K", "spec": {"tiles": ["light.desk"]}})
    before = panel.screen
    with pytest.raises(SpecError, match="needs newer software"):
        await panel.async_show_design(made["id"])
    assert panel.screen == before  # what it showed stays


async def test_a_restart_before_the_panels_update_keeps_its_old_screen_and_its_design(
    hass: HomeAssistant, panel_entry: Any, mqtt_mock: Any
) -> None:
    """The integration is updated, and so restarted, before the panel's software is."""  # @req HA-311
    panel = panel_entry.runtime_data
    hass.states.async_set("light.desk", "off", {"friendly_name": "Desk"})
    made = await hass.data[DESIGNS].async_create({"name": "K", "spec": {"tiles": ["light.desk"]}})
    await panel.async_show_design(made["id"])
    kept = panel.screen["document"]
    fire(hass, "up/health", {"version": "0.2.0", "up_ms": 5000})
    await hass.async_block_till_done()
    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    await hass.async_block_till_done()
    panel = panel_entry.runtime_data
    fire(hass, "up/health", {"version": "0.2.0", "up_ms": 9000})
    await hass.async_block_till_done()
    assert panel.design == made["id"] and panel.screen["document"] == kept
    hass.states.async_set("light.desk", "on", {"friendly_name": "Desk"})
    await hass.async_block_till_done()
    assert (panel._state | panel._pending)["t0.on"] == 1  # the old screen still says what is
    await hass.data[DESIGNS].async_update(made["id"], {"spec": {"tiles": ["light.desk", "switch.pump"]}})
    fire(hass, "up/announce", ANNOUNCE)
    await hass.async_block_till_done()
    assert panel.design == made["id"] and "switch.pump" in json.dumps(panel.screen["bindings"])


async def test_a_whole_screen_drawn_by_an_ai_fills_its_page_until_it_gets_a_neighbour(hass: HomeAssistant) -> None:
    drawn = {
        "tile": "lumilang",
        "node": {"type": "col", "height": "fill", "children": [{"type": "label", "text": "A"}]},
    }
    alone = await _settled(hass, {"layout": "flow", "pages": [{"fill": True, "tiles": [drawn]}]})
    page = documents._grids(alone["document"])[0]
    assert page["children"][0]["height"] == "100.00%"
    both = await _settled(hass, {"layout": "flow", "tiles": [drawn, "light.desk"]}, alone)
    page = documents._grids(both["document"])[0]
    assert page["children"][0]["height"] != "100.00%" and both["parts"]["t0"]["mark"] == alone["parts"]["t0"]["mark"]


async def test_an_imported_document_is_asked_about_as_any_file(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    store = hass.data[DESIGNS]
    hass.states.async_set("lock.door", "locked", {})
    saved = await _settled(hass, {"layout": "flow", "tiles": ["light.desk"]})
    saved["parts"]["t0"]["actions"]["t0.tap"] = [{"action": "lock.unlock", "target": {"entity_id": "lock.door"}}]
    _nodes(saved)["t0"]["extra"] = {"type": "image", "src": "https://example.com/a.png"}
    with pytest.raises(ControlsAsked, match=r"lock\.door"):
        await store.async_import_yaml("K", yaml.safe_dump(saved))
    with pytest.raises(PicturesAsked, match=r"example\.com"):
        await store.async_import_yaml("K", yaml.safe_dump(saved), controls=True)
    del saved["parts"]["t0"]
    with pytest.raises(vol.Invalid, match="does not go with"):
        await store.async_import_yaml("K", yaml.safe_dump(saved), pictures=True, controls=True)


async def test_controls_stand_beside_the_name_on_a_screen_of_two_columns(hass: HomeAssistant) -> None:
    tiles = [{"entity": "light.ceiling", "size": "2x1"}, "sensor.outside"]
    screens = await _screens(hass, {"layout": "flow", "tiles": tiles})
    shown = {name: (s["placed"][0][0]["rows"], s["columns"]) for name, s in screens.items()}
    assert (shown["three"], shown["seven"]) == ((1, 2), (2, 4))


async def test_a_thermostat_alone_on_a_filled_page_is_large_and_is_made_again_beside_another(
    hass: HomeAssistant,
) -> None:
    lone = {"fill": True, "tiles": [{"entity": "climate.living", "size": "2x2"}]}
    alone = await _settled(hass, {"layout": "flow", "pages": [lone]})
    screen = (await _screens(hass, alone))["seven"]
    assert _values(hass, screen)["t0.cur"] == "20,5"  # its large number, with the language's decimal mark
    assert '"display"' in json.dumps(alone["document"]["root"])
    two = await _settled(hass, {"layout": "flow", "tiles": [*lone["tiles"], "sensor.outside"]}, alone)
    assert '"display"' not in json.dumps(two["document"]["root"])


async def test_a_panel_short_of_memory_gets_a_page_at_a_time_that_looks_the_same(hass: HomeAssistant) -> None:
    # @req HA-311 @req HA-13
    board, tiles = BOARDS["c3"], [{"entity": e} for e in HOME] * 2
    whole = {"layout": "flow", "pages": [{"tiles": tiles[:2]}]}
    first = (await _screens(hass, await _settled(hass, whole)))["c3"]
    assert documents.one_page(first, board) is first
    saved, seen = await _settled(hass, {"layout": "flow", "pages": [{"tiles": tiles}]}), set()
    pages = (await _screens(hass, saved))["c3"]["pages"]
    for n in range(pages):
        screen = (await _screens(hass, saved, page=n))["c3"]
        cut = documents.one_page(screen, board)
        check_document(cut["document"])
        assert specs._values(cut["document"]) < specs._values(screen["document"]) / 2
        assert cut["document"]["on"]["swipe"]["left"] == {"emit": "page.next"}
        shown = {k["id"]: k for g in documents._grids(cut["document"]) for k in g["children"]}
        full = {k["id"]: k for g in documents._grids(screen["document"]) for k in g["children"]}
        assert len(shown) == len(screen["placed"][n])
        assert all({**node, "hidden": None} == {**full[i], "hidden": None} for i, node in shown.items())
        assert {k.split(".")[0] for k in cut["bindings"]} <= shown.keys()
        seen |= shown.keys()
    assert seen == set(screen["ids"])


async def test_a_dashboard_card_has_as_many_rows_as_it_is_high(hass: HomeAssistant) -> None:  # @req HA-110 @req HA-50
    light, heating = {"entity": "light.ceiling", "size": "2x1"}, {"entity": "climate.living", "size": "2x1"}
    await _screens(hass, SPEC)
    for high, kind, tiles, looks in (
        (64, "one", [light], ["dimmer_row"]),  # its slider beside its name
        (64, "one", [heating], ["info"]),  # no room for its keys: what it says
        (130, "one", [light], ["card_dimmer"]),
        (310, "pages", [light, heating, light], ["card_dimmer", "card_climate"]),
    ):
        spec = SPEC_SCHEMA({"header": "none", "pages": [{"tiles": tiles}]})
        card = displays.Display(498, high, 119, nodes=200, caps=CAPS, card=kind)
        screen = compile_spec(spec, card, await async_context(hass, spec))
        shown = {p["index"] for p in screen["placed"][0]}
        nodes = [n for g in documents._grids(screen["document"]) for n in g["children"]]
        assert [n["type"] for n in nodes if int(n["id"][1:]) in shown] == looks
        check_document(screen["document"])


async def test_a_key_alone_on_a_filled_page_has_its_large_name_under_its_icon(
    hass: HomeAssistant,
) -> None:  # @req HA-46
    for page, large in ({"fill": True, "tiles": ["switch.coffee"]}, True), ({"tiles": ["switch.coffee"]}, False):
        spec = await _settled(hass, {"layout": "flow", "pages": [page]})
        said = json.dumps(documents.resolved(spec["document"], BOARDS["seven"], spec["places"])["components"])
        assert ('"text-align": "center"' in said, '"class": "big"' in said) == (large, large)


def _nodes_of(screen: dict[str, Any]) -> list[dict[str, Any]]:
    return documents._grids(screen["document"])[0]["children"]


async def test_a_wide_screen_that_is_regular_too_undoes_what_regular_says(hass: HomeAssistant) -> None:
    """A 7" screen has both size classes, a 10" one only the wide one: both show a tile on the same page."""
    doc = (await _screens(hass, SPEC))["seven"]["document"]
    for node in [*documents._grids(doc), *(k for g in documents._grids(doc) for k in g["children"])]:
        when = node.get("when", {})
        for shape in ("wide", "portrait"):
            for key in when.get("regular", {}).keys() - when.get(shape, {}).keys():
                assert when["regular"][key] == node.get(key), (node.get("id"), shape, key)


async def test_what_is_changed_by_hand_is_kept_or_said(hass: HomeAssistant) -> None:
    """A clock has no device to know it by, and the header and the classes are no tile's."""
    tiles = [{"tile": "clock"}, "light.desk", "light.ceiling"]
    saved = await _settled(hass, {"layout": "flow", "tiles": tiles})
    _nodes(saved)["t0"]["min-height"] = "30mm"
    other = {"layout": "flow", "tiles": [{"tile": "clock", "size": "2x1"}, *pages_of(saved)[0]["tiles"][1:]]}
    assert await documents.async_lost(hass, documents.beside(other, saved)) == ["clock"]
    swapped = {"layout": "flow", "tiles": [pages_of(saved)[0]["tiles"][0], "light.kitchen"]}
    assert await documents.async_lost(hass, documents.beside(swapped, saved)) == []

    _nodes(saved)["t0"].pop("min-height")
    saved["document"]["root"]["background"] = "#123456"
    assert documents.by_hand(saved) == {""}
    hass.states.async_set("light.desk", "on", DIMS | {"friendly_name": "Anders"})
    assert await documents.async_settled(hass, saved) == saved  # a device's new name does not cost it
    same = {"layout": "flow", "pages": pages_of(saved), "theme": "ha"}
    assert await _settled(hass, same, saved) == {**saved, "theme": "ha"}
    fewer = {"layout": "flow", "pages": [{"tiles": pages_of(saved)[0]["tiles"][:2]}]}
    assert await documents.async_lost(hass, documents.beside(fewer, saved)) == [""]


def asked(read: dict) -> list[str]:
    """The actions a file's document has beyond what its settings make."""
    return sorted({step for part in read["parts"].values() for step in documents.calls(part["actions"])})


async def test_a_file_s_own_marks_do_not_count(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    saved = await _settled(hass, {"layout": "flow", "tiles": ["light.desk", "sensor.outside"]})
    read = copy.deepcopy(saved)
    assert asked(await documents.async_read(hass, read)) == [] and read == saved
    read["parts"]["t1"]["actions"] = {"t1.tap": [{"action": "script.night"}]}
    whole = documents._joined(read["document"], read["places"])
    read["parts"]["t1"]["mark"] = documents._mark(
        documents._taken(whole, "t1", read["parts"]["t1"]), read["parts"]["t1"]
    )
    assert not documents.by_hand(read)
    store, text = hass.data[DESIGNS], yaml.safe_dump(json.loads(json.dumps(read)))
    assert asked(await documents.async_read(hass, read)) == ["script.night"] and documents.by_hand(read) == {"t1"}
    with pytest.raises(ControlsAsked, match=r"script\.night"):  # its tile shows a sensor that does nothing
        await store.async_import_yaml("K", text)
    made = await store.async_import_yaml("K", text, controls=True)
    assert documents.by_hand(made["spec"]) == {"t1"}


async def test_a_design_no_panel_can_hold_is_refused_and_says_why(hass: HomeAssistant) -> None:
    await _screens(hass, SPEC)
    pages = [{"tiles": [{"entity": "climate.living", "size": "2x1"}] * 12} for _ in range(20)]
    with pytest.raises(vol.Invalid, match="zwei Designs"):
        await documents.async_settled(hass, {"layout": "flow", "pages": pages})


async def test_a_design_follows_a_rename_and_keeps_what_was_changed_by_hand(hass: HomeAssistant) -> None:
    """Also where the entity with the new name is one a tile's tap runs, and not its own."""
    assert await async_setup_component(hass, DOMAIN, {})
    registry, store = er.async_get(hass), hass.data[DESIGNS]
    registry.async_get_or_create("scene", "x", "1", suggested_object_id="abend")
    tap = [{"action": "scene.turn_on", "target": {"entity_id": "scene.abend"}}]
    tiles = [{"entity": "light.desk", "tap": tap}, {"entity": "light.ceiling", "tap": tap}]
    await _screens(hass, SPEC)
    design = await store.async_create({"name": "K", "spec": {"layout": "flow", "tiles": tiles}})
    _nodes(store._designs[design["id"]]["spec"])["t1"]["label"] = "Meins"
    registry.async_update_entity("scene.abend", new_entity_id="scene.nacht")
    await hass.async_block_till_done()
    spec = store.get(design["id"])["spec"]
    assert "scene.abend" not in json.dumps(spec) and "scene.nacht" in json.dumps(spec["parts"]["t0"]["actions"])
    assert documents.by_hand(spec) == {"t1"}


async def test_two_designs_made_at_once_get_two_names(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    one = {"name": "K", "spec": {"layout": "flow", "tiles": ["light.desk"]}}
    made = await asyncio.gather(*(hass.data[DESIGNS].async_create(one) for _ in range(3)))
    assert sorted(d["name"] for d in made) == ["K", "K 2", "K 3"]


async def test_the_pictures_of_a_saved_drawing_are_held_to_what_was_said_yes_to(hass: HomeAssistant) -> None:
    node = {"type": "image", "src": "{t0.src}", "alt": "x"}
    drawn = {"tile": "lumilang", "node": node, "bindings": {"t0.src": "https://example.com/a.png"}}
    saved = await _settled(hass, {"layout": "flow", "tiles": [drawn], "pictures": []})
    with patch.object(picture_sources, "held", side_effect=picture_sources.held) as held:
        await picture_sources.async_held_screen(hass, saved, (await _screens(hass, saved))["seven"])
    assert [n["type"] for n in held.call_args.args[1]["state"][""]] == ["image"]


async def test_a_repair_says_that_a_change_by_hand_goes_before_it_does_it(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    await _screens(hass, SPEC)
    store = hass.data[DESIGNS]
    design = await store.async_create({"name": "K", "spec": {"layout": "flow", "tiles": ["light.desk"]}})
    _nodes(store._designs[design["id"]]["spec"])["t0"]["label"] = "Meins"
    flow = BindingsFlow(design["id"])
    flow.hass, flow.index, flow.rev = hass, 0, design["rev"]
    with patch.object(flow, "_broken", return_value={0: {"index": 0, "class": "missing", "entity": "light.desk"}}):
        told = await flow._ask({"entity_id": "light.kitchen"})
        assert told["errors"] == {"base": "by_hand"} and store.get(design["id"])["rev"] == 1
        assert (await flow._ask({"entity_id": "light.kitchen"}))["type"] == "create_entry"
    assert "Meins" not in json.dumps(store.get(design["id"])["spec"])
    assert "Meins" in json.dumps((await store.async_version(design["id"], 1))["spec"])


async def test_a_design_page_of_many_tiles_goes_on_over_many_pages(hass: HomeAssistant) -> None:
    """LumiLang takes them all in one document, and the panel turns its pages itself.  @req HA-311"""
    tiles = [{"entity": e, "size": "1x1"} for e in ("light.ceiling", "sensor.outside", "climate.living")] * 13
    screens = await _screens(hass, {"pages": [{"tiles": tiles}, {"tiles": tiles[:2]}]})
    for name in ("c3", "three", "small"):
        check_document(screens[name]["document"])
        assert screens[name]["local"] and screens[name]["pages"] > 5, name


async def test_a_large_screen_draws_few_tiles_large_and_in_a_sensible_shape(hass: HomeAssistant) -> None:  # @req HA-50
    lamps = ["light.ceiling", "light.desk", "light.kitchen", "climate.living", "sensor.outside"]
    spec = {"layout": "flow", "pages": [{"fill": True, "tiles": [{"entity": e} for e in lamps]}]}
    await _screens(hass, SPEC)
    icons = {"": 7.5, "m": 9.38, "xxl": 18.75}  # mm, which grow with the tiles up to a limit
    for (w, h, dpi), step in (((1280, 800, 96), "xxl"), ((800, 480, 133), "m"), ((480, 320, 165), "")):
        board = displays.Display(w, h, dpi, nodes=32767, caps=CAPS)
        screen = compile_spec(SPEC_SCHEMA(spec), board, await async_context(hass, spec))
        check_document(screen["document"])
        (page, *more) = screen["placed"]
        if step:
            wide, high = documents.room(board)
            shapes = [(t["span"] * wide / t["cols"]) / (t["rows"] * high / t["of"]) for t in page]
            assert not more and all(0.7 < shape < 5 for shape in shapes), shapes
        types = {n["type"] for g in documents._grids(screen["document"]) for n in g["children"]}
        assert all(re.search(f"_{step}$", t) for t in types) if step else not any("_" in t for t in types), types
        chip = screen["document"]["classes"][f"chip_{step}" if step else "chip"]["width"]
        assert float(chip.removesuffix("mm")) == icons[step]
        # One font family, whatever the step: the names as large as each other, a reading a step larger.
        assert '"numeral"' not in json.dumps(screen["document"]["components"])


def test_no_tile_starts_a_page_while_an_earlier_one_has_room_for_it() -> None:  # @req HA-50
    tall, one = (2, 2, 0), (1, 1, 0)  # on two columns of three rows: a tall one leaves room for two
    assert [p.page for p in documents.arrange([tall, tall, one], "regular")] == [0, 1, 0]
    assert [p.page for p in documents.arrange([tall, tall, one, one, one], "regular")] == [0, 1, 0, 0, 1]
    rng = random.Random(7)
    for shape, (columns, lines) in documents.SHAPES.items():
        for _ in range(60):
            sizes = [rng.choice(KINDS) for _ in range(rng.randint(2, 20))]
            places = documents.arrange(sizes, shape)
            held = [cell for p in places for cell in documents._held(p)]
            for p in (p for p in places if p.page):
                for page, row, col in itertools.product(range(p.page), range(lines), range(columns)):
                    there = replace(p, page=page, col=col, row=row)
                    fits = col + p.span <= columns and row + p.rows <= lines
                    assert not fits or documents._held(there) & {*held}


async def test_a_reading_in_a_low_row_is_drawn_inside_its_tile(hass: HomeAssistant) -> None:  # @req HA-110 @req HA-211
    spec = SPEC_SCHEMA({"header": "none", "pages": [{"tiles": ["sensor.outside"]}]})
    card = displays.Display(331, 56, 119, nodes=200, caps=CAPS, card="one")
    await _screens(hass, SPEC)
    screen = compile_spec(spec, card, await async_context(hass, spec))
    check_document(screen["document"])
    reading = next(n for g in documents._grids(screen["document"]) for n in g["children"] if n["id"] == "t0")
    assert reading["type"].endswith("_s") and reading.get("lines", 1) == 1
    assert '"font": "body"' in json.dumps(screen["document"]["components"][reading["type"]])
    # A card of several rows has as many as Home Assistant counts in its height, each holding a tile's icon.
    spec = SPEC_SCHEMA({"layout": "flow", "pages": [{"tiles": ["sensor.outside"] * 6}]})
    card = displays.Display(331, 375, 119, nodes=200, caps=CAPS, card="pages")
    screen = compile_spec(spec, card, await async_context(hass, spec))
    assert screen["shape"] == "card 2x6"
    assert {n["type"] for g in documents._grids(screen["document"]) for n in g["children"]} == {"reading_s"}


def test_a_value_with_a_long_unit_is_never_cut() -> None:  # @req HA-211
    """ "812,0 ppm" beside its icon in one column of a browser window: smaller letters; where it has room, the large."""
    ctx = copy.deepcopy(CTX)
    ctx.entities["sensor.outside"].attributes["unit_of_measurement"] = "ppm"

    def drawn(size: str) -> str:
        spec = {"layout": "flow", "pages": [{"tiles": [{"entity": "sensor.outside", "size": size}]}]}
        out = compile_spec(spec, displays.Display(1024, 605, 96, nodes=32767), ctx)
        return documents._grids(out["document"])[0]["children"][0]["type"]

    assert (drawn("1x1"), drawn("2x1")) == ("reading_s", "reading")


def test_the_texts_and_keys_of_a_low_tile_stay_inside_it() -> None:  # @req HA-211
    """scripts/round_fit.py draws full pages of every board; this is the rule it holds."""
    names = {"sensor.outside": "Temperature in the lounge", "binary_sensor.window": "Window in the bedroom"}

    def lines(glass: displays.Display) -> dict[str, tuple[str, Any]]:
        tiles = [{"entity": e, "name": n} for e, n in names.items()]
        out = compile_spec({"layout": "flow", "pages": [{"tiles": tiles}]}, glass, CTX)
        nodes = [t for g in documents._grids(out["document"]) for t in g["children"]]
        return {out["tiles"][t["id"]]: (t["type"], t.get("lines")) for t in nodes}

    assert lines(displays.Display(800, 480, 133, nodes=200)) == {
        "sensor.outside": ("reading", 1),
        "binary_sensor.window": ("info", 1),
    }


async def test_a_tile_that_moves_changes_no_name_text_or_template(hass: HomeAssistant) -> None:
    """Only what LumiLang itself named by the tile's place changes with it."""  # @req HA-311
    hass.states.async_set("sensor.pump", "3", {"friendly_name": "Pumpe t2.1", "t2_max": 7})
    drawn = {
        "tile": "lumilang",
        "node": {"type": "col", "children": [{"type": "label", "id": "t2_x", "text": "t2.max {peak} t2_max"}]},
        "bindings": {"peak": {"template": "{{ state_attr('sensor.pump','t2_max') }} {{ 't1.max' }}"}},
        "actions": {"t2_go": [{"action": "notify.notify", "data": {"message": "t2.go t1_go"}}]},
    }
    tiles = ["light.desk", {"entity": "sensor.pump", "size": "2x1"}, drawn, "climate.living"]
    was = await _settled(hass, {"layout": "flow", "tiles": tiles})
    now = await _settled(hass, {"layout": "flow", "tiles": tiles[1:]}, was)
    fresh = await _settled(hass, {"layout": "flow", "tiles": tiles[1:]})
    assert _nodes(now)["t0"]["name"] == "Pumpe t2.1"
    assert now["parts"]["t1"]["bindings"] == drawn["bindings"] and now["parts"]["t1"]["actions"] == drawn["actions"]
    assert '"t2.max {peak} t2_max"' in json.dumps(now["document"]) and '"t2_x"' in json.dumps(now["document"])
    assert now["parts"] == fresh["parts"]  # as if it had always stood there
    assert json.loads(json.dumps(now["document"])) == json.loads(json.dumps(fresh["document"]))
    assert not documents.by_hand(now)


async def test_an_import_asks_about_every_kind_of_action(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    store = hass.data[DESIGNS]
    saved = json.loads(json.dumps(await _settled(hass, {"layout": "flow", "tiles": ["sensor.outside", "light.desk"]})))
    for step, said in (
        ({"event": "night"}, "night"),
        ({"scene": "scene.gone"}, r"scene\.gone"),
        ({"device_id": "a", "domain": "x", "type": "press"}, "press"),
        ({"action": "light.turn_on", "target": {"entity_id": "light.other"}}, r"light\.other"),
        ({"if": [], "then": [{"choose": [{"conditions": [], "sequence": [{"event": "deep"}]}]}]}, "deep"),
        ({"repeat": {"count": 2, "sequence": [{"event": "again"}]}}, "again"),
        ({"parallel": [{"sequence": [{"event": "beside"}]}]}, "beside"),
    ):
        spec = copy.deepcopy(saved)
        spec["parts"]["t1"]["actions"]["t1.tap"] = [step]
        with pytest.raises(ControlsAsked, match=said):
            await store.async_import_yaml("K", yaml.safe_dump(spec))
    assert await store.async_import_yaml("K", yaml.safe_dump(saved))  # its settings say what it does


async def test_an_entity_renamed_while_its_design_is_saved_keeps_its_new_name(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    registry, store = er.async_get(hass), hass.data[DESIGNS]
    registry.async_get_or_create("light", "x", "1", suggested_object_id="hall")
    hass.states.async_set("light.hall", "on", {"friendly_name": "Hall"})
    made = await store.async_create({"name": "K", "spec": {"tiles": ["light.hall"]}})
    settled = documents.async_settled

    async def meanwhile(*args: Any) -> Any:
        spec = await settled(*args)
        if registry.async_get("light.hall"):
            registry.async_update_entity("light.hall", new_entity_id="light.floor")
            await asyncio.sleep(0)
        return spec

    with patch.object(documents, "async_settled", meanwhile):
        await store.async_update(made["id"], {"spec": {"tiles": ["light.hall"], "title": "T"}})
    await hass.async_block_till_done()
    spec = store.get(made["id"])["spec"]
    assert "light.hall" not in json.dumps(spec) and "light.floor" in json.dumps(spec["parts"]["t0"]["bindings"])
    assert not documents.by_hand(spec)


async def test_an_import_asks_about_the_actions_in_a_tile_s_settings(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    store = hass.data[DESIGNS]
    node = {"type": "button", "text": "Go", "on": {"tap": {"emit": "go"}}}
    event = [{"delay": 1}, {"condition": "sun", "after": "sunset"}, {"event": "night"}]
    for tile, said in (
        ({"tile": "lumilang", "node": node, "actions": {"go": event}}, "night"),
        ({"tile": "lumilang", "node": node, "actions": {"go": [{"scene": "scene.gone"}]}}, "scene.gone"),
        ({"entity": "light.desk", "tap": event}, "night"),
        *(
            ({**tile, k: {"go": [step]} if k == "actions" else [step]}, said)
            for k, tile in (("actions", {"tile": "lumilang", "node": node}), ("tap", {"entity": "light.desk"}))
            for step, said in (
                ({"action": "shell_command.x"}, "shell_command.x"),
                ({"action": "script.open_door"}, "script.open_door"),
                ({"action": "homeassistant.restart"}, "homeassistant.restart"),
                ({"device_id": "a", "domain": "x", "type": "press"}, "press"),
                ({"scene": "scene.gone"}, "scene.gone"),
            )
        ),
        ({"entity": "light.desk", "hold": [{"action": "script.night"}]}, "script.night"),
    ):
        plain = {"layout": "flow", "tiles": [tile]}
        for spec in (plain, json.loads(json.dumps(await _settled(hass, plain)))):
            with pytest.raises(ControlsAsked) as asked_about:
                await store.async_import_yaml("K", yaml.safe_dump(spec))
            (line,) = str(asked_about.value).split("\n")
            assert said in line and "delay" not in line and "sunset" not in line
            assert await store.async_import_yaml("K", yaml.safe_dump(spec), controls=True)
    assert await store.async_import_yaml("K", yaml.safe_dump({"tiles": ["light.desk", "scene.evening"]}))


async def test_a_design_exported_in_the_run_it_was_saved_in_is_imported_again(hass: HomeAssistant) -> None:
    """Its parts and their tiles hold the same lists, which YAML would write as aliases."""
    assert await async_setup_component(hass, DOMAIN, {})
    store, steps = hass.data[DESIGNS], [{"action": "light.toggle", "target": {"entity_id": ["light.desk"]}}]
    node = {"type": "button", "text": "{a}", "on": {"tap": {"emit": "go"}}}
    drawn = {"tile": "lumilang", "node": node, "bindings": {"a": {"entity_id": "light.desk"}}, "actions": {"go": steps}}
    tiles = [drawn, {"entity": "light.desk", "tap": steps}]
    made = await store.async_create({"name": "K", "spec": {"tiles": tiles}})
    again = await store.async_import_yaml("L", store.export_yaml(made["id"]), controls=True)
    assert pages_of(again["spec"]) == pages_of(made["spec"])
