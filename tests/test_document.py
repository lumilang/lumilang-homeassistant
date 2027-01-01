"""The `flow` layout: a design as one document for every touch screen.  @req HA-311"""

from __future__ import annotations

import asyncio
import copy
from dataclasses import replace
import json
import os
from pathlib import Path
import random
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
    tiles as builders,
)
from custom_components.lumilang.bindings import async_values, parse_bindings
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS, ControlsAsked, PicturesAsked, pages_of
from custom_components.lumilang.lumilang import check_document, emit_verbs, state_keys
from custom_components.lumilang.panel import ACTIONS_SCHEMA
from custom_components.lumilang.repairs import BindingsFlow
from custom_components.lumilang.spec import (
    SPEC_SCHEMA,
    SpecError,
    _values as specs_values,
    async_context,
    compile_spec,
)

from . import documents as drawn
from .conftest import ANNOUNCE, fire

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


PAGES = {  # each size class turns what its screen has no room for onto a next page
    "c3": [[0], [1, 2], [3], [4], [5, 6], [7]],
    "three": [[0, 1, 2, 3], [4], [5, 6, 7]],
}
TWO = [[0, 1, 2, 3, 4], [5, 6, 7]]


async def test_every_screen_gets_the_same_document(hass: HomeAssistant) -> None:
    if out := os.environ.get("FLOW_OUT"):
        await _drawn_from(hass, out)
    screens = await _screens(hass, SPEC)
    first, small = screens["three"], screens["small"]
    places = (await _settled(hass, SPEC))["places"]
    for name in ("small", "upright", "seven", "wall"):  # LumiLang has no size class for their places
        alone = screens.pop(name)["document"]
        assert alone == documents.resolved(first["document"], BOARDS[name], places) != first["document"]
        check_document(alone)
    assert [len(page) for page in small["placed"]] == [len(page) for page in PAGES["c3"]]
    for name, screen in screens.items():
        assert screen["document"] == first["document"], name
        assert screen["bindings"] == first["bindings"] and screen["actions"] == first["actions"]
        assert [[t["index"] for t in page] for page in screen["placed"]] == PAGES.get(name, TWO), name
        assert screen["local"] and screen["state"]["last"] == screen["pages"] - 1  # the panel turns them itself
    document = first["document"]
    check_document(document)
    ACTIONS_SCHEMA(first["actions"])
    assert not first["dead"]
    assert not emit_verbs(document) - set(first["actions"]) - {"page.show", "page.next", "page.prev"}
    unfed = state_keys(document) - set(first["bindings"]) - set(first["state"])
    assert all(key.endswith(".busy") for key in unfed)  # never sent for a reading: it has nothing to wait for


# Columns, rows, and rows where the page is short of room: a switch, a lamp of each size, a chart, a high drawing.
KINDS = ((1, 1, 1), (1, 1, 1), (2, 2, 1), (2, 3, 2), (2, 3, 3), (1, 2, 2))


@pytest.mark.parametrize("shape", documents.SHAPES)
def test_no_page_is_higher_than_its_screen_and_every_tile_is_on_one(shape: str) -> None:
    rng = random.Random(shape)
    for _ in range(300):
        sizes = [rng.choice(KINDS) for _ in range(rng.randint(1, 20))]
        for k in sorted(rng.sample(range(len(sizes)), rng.randint(0, 2) % len(sizes)), reverse=True):
            sizes.insert(k, (1, 0, 0))  # a heading
        columns, places = documents.arrange(sizes, shape)
        most, room, _ = documents.SHAPES[shape]
        headed = not all(rows for _, rows, _ in sizes)  # then in order; else a tile may fill a hole before it
        room *= documents.HUGE if shape == "huge" else 1
        assert columns <= most and (not headed or [p.page for p in places] == sorted(p.page for p in places))
        assert all(len([p for p in places if p.page == k]) for k in range(max(p.page for p in places) + 1))
        for place in places:
            high = place.page_mm + documents.GAP_MM * (place.lines - 1)
            assert place.span <= columns and (high <= room or place.lines == 2)  # a high tile under its heading scrolls
        for (_, rows, _), a, b in zip(sizes, places, places[1:], strict=False):
            assert rows or a.page == b.page  # a heading is never alone at a page's end


def test_the_editor_arranges_as_the_document() -> None:
    """The browser's copy (frontend/src/model/layout.ts `arrange`) is checked against the same file."""
    rng, cases = random.Random(1), []
    boards = {"compact": (48, 36), "regular": (74, 49), "wide": (110, 62), "large": (150, 90)}
    boards |= {"upright": (92, 153), "portrait": (49, 74)}
    for shape, mm in boards.items():
        assert documents.size_class(*mm) == shape
        for n in (0, 1, 2, 3, 5, 8, 13, 20):
            sizes = [rng.choice(KINDS) for _ in range(n)]
            columns, places = documents.arrange(sizes, shape)
            pages = [[i for i, p in enumerate(places) if p.page == k] for k in sorted({p.page for p in places})]
            cases.append({"mm": mm, "sizes": sizes, "columns": columns, "pages": pages})
    said = json.dumps(cases) + "\n"
    path = Path(__file__).parent / "fixtures/arranged.json"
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
                cases.append({"page": page, "columns": screen["columns"], "tiles": tiles, "root": root})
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


async def test_a_whole_screen_drawn_by_an_ai_fills_its_page_until_it_gets_a_neighbour(hass: HomeAssistant) -> None:
    drawn = {
        "tile": "lumilang",
        "node": {"type": "col", "height": "fill", "children": [{"type": "label", "text": "A"}]},
    }
    alone = await _settled(hass, {"layout": "flow", "tiles": [drawn]})
    page = documents._grids(alone["document"])[0]
    assert page["children"][0]["height"] == "100%"
    both = await _settled(hass, {"layout": "flow", "tiles": [drawn, "light.desk"]}, alone)
    page = documents._grids(both["document"])[0]
    assert page["children"][0]["height"] != "100%" and both["parts"]["t0"]["mark"] == alone["parts"]["t0"]["mark"]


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


async def test_a_large_screen_enlarges_what_is_in_a_tile_and_no_line_grows_without_end(hass: HomeAssistant) -> None:
    screens = await _screens(hass, SPEC)
    doc, small = screens["seven"]["document"], screens["three"]["document"]
    assert (doc["classes"]["state"]["font"], small["classes"]["state"]["font"]) == ("title", "label")  # two rows a page
    assert doc["classes"]["count"]["font"] == "title"  # digits of the same letters as the words beside them
    target = doc["components"]["climate"]["root"]["children"][1]["children"][1]["children"][1]
    assert (target["text"], target["style"]["font"], small["classes"]["count"]["font"]) == ("Ziel", "label", "title")
    keys = [d["components"]["climate"]["root"]["children"][1].get("max-width") for d in (doc, small)]
    assert keys == ["50mm", None]  # minus and plus stay near the number
    assert {k["max-height"] for g in documents._grids(doc) for k in g["children"]} == {"46.8mm", "65mm"}


async def test_controls_stand_beside_the_name_where_that_saves_a_page(hass: HomeAssistant) -> None:
    """Twelve tiles take as many pages as the grid did; three of them fit one page on a 3.5" screen."""
    lamp, dial, plain = (
        {"entity": "light.ceiling", "size": "2x1"},
        {"entity": "climate.living", "size": "2x1"},
        "sensor.outside",
    )
    for tiles in ([lamp, plain, dial], [lamp, dial, *[plain] * 6, lamp, dial, plain, plain]):
        new, grid = [await _screens(hass, {"layout": k, "tiles": tiles}) for k in ("flow", "grid")]
        for name in ("three", "small", "seven", "wall"):
            assert new[name]["pages"] <= grid[name]["pages"], name
    (lamp_node, *_), few = _nodes_of(new["three"]), (await _screens(hass, {"layout": "flow", "tiles": [lamp, plain]}))
    assert lamp_node["when"]["regular"]["type"] == "row" and "type" not in _nodes_of(few["three"])[0]["when"]["regular"]


async def test_a_thermostat_alone_on_its_page_fills_it_and_is_made_again_beside_another(hass: HomeAssistant) -> None:
    alone = await _settled(hass, {"layout": "flow", "tiles": [{"entity": "climate.living", "size": "2x2"}]})
    screen = (await _screens(hass, alone))["seven"]
    assert _values(hass, screen)["t0.cur"] == "20,5"  # its large number, with the language's decimal mark
    assert '"display"' in json.dumps(alone["document"]["root"]) and alone["parts"]["t0"]["rows"] == 9
    tiles = [*pages_of(alone)[0]["tiles"], "sensor.outside"]
    two = await _settled(hass, {"layout": "flow", "tiles": tiles}, alone)
    assert two["parts"]["t0"]["rows"] == 3 and '"display"' not in json.dumps(two["document"]["root"])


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
    read["parts"]["t1"]["mark"] = documents._mark(documents._taken(whole, "t1", read["parts"]["t1"]), "sensor.outside")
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


async def test_a_panel_that_cannot_hold_every_page_gets_the_page_shown_alone(hass: HomeAssistant) -> None:
    """Its chip keeps a parsed document of so many values; past it the next page is Home Assistant's to send.
    @req HA-13"""
    tiles = ["climate.living", "light.ceiling", "light.desk", "sensor.outside", "sensor.humidity"]
    spec = {"pages": [{"title": "A", "tiles": tiles}, {"title": "B", "tiles": tiles * 2}]}
    board, seen = BOARDS["c3"], []
    for page in range(99):
        whole = (await _screens(hass, spec, page=page))["c3"]
        if page >= whole["pages"]:
            break
        alone = documents.one_page(whole, board)
        assert specs_values(alone["document"]) < documents.TREE_VALUES[False] < specs_values(whole["document"])
        assert "local" not in alone and alone["pages"] == whole["pages"]
        check_document(alone["document"])
        assert alone["document"]["on"]["swipe"] == {"left": {"emit": "page.next"}, "right": {"emit": "page.prev"}}
        ids = [k["id"] for g in documents._grids(alone["document"]) for k in g["children"] if "id" in k]
        assert ids == [whole["ids"][t["index"]] for t in whole["placed"][page]]
        seen += ids
        assert state_keys(alone["document"]) & set(whole["bindings"]) <= set(alone["bindings"])
    assert sorted(seen) == sorted(whole["ids"])  # every tile is on one page
    few = (await _screens(hass, {"pages": [{"tiles": ["sensor.outside"]}, {"tiles": ["sensor.humidity"]}]}))["c3"]
    assert documents.one_page(few, board) is few and few["local"]
