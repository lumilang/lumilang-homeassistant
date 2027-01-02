"""What 0.4.11 and earlier saved becomes today's form in one update, nothing lost; also over skipped releases. Goes with
custom_components/lumilang/from_0_4_11.py."""  # @req HA-311

from __future__ import annotations

import copy
import itertools
import json
from pathlib import Path
import re
from typing import Any
from unittest.mock import patch

from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from homeassistant.util.file import WriteError
import pytest
from pytest_homeassistant_custom_component.common import async_mock_service
import voluptuous as vol

from custom_components.lumilang import display as displays, legacy
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import (
    DESIGNS as STORE,
    FIELDS,
    FORMAT,
    DesignError,
    DesignStore,
    migrate,
    pages_of,
)
from custom_components.lumilang.document import async_settled
from custom_components.lumilang.files import FILES
from custom_components.lumilang.from_0_4_11 import LAYOUTS, design as design_from_before, lower, panel_screen
from custom_components.lumilang.spec import SPEC_SCHEMA, compile_spec

from .conftest import fire, published
from .old_designs import DESIGNS, GLASSES, HOUSE, PLACED, context, placed, seen
from .test_assistant_document import ACT, BUTTON, CLAIM, EVIL, page, picture
from .test_clock_tile import CLOCK_GLOBALS, CTX, _ok
from .test_design_bindings import KEY, V1, _registry
from .test_designs import PAGES, T, _files, call, ok, ws  # noqa: F401
from .test_store_unmapped import ITEM, THIRD, _controls, _install, _settle, sent  # noqa: F401

CORPUS = sorted((Path(__file__).parent / "fixtures").glob("designs_v[12].json"))
DESIGN = "d0a1b2c3d"


def _raw(spec: dict) -> list[dict]:
    return [
        t for p in pages_of(spec) for t in p.get("tiles") or [] if isinstance(t, dict) and t.get("tile") == "lumilang"
    ]


@pytest.mark.parametrize("corpus", CORPUS, ids=[p.stem for p in CORPUS])
async def test_a_stored_designs_raw_tile_is_taken_to_value_strings_on_load(hass, hass_storage, corpus) -> None:
    stored = json.loads(corpus.read_text("utf-8"))
    assert legacy.old_forms(stored["data"])  # the release wrote the old forms
    hass_storage[stored["key"]] = copy.deepcopy(stored)
    store = DesignStore(hass)
    await store.async_load()
    await hass.async_block_till_done()
    design = store.get(DESIGN)
    assert design["format"] == FORMAT
    assert [t["node"] for t in _raw(design["spec"])] == [{"type": "label", "text": "{k}"}]
    assert legacy.old_forms(design["spec"]) == []
    assert hass_storage[stored["key"]]["data"]["designs"][DESIGN]["format"] == FORMAT  # kept, so it is done once


async def test_a_saved_version_is_taken_to_value_strings_too(hass, hass_storage) -> None:
    stored = json.loads(CORPUS[-1].read_text("utf-8"))
    design = stored["data"]["designs"][DESIGN]
    hass_storage[stored["key"]] = copy.deepcopy(stored)
    old = {"rev": 1, "saved": "2026-01-01T00:00:00+00:00", **copy.deepcopy({k: design[k] for k in FIELDS})}
    key = f"{DOMAIN}.design_history"
    hass_storage[key] = {
        "version": 1,
        "minor_version": 1,
        "key": key,
        "data": {"designs": {DESIGN: {"versions": [old], "saves": 1}}},
    }
    store = DesignStore(hass)
    await store.async_load()
    version = await store.async_version(DESIGN, 1)
    assert legacy.old_forms(version["spec"]) == []
    assert [t["node"] for t in _raw(version["spec"])] == [{"type": "label", "text": "{k}"}]


def test_the_rewrite_is_the_migrators_and_holds_once_done() -> None:
    node = {
        "type": "col",
        "class": ["a", {"$": "tone", "gt": 0, "then": "lit"}],
        "checked": {"$": "on", "eq": 1},
        "hidden": {"$": "open", "eq": 0},
        "children": [
            {"type": "label", "text": [{"$": "temp", "step": 0.1}, " C"]},
            {"type": "slider", "id": "v", "value": {"$": "vol"}},
            {"type": "repeat", "count": 2, "binding": {"x": {"$": "levels"}}, "children": []},
            {"type": "arc", "value": {"$": "sp", "min": 5, "max": 30}},
        ],
    }
    out = lower(node)
    assert out["class"] == ["a", "{tone > 0 ? 'lit' : ''}"]
    assert out["checked"] == "{on == 1}" and out["hidden"] == "{open == 0}"
    assert out["children"][0]["text"] == "{fixed(temp, 1)} C"
    assert out["children"][1]["value"] == {"$": "vol"}  # a control writes it
    assert out["children"][2]["binding"] == {"x": {"$": "levels"}}
    assert out["children"][3]["value"] == {"$": "sp", "min": 5, "max": 30}  # a range stays as the engine reads it
    assert legacy.old_forms(out) == [] and lower(out) == out


async def test_a_store_from_before_keeps_every_design_byte_for_byte_and_is_never_seeded(hass, hass_storage):
    """HA-55's migration: a 1.2 store's designs are the displays, unchanged, and no first display is added."""
    design = {
        "id": "d0000001", "format": 2, "name": "Kitchen", "board": {"w": 640, "h": 400, "dpi": 160, "shape": "rect",
        "touch": True, "color": "rgb565"}, "area_id": None, "spec": {"pages": [{"title": "One", "tiles": []},
        {"title": "Two", "tiles": [{"entity": "switch.fan"}]}]}, "rev": 7, "created": "2026-01-01T00:00:00+00:00",
        "updated": "2026-01-02T00:00:00+00:00",
    }  # fmt: skip
    hass_storage[f"{DOMAIN}.designs"] = {"version": 1, "minor_version": 2, "key": f"{DOMAIN}.designs",
                                         "data": {"designs": {"d0000001": copy.deepcopy(design)}}}  # fmt: skip
    store = DesignStore(hass)
    await store.async_load()
    assert store.get("d0000001") == {**design, "format": FORMAT, "spec": {**design["spec"], "layout": "flow"}}
    assert await store.async_seed() is None
    assert [d["id"] for d in store.list()] == ["d0000001"]


def _stored_as_0_4_10(hass_storage, revs, saves):
    fields = {"name": "Kitchen", "board": None, "area_id": None, "spec": {"pages": PAGES}}
    at = "2026-01-02T00:00:00+00:00"
    design = {"id": "d0000001", "format": 3, **fields, "rev": revs[-1], "created": at, "updated": at}
    versions = [{"rev": n, "saved": at, **fields, "name": f"Kitchen {n}"} for n in revs]
    old = {"versions": versions, "saves": saves}
    for key, data in (("designs", {"d0000001": design}), ("design_history", {"d0000001": old, "dgone": old})):
        name = f"{DOMAIN}.{key}"
        hass_storage[name] = {"version": 1, "minor_version": 1, "key": name, "data": {"designs": data}}


async def test_the_history_of_0_4_10_is_taken_over(hass, hass_storage):
    """@req HA-304 Planted: the old store not read, or its count lost. Watched: an empty history."""
    _stored_as_0_4_10(hass_storage, range(11, 61), 60)
    store = DesignStore(hass)
    await store.async_load()
    history = await store.async_history("d0000001")
    assert (history["kept"], history["saves"], history["dropped"]) == (50, 60, 10)
    assert f"{DOMAIN}.design_history" not in hass_storage
    assert list(_files(hass)) == ["d0000001.json.xz"]
    assert (await store.async_version("d0000001", 11))["name"] == "Kitchen 11"


async def test_the_old_store_stays_while_its_versions_cannot_be_written(hass, hass_storage):
    """@req HA-304 Planted: removed all the same. Watched: the versions gone."""
    _stored_as_0_4_10(hass_storage, range(11, 14), 13)
    with patch("custom_components.lumilang.versions.write_utf8_file", side_effect=WriteError("full")):
        store = DesignStore(hass)
        await store.async_load()
        saved = await store.async_update("d0000001", {"name": "Hall"})
    assert saved["name"] == "Hall" and f"{DOMAIN}.design_history" in hass_storage
    store = DesignStore(hass)
    await store.async_load()
    history = await store.async_history("d0000001")
    assert (history["kept"], history["dropped"]) == (3, 10)
    # Saved once more before it worked: the count of the dropped ones is not lost with it.
    _stored_as_0_4_10(hass_storage, range(11, 14), 13)
    with patch("custom_components.lumilang.designs.old_store"):
        store = DesignStore(hass)
        await store.async_load()
        await store._versions.async_remove("d0000001")
        await store.async_update("d0000001", {"name": "Attic"})
    store = DesignStore(hass)
    await store.async_load()
    assert (await store.async_history("d0000001"))["dropped"] == 10


async def test_a_saved_design_from_the_last_release_migrates_forward(hass, hass_storage, hass_ws_client):
    """Today's stored designs load as the current format, bound by unique id, and each opens, takes an edit, saves and
    compiles (display-fleet HA-10)."""
    hass_storage[KEY] = copy.deepcopy(V1)
    _registry(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    kitchen = hass.data[STORE].get("d0a1b2c3d")
    assert (kitchen["format"], kitchen["rev"], kitchen["name"]) == (FORMAT, 7, "Kitchen")
    lights, more = kitchen["spec"]["pages"]
    assert lights["tiles"] == [
        {"entity": "light.kitchen", "uid": "hue:k1"},
        {"entity": "switch.coffee", "size": "2x1", "name": "Coffee", "uid": "tplink:c1"},
        {
            "entity": "light.pantry",
            "tap": [{"action": "light.toggle", "target": {"entity_id": "light.pantry"}}],
            "uid": "hue:p1",
        },
        {"entity": "sensor.yaml_only"},  # not in the registry: by its entity id, as before
    ]
    page = copy.deepcopy(V1["data"]["designs"]["d0a1b2c3d"]["spec"]["pages"][1])
    page["tiles"][2]["node"] = {"type": "label", "text": "{k}"}  # the raw tile's node: value strings, as on load
    assert more == page  # clock, page: unchanged
    assert hass.data[STORE].get("d8c9d0e1f")["spec"]["tiles"][1] == {"entity": "sensor.outside", "uid": "met:o1"}
    assert hass.data[STORE].get("d4e5f6a7b")["spec"] == {"area": "this", "layout": "flow"}
    stored = hass_storage[KEY]
    assert stored["minor_version"] == 3
    assert {d["format"] for d in stored["data"]["designs"].values()} == {FORMAT}

    client = await hass_ws_client(hass)
    for n, design_id in enumerate(V1["data"]["designs"], 1):
        await client.send_json_auto_id({"type": f"{DOMAIN}/designs/get", "design_id": design_id})
        got = (await client.receive_json())["result"]
        assert got["format"] == FORMAT
        edited = {**got, "name": f"{got['name']} {n}"}
        msg = {"type": f"{DOMAIN}/designs/update", "design_id": design_id, "design": edited, "base_rev": got["rev"]}
        await client.send_json_auto_id(msg)
        saved = await client.receive_json()
        assert saved["success"], saved
        await client.send_json_auto_id({"type": f"{DOMAIN}/designs/compile", "design_id": design_id})
        compiled = (await client.receive_json())["result"]
        assert compiled["screen"]["document"], compiled["findings"]


async def test_an_older_designs_layout_is_read_and_drawn_as_every_design_is(hass, ws):  # noqa: F811  @req HA-311
    pages = [
        {"title": "A", "tiles": PAGES[0]["tiles"]},
        {"title": "B", "layout": "carousel", "tiles": [{"entity": "light.kitchen"}]},
    ]
    plain = [{k: v for k, v in page.items() if k != "layout"} for page in pages]
    plain[1]["form"] = "one"
    made = await ok(ws, type=f"{T}/create", name="L", board="dlc35010r", pages=pages, layout="scroll")
    assert made["pages"] == plain
    old, new = [
        await ok(ws, type=f"{T}/compile", design=design, board="dlc35010r")
        for design in ({"layout": "scroll", "pages": pages}, {"pages": plain})
    ]
    assert old == new
    refused = await call(ws, type=f"{T}/create", name="Bad", pages=pages, layout="masonry")
    assert not refused["success"]


@pytest.mark.parametrize("board", sorted(displays.BOARDS))
def test_an_old_bedside_page_is_a_large_clock_over_its_keys(board):  # @req HA-47
    keys = ["light.kitchen", "lock.front", "alarm_control_panel.home"]
    old = {"layout": "bedside", "tiles": keys}
    screen = compile_spec(old, displays.BOARDS[board], CTX)
    _ok(screen)
    used = {re.sub(r"_(m|l|xl|xxl)(_n)?$", "", name) for name in screen["document"]["components"]}
    assert screen["document"]["globals"] == CLOCK_GLOBALS and used & {"clock_large", "clock_large_key"}
    new, small = {"layout": "flow"}, [{"entity": e, "size": "1x1"} for e in keys]
    new["pages"] = [{"keys": True, "tiles": [{"tile": "clock", "size": "2x2"}, *small]}]
    assert compile_spec(new, displays.BOARDS[board], CTX)["document"] == screen["document"]


@pytest.mark.parametrize(
    ("layout", "form", "cells"),  # of each tile: page, column, row, columns, rows
    [
        ("hero", "wide", [(0, 0, 0, 4, 2), (0, 0, 2, 1, 1), (0, 1, 2, 2, 1), (0, 3, 2, 1, 1)]),
        ("split", "tall", [(0, 0, 0, 2, 6), (0, 2, 0, 1, 1), (0, 2, 1, 2, 1), (0, 3, 0, 1, 1)]),
        ("list", "list", [(0, 0, 0, 1, 2), (0, 0, 2, 1, 1), (0, 0, 3, 1, 1), (0, 0, 4, 1, 1)]),
        ("focus", "one", [(n, 0, 0, 1, 1) for n in range(4)]),
        ("carousel", "one", [(n, 0, 0, 1, 1) for n in range(4)]),
    ],
)
def test_an_older_page_keeps_its_form(layout, form, cells):  # @req HA-311
    tiles = [{"entity": e} for e in ("light.sofa", "switch.coffee", "cover.blind", "sensor.outside")]
    tiles[0]["size"] = tiles[2]["size"] = "2x1"
    kept = {"spec": {"layout": layout, "pages": [{"fill": True, "tiles": tiles}]}}
    design_from_before(kept)
    (page,) = kept["spec"]["pages"]
    assert page["form"] == form and "fill" not in page
    assert page["tiles"][0]["size"] == ("2x2" if form in ("wide", "tall") else "2x1")
    placed = compile_spec(kept["spec"], GLASSES["800x480"], CTX)["placed"]
    at = {t["index"]: (n, t["col"], t["row"], t["span"], t["rows"]) for n, p in enumerate(placed) for t in p}
    assert [at[k] for k in range(4)] == cells


@pytest.mark.parametrize("old", [1, 2, 3, 4])
def test_every_older_design_is_taken_to_todays_format_with_its_tiles(old):
    drawn = {"tile": "lumilang", "node": {"type": "label", "text": "x"}, "made": {"draft": "d" + "b" * 16}}
    for tile in ({"entity": "light.a", "uid": "p:1"}, drawn):
        design = {"name": "K", "format": old, "spec": {"pages": [{"tiles": [copy.deepcopy(tile)]}]}}
        migrate(design, {}.get, lambda _d, _u: None)
        assert (design["format"], design["spec"]) == (FORMAT, {"layout": "flow", "pages": [{"tiles": [tile]}]})


WAS = json.loads((Path(__file__).parent / "fixtures/pages_v0.4.12.json").read_text("utf-8"))  # 0.4.12 wrote it


@pytest.mark.parametrize("name", DESIGNS)
@pytest.mark.parametrize("glass", GLASSES)
def test_an_update_keeps_the_pages_tiles_order_header_and_functions(name: str, glass: str) -> None:
    """What a panel shows of a design saved with an earlier release, against what 0.4.12 showed of it."""
    was, kept, big = WAS[f"{name} {glass}"], {"spec": copy.deepcopy(DESIGNS[name])}, glass == "1280x800"
    design_from_before(kept)
    now = seen(lambda n: compile_spec(kept["spec"], GLASSES[glass], context(), page=n))
    pages, old = now["pages"], was["pages"]
    if DESIGNS[name].get("layout") == "bedside":  # its clock is a tile of its own now
        old = [[0, *(i + 1 for page in old for i in page)]]
    if name == "night and day":
        old = [[0, *(i + 1 for i in old[0])], *([i + 1 for i in page] for page in old[1:])]
    assert sorted(itertools.chain(*pages)) == sorted(itertools.chain(*old)), "a device is gone"
    if "card" in glass:  # a low one has fewer rows than in 0.4.12: the next test has its cells
        assert glass != "card" or len(pages) <= len(old) or DESIGNS[name].get("layout") == "sections"
    elif DESIGNS[name].get("layout") == "sections" or "round" in glass:  # one long page is turned through now
        firsts = [p[0] for p in pages if p]
        assert firsts == sorted(firsts)
    elif not big or len(pages) >= len(old):
        assert pages == old
    else:  # what did not fit on a page's first screen now does: the page stays one, and no two become one
        counts = [len(p["tiles"]) for p in pages_of(DESIGNS[name])]
        assert [min(p) for p in pages] == [sum(counts[:n]) for n in range(len(counts))]
    if (name, glass) != ("night and day", "round 466"):  # 0.4.12 left the time out of every page there
        assert {*now["over"]} == {*was["over"]}
    for entity, calls in was["does"].items():
        assert {*calls} <= {*now["does"].get(entity, [])}, entity


@pytest.mark.parametrize("glass", [*PLACED, *GLASSES])
def test_no_old_layout_loses_a_tile_that_does_not_fit(glass: str) -> None:  # @req HA-311
    """More tiles than any screen holds, in each layout and size: every one is on exactly one page, in cells of its own
    inside it, and drawn there."""
    display = PLACED[glass][0] if glass in PLACED else GLASSES[glass]
    sizes, by_page = ("2x1", "2x2"), glass in ("800x480", "320x240", "round 466")
    for layout in (*LAYOUTS[:-1], None):
        tiles = [{"entity": e, "size": size} for size in sizes for e in HOUSE][: 9 if by_page else None]
        kept = {"spec": {**({"layout": layout} if layout else {}), "pages": [{"title": "All", "tiles": tiles}]}}
        design_from_before(kept)
        want = len(tiles) + (layout == "bedside")  # its clock is a tile now
        screen = compile_spec(kept["spec"], display, context())
        placed = [(n, t) for n, page in enumerate(screen["placed"]) for t in page]
        assert sorted(t["index"] for _, t in placed) == list(range(want)), layout
        held = [(n, t["col"] + x, t["row"] + y) for n, t in placed for x in range(t["span"]) for y in range(t["rows"])]
        assert len(held) == len({*held}), layout
        for _, t in placed:
            assert t["col"] + t["span"] <= t["cols"] and t["row"] + t["rows"] <= t["of"], layout
        drawn = set()
        for n in range(screen["pages"]) if by_page else ():  # a small panel gets a page at a time
            root = json.dumps(compile_spec(kept["spec"], display, context(), page=n)["document"]["root"])
            drawn |= {*re.findall(r'"id": "(t\d+)"', root)}
        assert len(drawn) == want * by_page, layout


async def test_a_large_old_design_is_shown_and_saved_but_does_not_grow(hass):  # @req HA-311
    tiles = [{"entity": f"light.l{n}", "size": "2x1"} for n in range(150)]
    for tile in tiles:
        hass.states.async_set(tile["entity"], "on", {"supported_color_modes": ["brightness"], "brightness": 9})
    old = {"spec": {"layout": "grid", "pages": [{"title": "All", "tiles": tiles}]}}
    design_from_before(old)
    saved = await async_settled(hass, old["spec"], old["spec"])
    assert len(saved["parts"]) == 150
    assert await async_settled(hass, saved, saved) == saved  # a device changed: its tiles are made again
    less = {"layout": "flow", "pages": [{"title": "All", "tiles": tiles[:149]}]}
    assert len((await async_settled(hass, less, saved))["parts"]) == 149
    more = {"layout": "flow", "pages": [{"title": "All", "tiles": [*tiles, {"entity": "light.l0"}]}]}
    with pytest.raises(vol.Invalid, match="second design"):
        await async_settled(hass, more, saved)
    with pytest.raises(vol.Invalid, match="second design"):
        await async_settled(hass, {"pages": old["spec"]["pages"]})


CELLS = json.loads((Path(__file__).parent / "fixtures/cells_v0.4.11.json").read_text("utf-8"))  # 0.4.11 wrote it


@pytest.mark.parametrize("glass", PLACED)
def test_an_update_leaves_every_tile_in_its_cell(glass: str) -> None:  # @req HA-311
    """The page, the cell and the size of every tile of a design in the grid, on panels and cards of many sizes."""
    for n, old in enumerate(placed()):
        kept = {"spec": copy.deepcopy(old)}
        design_from_before(kept)
        seats = compile_spec(kept["spec"], PLACED[glass][0], context())["placed"]
        now = {t["index"]: [k, t["col"], t["row"], t["span"], t["rows"]] for k, page in enumerate(seats) for t in page}
        assert [now[k] for k in sorted(now)] == CELLS[glass][n], old


@pytest.mark.parametrize(("second", "headed"), [("sections", True), ("list", False)])
def test_headings_come_from_an_old_design_whose_pages_all_had_them(second: str, headed: bool) -> None:
    """One page of groups gives the design's other pages no headings.  @req HA-311"""
    old = [{"layout": kind, "tiles": ["light.desk"]} for kind in ("sections", second)]
    assert SPEC_SCHEMA({"pages": old}).get("grouped", False) is headed


@pytest.mark.parametrize("fault", ["yaml broken", "document broken", "file gone"])
async def test_a_restart_with_a_broken_or_missing_file_runs_and_shows_nothing_of_the_clouds(
    hass, panel_entry, mqtt_mock, fault
):
    """The panel's stored copy of a screen kept before the update, as the first start after it finds it."""
    unlock = async_mock_service(hass, "lock", "unlock")
    folder = hass.data[FILES].folder
    folder.mkdir(parents=True, exist_ok=True)
    document = page(BUTTON, picture(EVIL))
    side = {"actions": {"go": [{"action": "lock.unlock", "target": {"entity_id": "lock.front"}}]}, "claim": CLAIM}
    if fault != "file gone":
        broken = fault == "document broken"
        (folder / "s.lumi.json").write_text("{" if broken else json.dumps(document))
        (folder / "s.lumi.yaml").write_text(json.dumps(side) if broken else "claim: {source: link\nactions: [")
    await hass.data[FILES].async_poll()
    panel = panel_entry.runtime_data
    stored = {"document": document, "bindings": {}, "state": {}, "actions": side["actions"], "file": "s.lumi.json"}
    await panel._async_restore(panel_screen(stored))
    await hass.async_block_till_done()
    fire(hass, "up/lumilang/emit", {"doc": "x", "v": "go"})
    await hass.async_block_till_done()
    docs = [str(p[0]) for p in published(mqtt_mock, "dn/lumilang/doc")]
    assert (len(unlock), any("evil.example" in s for s in docs)) == (0, False)


async def test_a_stored_copy_without_a_word_on_its_origin_stops_and_says_so(hass, panel_entry):
    panel = panel_entry.runtime_data
    stored = {"document": page(BUTTON), "bindings": {}, "actions": ACT, "file": "gone.lumi.json"}
    await panel._async_restore(panel_screen({"before_ai": stored, **stored}))
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"copy_stopped.{panel_entry.entry_id}")
    assert (panel.screen["assistant"], panel.screen["stopped"], panel.screen["actions"]) == (True, True, {})
    assert panel_screen({"before_ai": stored})["before_ai"]["stopped"] is True


async def test_a_stored_screen_of_an_earlier_release_whose_file_is_gone_shows_no_sample(
    hass,
    store_env,
    panel_entry,
    mqtt_mock,
    sent,  # noqa: F811
):
    """The panel falls back to the screen it stored; 0.3.0 stored the samples in it and no word on the store."""
    store_env.fake.add_version(THIRD, ITEM, _controls(), {"view": 2, "goal": 21, "blind": 55}, None, 4)
    await _install(store_env, THIRD)
    panel = panel_entry.runtime_data
    old = {**panel.screen, "state": {"view": 2, "goal": 21, "blind": 55}}
    old.pop("store")
    hass.data[FILES].screens.pop("weather.lumi.json")
    mqtt_mock.async_publish.reset_mock()
    await panel._async_restore(panel_screen(old))
    await _settle(hass)
    state = sent()
    assert (state["view"], state["goal"], state["blind"]) == (2, None, None)


def test_the_editor_says_a_design_looks_new_only_where_it_does() -> None:
    def told(board: str | None = None, **spec: Any) -> bool:
        kept = {"board": board, "spec": {"pages": [{"tiles": ["light.a"]}], **spec}}
        design_from_before(kept)
        return bool(kept.get("looks_new"))

    assert [told(), told(layout="grid"), told("dlc35010r", layout="flow")] == [False] * 3
    assert told(layout="sections") and told("amoled_143")
    assert told(pages=[{"layout": "list", "tiles": ["light.a"]}])


async def test_one_damaged_design_takes_no_other_with_it(hass, hass_storage, caplog) -> None:
    stored = json.loads(CORPUS[-1].read_text("utf-8"))
    good = stored["data"]["designs"][DESIGN]
    specs = {
        "none": {"pages": [{"title": "A"}]},
        "null": {"pages": [{"title": "A", "tiles": None}]},
        "text": {"pages": "light.a"},
        "odd": {"pages": [{"tiles": [5]}]},
        "gone": None,
    }
    every = {k: {**copy.deepcopy(good), "id": k, "name": k, "spec": v} for k, v in specs.items()}
    every |= {"bare": {"id": "bare"}, "word": "x", DESIGN: good}
    hass_storage[stored["key"]] = copy.deepcopy(stored | {"data": {**stored["data"], "designs": every}})
    version = {"rev": 1, "saved": "2026-01-01T00:00:00+00:00", **{k: good[k] for k in FIELDS}, "name": "First"}
    bad = {**version, "rev": 2, "spec": {"pages": 5}}
    key = f"{DOMAIN}.design_history"
    history = {"designs": {DESIGN: {"versions": [version, bad], "saves": 2}}}
    hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": copy.deepcopy(history)}
    store = DesignStore(hass)
    await store.async_load()
    shown = {d["id"]: d for d in store.list()}
    assert shown.keys() == {*specs, DESIGN} and _raw(shown[DESIGN]["spec"])
    assert [pages_of(shown[k]["spec"]) for k in ("none", "null")] == [[{"title": "A", "tiles": []}]] * 2
    for k in ("text", "odd", "gone"):  # kept, and its screen says so
        assert "damaged" in shown[k]["spec"]["empty"] and f"{k}: left as it is" in caplog.text
        with pytest.raises(DesignError):
            await store.async_update(k, {"name": "B"})
    assert "bare is damaged" in caplog.text
    await store.async_update(DESIGN, {"name": "C"})
    await store._store.async_save(store._data())
    kept = hass_storage[stored["key"]]["data"]["designs"]
    assert {k: kept[k] for k in ("text", "odd", "gone", "bare", "word")} == {
        k: every[k] for k in ("text", "odd", "gone", "bare", "word")
    }
    assert [v["rev"] for v in (await store.async_history(DESIGN))["versions"]][-1] == 1
    assert hass_storage[key]["data"] == history  # the damaged version is still there
    await store.async_renew()
