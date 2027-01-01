"""Designs: drawn in the editor, stored in HA, shown on panels or on none; the editor's websocket API (docs/api.md)."""

from __future__ import annotations

import asyncio
import copy
import json
import os
from pathlib import Path
import random
from unittest.mock import patch

from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE, EntityCategory
from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.service import async_set_service_schema
from homeassistant.setup import async_setup_component
from homeassistant.util.file import WriteError
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_mock_service
import voluptuous as vol

from custom_components.lumilang import websocket
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import (
    BASE_FORMAT,
    DESIGNS,
    DesignConflict,
    DesignNotFound,
    DesignStore,
    VersionNotFound,
    pages_of,
    spec_of,
    view,
)
from custom_components.lumilang.display import CATALOGUE
from custom_components.lumilang.files import FILES
from custom_components.lumilang.spec import SpecError, expand
from custom_components.lumilang.versions import FOLDER, HISTORY_MAX, Versions
from custom_components.lumilang.websocket import TrySession

from .conftest import published

KITCHEN = {"friendly_name": "Kitchen", "supported_color_modes": ["color_temp", "hs"], "brightness": 128}
PAGES = [{"title": "Kitchen", "tiles": [{"entity": "light.kitchen"}, {"entity": "switch.fan", "size": "2x1"}]}]
T = f"{DOMAIN}/designs"


def _states(hass) -> None:
    hass.states.async_set("light.kitchen", "on", KITCHEN)
    hass.states.async_set("switch.fan", "off", {"friendly_name": "Fan"})
    hass.states.async_set("sensor.outside", "12.5", {"friendly_name": "Outside", "unit_of_measurement": "°C"})


@pytest.fixture
async def ws(hass, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    _states(hass)
    return await hass_ws_client(hass)


async def call(client, **msg) -> dict:
    await client.send_json_auto_id(msg)
    return await client.receive_json()


async def ok(client, **msg):
    reply = await call(client, **msg)
    assert reply["success"], reply
    return reply["result"]


def _handlers(node) -> bool:
    if isinstance(node, list):
        return any(_handlers(x) for x in node)
    if isinstance(node, dict):
        return "on" in node or any(_handlers(x) for x in node.values())
    return False


# --- the store ------------------------------------------------------------------------------


async def test_store_round_trip(hass, hass_storage):
    store = DesignStore(hass)
    await store.async_load()
    made = await store.async_create({"name": "Kitchen", "board": "dlc35010r", "spec": {"pages": PAGES}})
    assert (made["rev"], made["board"]) == (1, "dlc35010r")
    again = DesignStore(hass)
    await again.async_load()
    assert again.get(made["id"])["name"] == "Kitchen"
    assert hass_storage[f"{DOMAIN}.designs"]["minor_version"] == 3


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
    assert store.get("d0000001") == {**design, "format": BASE_FORMAT}  # a format step on load, nothing else
    assert await store.async_seed() is None
    assert [d["id"] for d in store.list()] == ["d0000001"]


async def test_the_first_open_makes_one_display_once(hass, hass_storage):
    """HA-55: a store that never had a design gets one virtual display, and none again after it is deleted."""
    store = DesignStore(hass)
    await store.async_load()
    made = await store.async_seed()
    assert (made["name"], made["board"], made["spec"]["layout"]) == ("Clock (sample)", "dlc35010r", "flow")
    assert pages_of(made["spec"]) == [{"tiles": [{"tile": "clock"}]}]
    assert await store.async_seed() is None
    await store.async_delete(made["id"])
    again = DesignStore(hass)
    await again.async_load()
    assert await again.async_seed() is None and again.list() == []
    assert hass_storage[f"{DOMAIN}.designs"]["data"]["seeded"] is True


async def test_saves_count_and_a_stale_save_is_refused(hass):
    store = DesignStore(hass)
    await store.async_load()
    made = await store.async_create({"name": "Kitchen"})
    saved = await store.async_update(made["id"], {"name": "Kitchen wall"}, base_rev=1)
    assert saved["rev"] == 2
    with pytest.raises(DesignConflict):
        await store.async_update(made["id"], {"name": "Other"}, base_rev=1)


async def test_every_save_is_a_version_kept_to_the_cap_and_counted(hass, hass_storage):
    """#247: each save is a version; past HISTORY_MAX the oldest goes, and the history says how many did."""
    store = DesignStore(hass)
    await store.async_load()
    made = await store.async_create({"name": "Kitchen", "spec": {"pages": PAGES}})
    for n in range(HISTORY_MAX + 4):
        await store.async_update(made["id"], {"name": f"Kitchen {n}"})
    history = await store.async_history(made["id"])
    assert (history["kept"], history["saves"], history["dropped"], history["max"]) == (
        HISTORY_MAX, HISTORY_MAX + 5, 5, HISTORY_MAX,
    )  # fmt: skip
    assert history["versions"][0]["rev"] == HISTORY_MAX + 5 and history["versions"][-1]["rev"] == 6
    assert (history["versions"][0]["pages"], history["versions"][0]["tiles"]) == (1, 2)
    with pytest.raises(VersionNotFound):
        await store.async_version(made["id"], 1)  # dropped past the cap: said, not silently replaced by another
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)  # HA stopping: what waited to be written is
    await hass.async_block_till_done()
    again = DesignStore(hass)  # after a restart
    await again.async_load()
    assert await again.async_history(made["id"]) == history


def _files(hass) -> dict[str, int]:
    """The files of saved versions, and when each was written."""
    return {p.name: p.stat().st_mtime_ns for p in Path(hass.config.path(*FOLDER)).iterdir()}


async def test_an_unchanged_save_is_no_version_and_one_design_is_written_alone(hass):
    """@req HA-304 Planted: every save kept, one file for all. Watched: two equal rows, the other design's file new."""
    store = DesignStore(hass)
    await store.async_load()
    one = await store.async_create({"name": "Kitchen", "spec": {"pages": PAGES}})
    two = await store.async_create({"name": "Hall", "spec": {"pages": PAGES}})
    other = f"{two['id']}.json.xz"
    before = _files(hass)[other]
    same = await store.async_update(one["id"], {"name": "Kitchen"})
    history = await store.async_history(one["id"])
    assert ([v["rev"] for v in history["versions"]], history["saves"]) == ([same["rev"]], 1)
    assert _files(hass)[other] == before
    await store.async_delete(one["id"])
    assert list(_files(hass)) == [other]


def _stored_as_0_4_10(hass_storage, revs, saves):
    fields = {"name": "Kitchen", "board": None, "area_id": None, "spec": {"pages": PAGES}}
    at = "2026-01-02T00:00:00+00:00"
    design = {"id": "d0000001", "format": 3, **fields, "rev": revs[-1], "created": at, "updated": at}
    versions = [{"rev": n, "saved": at, **fields, "name": f"Kitchen {n}"} for n in revs]
    old = {"versions": versions, "saves": saves}
    for key, data in (("designs", {"d0000001": design}), ("design_history", {"d0000001": old, "dgone": old})):
        name = f"{DOMAIN}.{key}"
        hass_storage[name] = {"version": 1, "minor_version": 1, "key": name, "data": {"designs": data}}


async def test_the_history_of_0_4_10_is_taken_over_also_after_a_way_back(hass, hass_storage):
    """@req HA-304 Planted: the old store not read, or its count lost. Watched: an empty history."""
    _stored_as_0_4_10(hass_storage, range(11, 61), 60)
    store = DesignStore(hass)
    await store.async_load()
    history = await store.async_history("d0000001")
    assert (history["kept"], history["saves"], history["dropped"]) == (50, 60, 10)
    assert f"{DOMAIN}.design_history" not in hass_storage
    assert list(_files(hass)) == ["d0000001.json.xz"]
    _stored_as_0_4_10(hass_storage, range(61, 64), 3)  # 0.4.10 again for three saves, then this release
    store = DesignStore(hass)
    await store.async_load()
    history = await store.async_history("d0000001")
    assert (history["kept"], history["saves"], history["dropped"]) == (53, 63, 10)
    assert (await store.async_version("d0000001", 11))["name"] == "Kitchen 11"


def _weight(hass) -> int:
    """What all saved versions take on the disk."""
    return sum(f.stat().st_size for f in Path(hass.config.path(*FOLDER)).iterdir())


async def test_the_versions_of_a_large_design_stay_small(hass):
    """@req HA-304 Planted: packed with the preset's own 256 KB. Watched: 100 versions of 400 KB took 6 MB; and, past
    the bound, that the newest stay and the count tells of the rest."""
    kept, rng = Versions(hass), random.Random(4)
    body = "".join(rng.choices("abcdefghijklmnopqrstuvwxyz0123456789", k=400_000))
    await kept.async_add("big", *({"rev": n, "saved": "", "spec": {"n": n, "body": body}} for n in range(1, 101)))
    entry = await kept.async_read("big")
    revs = [v["rev"] for v in entry["versions"]]
    assert revs == list(range(101 - len(revs), 101)) and 80 < len(revs) < 100 and entry["saves"] == 100
    assert _weight(hass) < 1_000_000


async def test_a_start_reads_no_versions(hass):
    """@req HA-304"""
    await DesignStore(hass).async_create({"name": "Kitchen", "spec": {"pages": PAGES}})
    with patch.object(Versions, "_read", side_effect=AssertionError("read at start")):
        await DesignStore(hass).async_load()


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
    with patch.object(Versions, "async_take_over", return_value=False):
        store = DesignStore(hass)
        await store.async_load()
        await store._versions.async_remove("d0000001")
        await store.async_update("d0000001", {"name": "Attic"})
    store = DesignStore(hass)
    await store.async_load()
    assert (await store.async_history("d0000001"))["dropped"] == 10


async def test_a_damaged_file_is_put_aside_not_written_over(hass, caplog):
    """@req HA-304 Planted: written over. Watched: no trace of the earlier versions."""
    store = DesignStore(hass)
    await store.async_load()
    made = await store.async_create({"name": "Kitchen", "spec": {"pages": PAGES}})
    path = Path(hass.config.path(*FOLDER)) / f"{made['id']}.json.xz"
    path.write_bytes(b"torn")
    await store.async_update(made["id"], {"name": "Hall"})
    assert path.with_suffix(".damaged1").read_bytes() == b"torn" and "cannot be read" in caplog.text
    assert [v["rev"] for v in (await store.async_history(made["id"]))["versions"]] == [2, 1]
    path.write_bytes(b"torn again")
    with pytest.raises(VersionNotFound, match=r"Hall.*damaged2"):  # the person is told, once
        await store.async_history(made["id"])
    assert path.with_suffix(".damaged1").read_bytes() == b"torn"
    assert path.with_suffix(".damaged2").read_bytes() == b"torn again"
    assert (await store.async_history(made["id"]))["versions"] == []


async def test_a_design_that_came_back_older_keeps_its_next_saves(hass):
    """@req HA-304 Planted: a number kept already skipped. Watched: after a power cut the saves 4 and 5 were missing."""

    def version(rev, name):
        return {"rev": rev, "saved": "", "name": name, "spec": {}}

    kept = Versions(hass)
    for n in range(1, 6):
        await kept.async_add("d", version(n, f"before {n}"))
    await kept.async_add("d", version(3, "before 3"), version(4, "after 4"))
    await kept.async_add("d", version(4, "after 4"), version(5, "after 5"))
    await kept.async_add("d", version(5, "after 5"), version(6, "after 6"))
    entry = await kept.async_read("d")
    names = ["before 1", "before 2", "before 3", "after 4", "after 5", "after 6"]
    assert [(v["rev"], v["name"]) for v in entry["versions"]] == list(enumerate(names, 1)) and entry["saves"] == 6


async def test_a_design_is_deleted_though_its_versions_stay(hass, caplog):
    """@req HA-304"""
    store = DesignStore(hass)
    made = await store.async_create({"name": "Kitchen", "spec": {"pages": PAGES}})
    with patch.object(Path, "unlink", side_effect=PermissionError("read only")):
        await store.async_delete(made["id"])
    assert store.get(made["id"]) is None and "could not be removed" in caplog.text


async def test_a_restore_is_a_new_save_and_can_itself_be_undone(hass):
    store = DesignStore(hass)
    await store.async_load()
    made = await store.async_create({"name": "Kitchen", "spec": {"pages": PAGES}})
    await store.async_update(made["id"], {"spec": {"pages": [{"tiles": []}]}})
    back = await store.async_restore(made["id"], 1, base_rev=2)
    assert (back["rev"], back["spec"]["pages"][0]["tiles"][0]["entity"]) == (3, "light.kitchen")
    assert [v["rev"] for v in (await store.async_history(made["id"]))["versions"]] == [3, 2, 1]
    undone = await store.async_restore(made["id"], 2)
    assert undone["spec"]["pages"] == [{"tiles": []}]
    with pytest.raises(DesignConflict):
        await store.async_restore(made["id"], 1, base_rev=2)


async def test_a_design_saved_before_history_keeps_the_version_its_first_save_replaces(hass, hass_storage):
    design = {"id": "d0000001", "format": 2, "name": "Kitchen", "board": None, "area_id": None,
              "spec": {"pages": PAGES}, "rev": 7, "created": "2026-01-01T00:00:00+00:00",
              "updated": "2026-01-02T00:00:00+00:00"}  # fmt: skip
    hass_storage[f"{DOMAIN}.designs"] = {"version": 1, "minor_version": 3, "key": f"{DOMAIN}.designs",
                                         "data": {"designs": {"d0000001": design}}}  # fmt: skip
    store = DesignStore(hass)
    await store.async_load()
    assert (await store.async_history("d0000001"))["versions"] == []
    await store.async_update("d0000001", {"spec": {"pages": [{"tiles": []}]}})
    history = await store.async_history("d0000001")
    assert [v["rev"] for v in history["versions"]] == [8, 7] and history["dropped"] == 0
    await store.async_delete("d0000001")
    with pytest.raises(DesignNotFound):
        await store.async_history("d0000001")


async def test_copy_layout_takes_the_tiles_and_keeps_name_board_and_look(hass):
    store = DesignStore(hass)
    await store.async_load()
    source = await store.async_create(
        {"name": "Hall", "spec": {"pages": PAGES, "layout": "scroll", "theme": "ha_light", "title": "Hall"}}
    )
    target = await store.async_create(
        {"name": "Kitchen", "board": "dlc35010r", "spec": {"pages": [{"tiles": []}], "theme": "ha_dark"}}
    )
    copied = await store.async_copy_layout(target["id"], source["id"], base_rev=1)
    assert (copied["name"], copied["board"], copied["rev"]) == ("Kitchen", "dlc35010r", 2)
    assert copied["spec"]["pages"] == store.get(source["id"])["spec"]["pages"]
    assert (copied["spec"]["layout"], copied["spec"]["theme"], copied["spec"].get("title")) == (
        "scroll", "ha_dark", None,
    )  # fmt: skip
    assert store.get(source["id"])["rev"] == 1


async def test_history_restore_and_copy_layout_over_the_api(hass, ws):
    made = await ok(ws, type=f"{T}/create", name="Kitchen", board="dlc35010r", pages=PAGES)
    other = await ok(ws, type=f"{T}/create", name="Hall", pages=[{"tiles": [{"entity": "sensor.outside"}]}])
    await ok(ws, type=f"{T}/update", design_id=made["id"], base_rev=1, design={"pages": [{"tiles": []}]})
    history = await ok(ws, type=f"{T}/history", design_id=made["id"])
    assert [v["rev"] for v in history["versions"]] == [2, 1] and history["dropped"] == 0
    back = await ok(ws, type=f"{T}/restore", design_id=made["id"], rev=1, base_rev=2)
    assert (back["rev"], len(back["pages"][0]["tiles"]), back["updates"]) == (3, 2, [])
    gone = await call(ws, type=f"{T}/restore", design_id=made["id"], rev=99)
    assert (gone["error"]["code"], gone["error"]["translation_key"]) == ("not_found", "no_version")
    stale = await call(ws, type=f"{T}/restore", design_id=made["id"], rev=1, base_rev=2)
    assert stale["error"]["code"] == "conflict"
    copied = await ok(ws, type=f"{T}/copy_layout", design_id=made["id"], from_id=other["id"], base_rev=3)
    assert (copied["name"], copied["pages"][0]["tiles"][0]["entity"]) == ("Kitchen", "sensor.outside")
    itself = await call(ws, type=f"{T}/copy_layout", design_id=made["id"], from_id=made["id"])
    assert itself["error"]["translation_key"] == "copy_layout_self"
    missing = await call(ws, type=f"{T}/copy_layout", design_id=made["id"], from_id="dnope")
    assert missing["error"]["code"] == "not_found"


async def test_a_taken_name_is_numbered_never_refused(hass):
    """HA-56: a name a design or a built-in screen holds is stored as "Name 2", "Name 3"; a rename too."""
    store = DesignStore(hass)
    await store.async_load()
    first = await store.async_create({"name": "Kitchen"})
    assert (await store.async_create({"name": "kitchen"}))["name"] == "kitchen 2"
    assert (await store.async_create({"name": "Kitchen"}))["name"] == "Kitchen 3"
    assert (await store.async_create({"name": "Room"}))["name"] == "Room 2"
    other = await store.async_create({"name": "Hall"})
    assert (await store.async_update(other["id"], {"name": "Kitchen"}))["name"] == "Kitchen 4"
    assert (await store.async_update(first["id"], {"name": "Kitchen"}))["name"] == "Kitchen"
    long = "x" * 60
    await store.async_create({"name": long})
    assert (await store.async_create({"name": long}))["name"] == "x" * 58 + " 2"
    dup = await store.async_duplicate(first["id"])
    assert dup["name"] == "Kitchen copy"
    assert (await store.async_duplicate(first["id"]))["name"] == "Kitchen copy 2"


async def test_boards_are_catalogue_ids_or_a_glass(hass):
    store = DesignStore(hass)
    await store.async_load()
    made = await store.async_create({"name": "Custom", "board": {"w": 1024, "h": 600, "dpi": 170}})
    assert made["board"] == {"w": 1024, "h": 600, "dpi": 170, "shape": "rect", "touch": True, "color": "rgb565"}
    assert (await store.async_create({"name": "Unsure"}))["board"] is None
    with pytest.raises(vol.Invalid):
        await store.async_create({"name": "Chip", "board": "esp32c3"})  # a model id, not a board to buy


async def test_yaml_round_trip(hass):
    store = DesignStore(hass)
    await store.async_load()
    made = await store.async_import_yaml("Hall", "title: Hall\ntiles:\n  - light.kitchen\n")
    text = store.export_yaml(made["id"])
    assert (await store.async_import_yaml("Hall 2", text))["spec"] == made["spec"]
    with pytest.raises(vol.Invalid):
        await store.async_import_yaml("Bad", "tiles: [not an entity]\n")


def test_the_editors_view_round_trips():
    design = {"id": "d1", "name": "K", "board": None, "rev": 3, "created": "c", "updated": "u"}
    spec = {"title": "K", "theme": "ha_dark", "layout": "scroll", "pages": PAGES}
    shown = view({**design, "spec": spec}, ["p1"])
    assert (shown["pages"], shown["title"], shown["theme"], shown["panels"]) == (PAGES, "K", "ha_dark", ["p1"])
    assert shown["layout"] == "scroll" and view({**design, "spec": {"pages": PAGES}}, [])["layout"] is None
    assert spec_of(shown) == spec
    flat = view({**design, "spec": {"tiles": ["light.kitchen"]}}, [])
    assert flat["pages"] == [{"tiles": ["light.kitchen"]}]
    room = view({**design, "spec": {"area": "this"}}, [])
    assert (room["pages"], room["area"]) == ([], "this")
    assert spec_of(room) == {"area": "this"}


# --- designs over the API -------------------------------------------------------------------


async def test_create_list_update_delete(hass, ws):
    made = await ok(ws, type=f"{T}/create", name="Kitchen", board="dlc35010r", pages=PAGES, theme="ha_dark")
    assert (made["rev"], made["panels"], made["theme"]) == (1, [], "ha_dark")
    assert [d["name"] for d in (await ok(ws, type=f"{T}/list"))["designs"]] == ["Kitchen"]
    edited = {**made, "name": "Kitchen wall"}
    saved = await ok(ws, type=f"{T}/update", design_id=made["id"], base_rev=1, design=edited)
    assert (saved["name"], saved["rev"], saved["updates"]) == ("Kitchen wall", 2, [])
    stale = await call(ws, type=f"{T}/update", design_id=made["id"], base_rev=1, design=edited)
    assert stale["error"]["code"] == "conflict"
    bad = await call(ws, type=f"{T}/update", design_id=made["id"], design={"pages": [{"tiles": ["nope"]}]})
    assert bad["error"]["code"] == "invalid_design"
    await ok(ws, type=f"{T}/delete", design_id=made["id"])
    assert (await call(ws, type=f"{T}/get", design_id=made["id"]))["error"]["code"] == "not_found"


async def test_subscribe_sends_the_list_on_every_save(hass, ws):
    await ws.send_json_auto_id({"type": f"{T}/subscribe"})
    assert (await ws.receive_json())["success"]
    assert (await ws.receive_json())["event"] == {"designs": []}
    await ws.send_json_auto_id({"type": f"{T}/create", "name": "Hall"})
    event = await ws.receive_json()
    assert [d["name"] for d in event["event"]["designs"]] == ["Hall"]


# --- compile --------------------------------------------------------------------------------


async def test_compile_places_every_tile(hass, ws):
    design = {"name": "K", "pages": [{"title": "K", "tiles": [*PAGES[0]["tiles"], {"entity": "light.gone"}]}]}
    result = await ok(ws, type=f"{T}/compile", design=design, board="dlc35010r")
    assert result["ok"]  # a gone entity is a warning the editor badges (HA-13); it compiles
    assert (result["verdict"], result["columns"], result["pages"]) == ("fits", 2, 1)
    assert result["screen"]["document"]["lumilang"] == 1
    placed = [(t["index"], t["col"], t["row"], t["span"], t["shown_size"]) for t in result["layout"][0]["tiles"]]
    # 1x1 light, then the 2x1 fan does not fit its row and starts the next; the gone light fills the first gap.
    assert placed == [(0, 0, 0, 1, "1x1"), (2, 1, 0, 1, "1x1"), (1, 0, 1, 2, "2x1")]
    assert [(f["code"], f["index"]) for f in result["findings"]] == [("missing_entity", 2)]
    assert result["layout"][0]["title"] == "K"


async def test_a_design_keeps_its_layout_and_a_page_may_choose_its_own(hass, ws):
    pages = [
        {"title": "A", "tiles": PAGES[0]["tiles"]},
        {"title": "B", "layout": "carousel", "tiles": [{"entity": "light.kitchen"}]},
    ]
    made = await ok(ws, type=f"{T}/create", name="L", board="dlc35010r", pages=pages, layout="scroll")
    assert (made["layout"], made["pages"]) == ("scroll", pages)
    kept = await ok(ws, type=f"{T}/update", design_id=made["id"], design={"title": "T"})
    assert kept["layout"] == "scroll"
    cleared = await ok(ws, type=f"{T}/update", design_id=made["id"], design={"layout": None})
    assert cleared["layout"] is None
    result = await ok(ws, type=f"{T}/compile", design={"layout": "scroll", "pages": pages}, board="dlc35010r")
    assert [p["layout"] for p in result["layout"]] == ["scroll", "carousel"] and result["verdict"] == "scrolls"
    refused = await call(ws, type=f"{T}/create", name="Bad", pages=pages, layout="masonry")
    assert not refused["success"]


async def test_compile_on_a_board_with_no_touch(hass, ws):
    result = await ok(ws, type=f"{T}/compile", design={"pages": PAGES}, board="nm-epd-420")
    assert not _handlers(result["screen"]["document"]["root"])
    broken = await ok(ws, type=f"{T}/compile", design={"pages": [{"tiles": 3}]}, board="dlc35010r")
    assert not broken["ok"] and broken["findings"][0]["code"] == "compile"


async def test_a_start_design_that_gives_one_tile_the_whole_glass_opens_without_a_warning(hass, ws):  # @req HA-240
    """The Thermostat start design is one 2x2 tile on a page of layout focus: it fills the glass, nothing is narrowed;
    a round glass that makes a page of tiles one at a time, unasked, still says what it narrows."""
    hass.states.async_set("climate.heatpump", "heat", {"friendly_name": "HeatPump", "hvac_modes": ["heat", "off"]})
    tile = {"entity": "climate.heatpump", "size": "2x2"}

    async def narrowed(board, **design):
        result = await ok(ws, type=f"{T}/compile", design={"pages": [{"tiles": [tile]}], **design}, board=board)
        return [f for f in result["findings"] if f["code"] == "narrowed"]

    assert await narrowed("gc9a01") != []
    assert await narrowed("gc9a01", layout="focus") == []


async def test_compile_says_how_a_board_takes_a_design(hass, ws):
    tiles = [{"entity": "switch.fan", "size": "2x1"}, *[{"entity": "light.kitchen"}] * 30]
    small = await ok(ws, type=f"{T}/compile", design={"pages": [{"tiles": tiles}]}, board="esp32_2432s024")
    assert small["columns"] == 1 and small["verdict"] == "split" and small["pages"] > 1
    narrowed = [f for f in small["findings"] if f["code"] == "narrowed"]
    assert narrowed == [
        {"severity": "warning", "code": "narrowed", "index": 0, "page": 0, "columns": 1}
        | {"message": "shown 1 column wide on this board"}
    ]
    assert sum(len(p["tiles"]) for p in small["layout"]) == 31  # every tile lands on exactly one page
    round_face = await ok(ws, type=f"{T}/compile", design={"pages": [{"tiles": tiles}]}, board="gc9a01")
    assert round_face["verdict"] == "focus"


async def test_compile_says_what_is_not_shown_yet(hass, ws):
    tile = {"entity": "switch.fan", "hold": {"page": 1}, "features": [], "while": [{"state": "on", "color": "fg"}]}
    result = await ok(ws, type=f"{T}/compile", design={"pages": [{"tiles": [tile]}]}, board="dlc35010r")
    assert {f["code"] for f in result["findings"]} == {"hold_pending", "while_pending"}
    bad = await ok(ws, type=f"{T}/compile", design={"pages": [{"tiles": [{**tile, "while": [{}]}]}]})
    assert not bad["ok"]


async def test_compile_says_which_sizes_a_board_cannot_show(hass, ws):
    """A 2x2 shade (position and tilt, three rows) is taller than the 2.4"'s two grid rows: it's shown smaller,
    both rails kept, with a finding; the size picker learns 2x2 needs 3 rows where 2 fit. The 3.5" has three."""
    hass.states.async_set(
        "cover.shade", "open", {"current_position": 40, "current_tilt_position": 50, "supported_features": 255}
    )
    design = {"pages": [{"tiles": [{"entity": "cover.shade", "size": "2x2"}]}]}
    assert (await ok(ws, type=f"{T}/compile", design=design, board="dlc35010r"))["tall"] == {}
    small = await ok(ws, type=f"{T}/compile", design=design, board="esp32_2432s024")
    assert (small["rows_fit"], small["tall"]) == (2, {"0": {"2x2": 3}})
    (short,) = (f for f in small["findings"] if f["code"] == "shortened")
    assert (short["size"], short["fitted"], short["index"]) == ("2x2", "2x1", 0)
    assert "t0.tilt" in small["screen"]["actions"]  # the tilt rail stays
    big = await ok(ws, type=f"{T}/compile", design=design, board="esp32_8048s070c")
    assert big["tall"] == {} and not [f for f in big["findings"] if f["code"] == "shortened"]


async def test_compile_for_the_editors_renderer(hass, ws):
    """`preview`: the page for the editor's renderer, which takes no dn/lumilang/theme: the look's colours in the
    document, the bindings as they are now in `values`; `glass` wears an HA look light or dark."""
    plain = await ok(ws, type=f"{T}/compile", design={"pages": PAGES}, board="dlc35010r")
    assert "values" not in plain["screen"] and "surface-1" in json.dumps(plain["screen"]["document"])
    dark = await ok(ws, type=f"{T}/compile", design={"pages": PAGES}, board="dlc35010r", preview=True)
    screen = dark["screen"]
    assert screen["values"]["t0.on"] == 1 and screen["values"]["t1.on"] == 0  # the light is on, the fan off
    assert screen["theme"]["mode"] == "dark" and screen["theme"]["colors"]["bg"] == "#111111"
    assert "surface-1" not in json.dumps(screen["document"])  # tokens are the look's colours
    assert dark["layout"] == plain["layout"]
    light = await ok(ws, type=f"{T}/compile", design={"pages": PAGES}, board="dlc35010r", preview=True, glass="light")
    assert light["screen"]["theme"]["mode"] == "light" and light["screen"]["document"] != screen["document"]
    own = await ok(ws, type=f"{T}/compile", design={"theme": "panel", "pages": PAGES}, preview=True, glass="light")
    assert own["screen"]["theme"] is None  # the panel's own look: its tokens, whatever the glass
    paper = await ok(ws, type=f"{T}/compile", design={"pages": PAGES}, board="nm-epd-420", preview=True, glass="dark")
    assert paper["screen"]["theme"] is None  # e-paper: its renderer themes it, white paper, as on glass
    assert "surface-1" in json.dumps(paper["screen"]["document"])  # tokens, not the look's colours
    hass.states.async_set("switch.fan", "on", {"friendly_name": "Fan"})
    again = await ok(ws, type=f"{T}/compile", design={"pages": PAGES}, board="dlc35010r", preview=True)
    assert again["screen"]["values"]["t1.on"] == 1


async def test_compile_with_a_panels_caps_draws_as_that_panel(hass, ws):
    """A catalogue board names no features; the panel a design is on does. `caps` compiles as for that panel (its mdi
    icons), so the editor's glass shows what the panel shows; without them the board's own glyphs."""
    board = await ok(ws, type=f"{T}/compile", design={"pages": PAGES}, board="dlc35010r", preview=True)
    assert "mdi:" not in json.dumps(board["screen"]["document"])
    caps = ["mdi", "tint_state", "theme"]
    panel = await ok(ws, type=f"{T}/compile", design={"pages": PAGES}, board="dlc35010r", preview=True, caps=caps)
    assert "mdi:lightbulb" in json.dumps(panel["screen"]["document"])
    assert panel["layout"] == board["layout"]  # the same places: only how a tile is drawn follows the panel


async def test_compile_without_a_board_uses_the_recommended_one(hass, ws):
    result = await ok(ws, type=f"{T}/compile", design={"pages": PAGES})
    assert result["board"] == "dlc35010r"


async def test_light_features_choose_its_controls(hass, ws):
    async def kind(tile):
        result = await ok(ws, type=f"{T}/compile", design={"pages": [{"tiles": [tile]}]}, board="dlc35010r")
        grid = next(c for c in result["screen"]["document"]["root"]["children"] if c.get("id") == "grid")
        return grid["children"][0]["type"]

    light = {"entity": "light.kitchen", "size": "2x1"}
    # The 3.5" has two columns: a 2x1 tile's control sits beside its name, one row tall.
    assert await kind(light) == "dimmer_more_row"
    assert await kind({**light, "features": ["brightness"]}) == "dimmer_row"
    assert await kind({**light, "features": []}) == "tile"


# --- boards, palette ------------------------------------------------------------------------


async def test_boards(hass, ws):
    boards = (await ok(ws, type=f"{DOMAIN}/boards/list"))["boards"]
    ids = [b["id"] for b in boards]
    assert sorted(ids) == sorted(CATALOGUE) and ids[0] == "esp32_8048s070c"  # largest glass first
    assert [b["id"] for b in boards if b["recommended"]] == ["dlc35010r"]
    crow = next(b for b in boards if b["id"] == "dlc35010r")
    assert (crow["w"], crow["h"], crow["dpi"], crow["touch"], crow["kind"]) == (480, 320, 165, True, "lcd")
    listed = await ok(ws, type=f"{DOMAIN}/boards/list")  # the input types and each kind's inputs  @req HA-5
    assert "onoff" in listed["types"] and listed["inputs"]["light"][0] == {
        "name": "on",
        "type": "onoff",
        "part": None,
        "size": None,
        "domains": ["light"],
    }


async def test_palette(hass, ws):
    area = ar.async_get(hass).async_create("Kitchen")
    pantry = er.async_get(hass).async_get_or_create("light", "test", "p1", suggested_object_id="pantry")
    er.async_get(hass).async_update_entity(pantry.entity_id, area_id=area.id)
    hass.states.async_set(pantry.entity_id, "off", {"friendly_name": "Pantry", "supported_color_modes": ["onoff"]})
    pal = await ok(ws, type=f"{DOMAIN}/palette")
    light = next(i for i in pal["items"] if i["entity_id"] == "light.kitchen")
    assert (light["kind"], light["controllable"], light["features"]) == ("light", True, ["brightness", "color"])
    assert pal["areas"][0]["name"] == "Kitchen"
    assert [o["type"] for o in light["offers"]] == ["value", "onoff", "number"]  # @req HA-5
    kitchen = await ok(ws, type=f"{DOMAIN}/palette", area_id=area.id)
    assert [(i["entity_id"], i["features"]) for i in kitchen["items"]] == [(pantry.entity_id, [])]
    sensors = await ok(ws, type=f"{DOMAIN}/palette", controllable=False)
    assert [i["entity_id"] for i in sensors["items"]] == ["sensor.outside"]
    found = await ok(ws, type=f"{DOMAIN}/palette", search="fan")
    assert [i["entity_id"] for i in found["items"]] == ["switch.fan"]


async def test_editor_is_for_admins(hass, hass_ws_client, hass_read_only_access_token):
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await call(client, type=f"{T}/list"))["error"]["code"] == "unauthorized"


# --- panels ---------------------------------------------------------------------------------


async def test_assign_follows_saves_and_shows_in_the_select(hass, mqtt_mock, panel_entry, hass_ws_client):
    client = await hass_ws_client(hass)
    _states(hass)
    panel = panel_entry.runtime_data
    made = await ok(client, type=f"{T}/create", name="Kitchen", pages=PAGES)
    assigned = await ok(client, type=f"{T}/assign", design_id=made["id"], panel_ids=[panel.panel_id])
    assert assigned["panels"][0]["design_id"] == made["id"]
    await hass.async_block_till_done()
    assert (panel.design, panel.current_screen) == (made["id"], "Kitchen")
    assert "Kitchen" in panel.screens()
    assert (await ok(client, type=f"{T}/get", design_id=made["id"]))["panels"] == [panel.panel_id]
    docs = len(published(mqtt_mock, "dn/lumilang/doc"))
    fan_only = {"pages": [{"tiles": ["switch.fan"]}]}
    saved = await ok(client, type=f"{T}/update", design_id=made["id"], base_rev=1, design=fan_only)
    assert saved["updates"] == [{"panel_id": panel.panel_id, "updated": True}]
    await hass.async_block_till_done()
    assert len(published(mqtt_mock, "dn/lumilang/doc")) == docs + 1
    assert set(panel.screen["tiles"].values()) == {"switch.fan"}
    # display-fleet HA-13: a broken binding is a warning; the save still goes out to the panel.
    broken = {"pages": [{"tiles": ["switch.fan", "light.gone"]}]}
    saved = await ok(client, type=f"{T}/update", design_id=made["id"], base_rev=2, design=broken)
    assert saved["updates"] == [{"panel_id": panel.panel_id, "updated": True}]
    await hass.async_block_till_done()
    assert len(published(mqtt_mock, "dn/lumilang/doc")) == docs + 2
    assert set(panel.screen["tiles"].values()) == {"switch.fan", "light.gone"}
    listed = (await ok(client, type=f"{DOMAIN}/panels/list"))["panels"]
    assert (listed[0]["design_id"], listed[0]["screen"]) == (made["id"], "Kitchen")


async def test_a_deleted_design_stays_on_the_glass(hass, mqtt_mock, panel_entry, hass_ws_client):
    client = await hass_ws_client(hass)
    panel = panel_entry.runtime_data
    made = await ok(client, type=f"{T}/create", name="Hall", pages=[{"tiles": ["switch.fan"]}])
    await ok(client, type=f"{T}/assign", design_id=made["id"], panel_ids=[panel.panel_id])
    doc = panel.screen["document"]
    await ok(client, type=f"{T}/delete", design_id=made["id"])
    await hass.async_block_till_done()
    assert panel.design is None and panel.screen["document"] == doc


async def test_unassign_goes_back_to_the_room(hass, mqtt_mock, panel_entry, hass_ws_client):
    client = await hass_ws_client(hass)
    panel = panel_entry.runtime_data
    made = await ok(client, type=f"{T}/create", name="Hall", pages=[{"tiles": ["switch.fan"]}])
    await ok(client, type=f"{T}/assign", design_id=made["id"], panel_ids=[panel.panel_id])
    back = await ok(client, type=f"{T}/unassign", panel_ids=[panel.panel_id])
    assert panel.current_screen == "room"
    # HA-121: what each panel answered, as designs/assign gives it (none waited for here), and nothing failed.
    assert (back["errors"], back["reports"]) == ({}, {panel.panel_id: None})
    missing = await call(client, type=f"{T}/assign", design_id=made["id"], panel_ids=["nope"])
    assert missing["error"]["code"] == "not_found"


async def test_the_select_shows_a_design_by_name(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    made = await hass.data[DESIGNS].async_create({"name": "Hall", "spec": {"tiles": ["switch.fan"]}})
    await panel.async_show_screen("Hall")
    assert panel.design == made["id"]


async def test_a_restart_restores_the_design(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    made = await hass.data[DESIGNS].async_create({"name": "Hall", "spec": {"tiles": ["switch.fan"]}})
    await panel.async_show_design(made["id"])
    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    await hass.async_block_till_done()
    assert panel_entry.runtime_data.design == made["id"]


async def test_panels_subscription_follows_assignments(hass, mqtt_mock, panel_entry, hass_ws_client):
    client = await hass_ws_client(hass)
    panel = panel_entry.runtime_data
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/subscribe"})
    assert (await client.receive_json())["success"]
    first = (await client.receive_json())["event"]["panels"]
    assert first[0]["panel_id"] == panel.panel_id and first[0]["design_id"] is None
    made = await hass.data[DESIGNS].async_create({"name": "Hall", "spec": {"tiles": ["switch.fan"]}})
    await panel.async_show_design(made["id"])
    while (event := (await client.receive_json())["event"]["panels"])[0]["design_id"] is None:
        pass
    assert event[0]["design_id"] == made["id"]


# --- try it ---------------------------------------------------------------------------------


async def test_try_runs_a_design_for_the_editor_and_names_what_a_tap_would_run(hass, ws):
    """Try it acts on nothing: a tap's action is named in a `would_run` event, and no service is called."""
    calls = async_mock_service(hass, "switch", "turn_on")
    hass.states.async_set("switch.fan", "off", {"friendly_name": "Fan"})
    design = {"pages": [{"tiles": ["switch.fan"]}]}
    await ws.send_json_auto_id({"type": f"{T}/try", "design": design, "board": "dlc35010r"})
    reply = await ws.receive_json()
    assert reply["success"], reply
    sub = reply["id"]
    leaves = {}
    while len(leaves) < 3:
        event = (await ws.receive_json())["event"]
        leaves[event["leaf"]] = event["payload"]
    assert set(leaves) == {"dn/lumilang/theme", "dn/lumilang/doc", "dn/lumilang/state"}
    assert json.loads(leaves["dn/lumilang/doc"])["lumilang"] == 1
    tid = next(k for k in json.loads(leaves["dn/lumilang/state"]) if k.endswith(".on")).split(".")[0]
    tap = json.dumps({"v": f"{tid}.tap", "value": 1})
    assert (await ok(ws, type=f"{T}/try_emit", subscription=sub, leaf="up/lumilang/emit", payload=tap)) is None
    await hass.async_block_till_done()
    assert calls == []
    assert (await ws.receive_json())["event"] == {"would_run": ["switch.turn_on · Fan"]}
    assert set((await ws.receive_json())["event"]) == {"true"}  # what the finger left goes back to the device's value
    hass.states.async_set("switch.fan", "on", {"friendly_name": "Fan"})  # values shown stay live
    event = (await ws.receive_json())["event"]
    assert event["leaf"] == "dn/lumilang/patch" and json.loads(event["payload"])[f"{tid}.on"] == 1
    await ok(ws, type="unsubscribe_events", subscription=sub)
    gone = await call(ws, type=f"{T}/try_emit", subscription=sub, leaf="up/lumilang/emit", payload=tap)
    assert gone["error"]["code"] == "not_found"


async def test_try_with_a_panels_stamp_cap_turns_its_pages_by_stamped_patches(hass, ws):
    """Try it drawn with the panel's caps keeps that panel's stamp rule too: a page turn is a stamped patch."""
    for n in range(8):
        hass.states.async_set(f"switch.s{n}", "off", {"friendly_name": f"S{n}"})
    design = {
        "pages": [{"tiles": [f"switch.s{n}" for n in range(4)]}, {"tiles": [f"switch.s{n}" for n in range(4, 8)]}]
    }
    caps = ["mdi", "state_stamp", "theme", "tint_state"]
    await ws.send_json_auto_id({"type": f"{T}/try", "design": design, "board": "dlc35010r", "caps": caps})
    reply = await ws.receive_json()
    assert reply["success"], reply
    sub = reply["id"]
    leaves = {}
    while len(leaves) < 3:
        event = (await ws.receive_json())["event"]
        leaves[event["leaf"]] = event["payload"]
    swipe = json.dumps({"v": "page.next", "from": "swipe"})
    await ws.send_json_auto_id(
        {"type": f"{T}/try_emit", "subscription": sub, "leaf": "up/lumilang/emit", "payload": swipe}
    )
    patch = None
    while patch is None:  # the emit's reply and any event before the page's patch
        got = await ws.receive_json()
        event = got.get("event") or {}
        if event.get("leaf") == "dn/lumilang/patch" and "page" in event["payload"]:
            patch = json.loads(event["payload"])
    assert "~o" in patch, patch  # stamped, as the panel that announced state_stamp expects
    await ok(ws, type="unsubscribe_events", subscription=sub)


async def test_try_by_a_session_the_client_names(hass, ws):
    calls = async_mock_service(hass, "switch", "turn_on")
    design = {"pages": [{"tiles": ["switch.fan"]}]}
    await ws.send_json_auto_id({"type": f"{T}/try", "design": design, "session": "tab-1"})
    assert (await ws.receive_json())["success"]
    assert (await ws.receive_json())["event"] == {"session": "tab-1"}
    state = None
    while state is None:
        event = (await ws.receive_json())["event"]
        state = json.loads(event["payload"]) if event["leaf"] == "dn/lumilang/state" else None
    tid = next(k for k in state if k.endswith(".on")).split(".")[0]
    tap = json.dumps({"v": f"{tid}.tap", "value": 1})
    await ok(ws, type=f"{T}/try_emit", session="tab-1", leaf="up/lumilang/emit", payload=tap)
    await hass.async_block_till_done()
    assert calls == [] and "would_run" in (await ws.receive_json())["event"]
    assert set((await ws.receive_json())["event"]) == {"true"}  # what the finger left goes back to the device's value
    again = await call(ws, type=f"{T}/try", design=design, session="tab-1")
    assert again["error"]["code"] == "invalid_design"  # one session per name
    assert (await call(ws, type=f"{T}/try_emit", session="nope", leaf="up/lumilang/emit", payload=tap))["error"][
        "code"
    ] == "not_found"


# --- review fixes ---------------------------------------------------------------------------


async def test_yaml_import_is_plain_yaml(hass, ws):
    for tagged in ("tiles: !include secrets.yaml\n", "title: !env_var SUPERVISOR_TOKEN\ntiles: []\n"):
        reply = await call(ws, type=f"{T}/import", name="Tagged", yaml=tagged)
        assert reply["error"]["code"] == "invalid_design"
    too_big = "tiles: []\n" + "#" * (300 * 1024)
    assert (await call(ws, type=f"{T}/import", name="Big", yaml=too_big))["error"]["code"] == "invalid_design"


async def test_a_partial_update_keeps_the_rest(hass, ws):
    made = await ok(ws, type=f"{T}/create", name="Kitchen", pages=PAGES, theme="ha_dark", title="K")
    saved = await ok(ws, type=f"{T}/update", design_id=made["id"], design={"title": "New"})
    assert (saved["title"], saved["theme"], saved["pages"]) == ("New", "ha_dark", PAGES)
    renamed = await ok(ws, type=f"{T}/update", design_id=made["id"], design={"name": "Hall"})
    assert renamed["pages"] == PAGES


async def test_view_keeps_empty_and_exposed_to():
    design = {"id": "d1", "name": "K", "board": None, "rev": 1, "created": "c", "updated": "u"}
    spec = {"area": "this", "empty": "Nothing here", "exposed_to": "conversation"}
    assert spec_of(view({**design, "spec": spec}, [])) == spec


async def test_a_room_design_compiles(hass, ws):
    area = ar.async_get(hass).async_create("Kitchen")
    fan = er.async_get(hass).async_get_or_create("switch", "test", "f1", suggested_object_id="fan")
    er.async_get(hass).async_update_entity(fan.entity_id, area_id=area.id)
    hass.states.async_set(fan.entity_id, "off", {"friendly_name": "Ceiling fan"})
    result = await ok(ws, type=f"{T}/compile", design={"area": "this"}, area_id=area.id, board="dlc35010r")
    assert result["ok"], result
    assert [t["entity"] for t in result["layout"][0]["tiles"]] == [fan.entity_id]


async def test_epaper_keeps_tile_sizes(hass, ws):
    tiles = [{"entity": "switch.fan", "size": "2x1"}, {"entity": "light.kitchen"}]
    result = await ok(ws, type=f"{T}/compile", design={"pages": [{"tiles": tiles}]}, board="nm-epd-420")
    assert [t["size"] for t in result["layout"][0]["tiles"]] == ["2x1", "1x1"]


async def test_the_compile_error_reply_has_its_shape(hass, ws):
    broken = await ok(ws, type=f"{T}/compile", design={"pages": [{"tiles": 3}]}, board="dlc35010r")
    got = (broken["ok"], broken["checked_by"], broken["board"], broken["verdict"])
    assert got == (False, DOMAIN, "dlc35010r", None)


def _write_screen(folder: str) -> None:
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "hall.yaml"), "w", encoding="utf-8") as f:
        f.write("tiles: []\n")


async def test_a_screen_files_name_is_numbered_and_a_rename_says_so(hass, ws):
    """HA-56 over the API: a create or a rename to a taken name answers the numbered name, never an error."""
    await hass.async_add_executor_job(_write_screen, hass.config.path("lumilang", "screens"))
    await hass.data[FILES].async_poll()
    assert (await ok(ws, type=f"{T}/create", name="hall.yaml"))["name"] == "hall.yaml 2"
    other = await ok(ws, type=f"{T}/create", name="Other")
    saved = await ok(ws, type=f"{T}/update", design_id=other["id"], design={"name": "hall.yaml"})
    assert (saved["name"], saved["renamed"]) == ("hall.yaml 3", True)
    assert "renamed" not in await ok(ws, type=f"{T}/update", design_id=other["id"], design={"name": "Mine"})


async def test_seed_over_the_api(hass, ws):
    made = await ok(ws, type=f"{T}/seed")
    assert made["name"] == "Clock (sample)" and made["pages"] == [{"tiles": [{"tile": "clock"}]}]
    assert await ok(ws, type=f"{T}/seed") is None
    assert [d["id"] for d in (await ok(ws, type=f"{T}/list"))["designs"]] == [made["id"]]


async def test_the_first_display_starts_in_home_assistants_look_in_the_pages_mode(hass, ws):
    """2026-10-11: not the panel's own theme: HA's, light where HA is light."""
    made = await ok(ws, type=f"{T}/seed", theme="ha_light")
    assert made["theme"] == "ha_light"


@pytest.mark.parametrize(
    "msg",
    [
        {"type": f"{T}/create", "name": "X"},
        {"type": f"{T}/seed"},
        {"type": f"{T}/update", "design_id": "d", "design": {}},
        {"type": f"{T}/delete", "design_id": "d"},
        {"type": f"{T}/duplicate", "design_id": "d"},
        {"type": f"{T}/import", "name": "X", "yaml": "tiles: []"},
        {"type": f"{T}/assign", "design_id": "d", "panel_ids": []},
        {"type": f"{T}/unassign", "panel_ids": []},
        {"type": f"{T}/try", "design": {}},
        {"type": f"{T}/try_emit", "session": "s", "leaf": "up/lumilang/emit", "payload": "{}"},
        {"type": f"{T}/compile", "design": {}},
        {"type": f"{T}/history", "design_id": "d"},
        {"type": f"{T}/restore", "design_id": "d", "rev": 1},
        {"type": f"{T}/copy_layout", "design_id": "d", "from_id": "e"},
    ],
)
async def test_mutating_commands_are_for_admins(hass, hass_ws_client, hass_read_only_access_token, msg):
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await call(client, **msg))["error"]["code"] == "unauthorized"


async def test_a_new_panel_shows_in_the_subscription(hass, mqtt_mock, entry, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/subscribe"})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"]["panels"] == []
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    event = (await client.receive_json())["event"]["panels"]
    assert [p["panel_id"] for p in event] == [entry.unique_id]


async def test_the_select_follows_design_names(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    calls = []
    panel.async_add_listener(lambda: calls.append(1))
    await hass.data[DESIGNS].async_create({"name": "Hall"})
    assert calls and "Hall" in panel.screens()


async def test_a_save_reports_a_failed_push(hass, mqtt_mock, panel_entry, hass_ws_client):
    client = await hass_ws_client(hass)
    panel = panel_entry.runtime_data
    made = await ok(client, type=f"{T}/create", name="Hall", pages=[{"tiles": ["switch.fan"]}])
    await ok(client, type=f"{T}/assign", design_id=made["id"], panel_ids=[panel.panel_id])
    with patch.object(type(panel), "async_show", side_effect=HomeAssistantError("broker down")):
        saved = await ok(client, type=f"{T}/update", design_id=made["id"], design={"title": "H"})
    assert saved["updates"] == [{"panel_id": panel.panel_id, "updated": False, "why": "broker down"}]


async def test_a_try_closed_while_compiling_starts_nothing(hass, ws):
    sent, gate = [], asyncio.Event()
    real = websocket.async_compile

    async def slow(*args, **kwargs):
        await gate.wait()
        return await real(*args, **kwargs)

    session = TrySession(hass, {"tiles": ["switch.fan"]}, "dlc35010r", None, lambda *a: sent.append(a), Context())
    with patch.object(websocket, "async_compile", slow):
        task = asyncio.ensure_future(session.async_show(0))
        await asyncio.sleep(0)
        session.async_close()  # the editor leaves while it compiles
        gate.set()
        await task
    assert sent == [] and session._bindings is None


async def test_a_page_tile_in_try_opens_the_specs_page(hass, ws):
    """Kitchen splits into two screens on the 3.5"; the page tile's page 2 is Lights, the third screen."""
    spec = {
        "pages": [
            {"title": "Kitchen", "tiles": [{"tile": "page", "page": 2}, *[f"switch.s{n}" for n in range(6)]]},
            {"title": "Lights", "tiles": ["switch.fan"]},
        ]
    }
    sent: list = []
    session = TrySession(hass, spec, "dlc35010r", None, lambda *a: sent.append(a), Context())
    await session.async_show(0)
    assert session.pages == 3 and session.local
    del sent[:]
    await session.async_emit(json.dumps({"v": "t0.tap"}))
    assert session.page == 2
    # The editor's preview holds every page: the page key turns it, as on a panel; no document is sent.
    assert sent == [("dn/lumilang/patch", '{"page": 2.01}')]
    await session.async_emit(json.dumps({"v": "page.prev", "from": "page", "value": 1}))
    assert session.page == 1 and sent[1:] == []  # the renderer turned it: nothing goes back


async def test_empty_and_exposed_to_over_the_api(hass, ws):
    made = await ok(ws, type=f"{T}/create", name="Lounge", area="this", empty="Nothing", exposed_to="conversation")
    assert (made["empty"], made["exposed_to"]) == ("Nothing", "conversation")
    saved = await ok(ws, type=f"{T}/update", design_id=made["id"], design={"empty": "Still nothing"})
    assert (saved["empty"], saved["exposed_to"], saved["area"]) == ("Still nothing", "conversation", "this")


async def test_yaml_aliases_and_huge_designs_are_refused(hass, ws):
    bomb = "a: &a [switch.fan, switch.fan]\nb: &b [*a, *a]\ntiles: *b\n"
    assert (await call(ws, type=f"{T}/import", name="Bomb", yaml=bomb))["error"]["code"] == "invalid_design"
    many = {"pages": [{"tiles": ["switch.fan"] * 241}]}
    assert (await call(ws, type=f"{T}/create", name="Many", **many))["error"]["code"] == "invalid_design"


async def test_a_save_reports_only_its_own_panels(hass, mqtt_mock, panel_entry, hass_ws_client):
    client = await hass_ws_client(hass)
    panel = panel_entry.runtime_data
    shown = await ok(client, type=f"{T}/create", name="Hall", pages=[{"tiles": ["switch.fan"]}])
    other = await ok(client, type=f"{T}/create", name="Other", pages=[{"tiles": ["switch.fan"]}])
    await ok(client, type=f"{T}/assign", design_id=shown["id"], panel_ids=[panel.panel_id])
    saved = await ok(client, type=f"{T}/update", design_id=other["id"], design={"title": "O"})
    assert saved["updates"] == []


async def test_a_try_page_that_fails_is_an_error_event(hass, ws):
    design = {"pages": [{"tiles": ["switch.fan"]}]}
    await ws.send_json_auto_id({"type": f"{T}/try", "design": design, "session": "p"})
    assert (await ws.receive_json())["success"]
    while "leaf" not in (event := (await ws.receive_json())["event"]) or event["leaf"] != "dn/lumilang/state":
        pass
    with patch.object(websocket, "async_compile", side_effect=SpecError("page too big")):
        await ws.send_json_auto_id(
            {
                "type": f"{T}/try_emit",
                "session": "p",
                "leaf": "up/lumilang/emit",
                "payload": json.dumps({"v": "page.next"}),
            }
        )
        got = [await ws.receive_json(), await ws.receive_json()]
    assert {"error": "page too big"} in [m.get("event") for m in got]
    assert any(m.get("success") for m in got)


async def test_a_file_named_like_a_design_stays_reachable(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    await hass.data[DESIGNS].async_create({"name": "hall.yaml", "spec": {"tiles": ["switch.fan"]}})
    await hass.async_add_executor_job(_write_screen, hass.config.path("lumilang", "screens"))
    await hass.data[FILES].async_poll()
    assert "hall.yaml" in panel.screens() and "hall.yaml (file)" in panel.screens()
    await panel.async_show_screen("hall.yaml (file)")
    assert (panel.file, panel.current_screen) == ("hall.yaml", "hall.yaml (file)")


async def test_colour_without_brightness_is_said(hass, ws):
    tile = {"entity": "light.kitchen", "size": "2x1", "features": ["color"]}
    result = await ok(ws, type=f"{T}/compile", design={"pages": [{"tiles": [tile]}]}, board="dlc35010r")
    assert "features_unmet" in {f["code"] for f in result["findings"]}


async def test_compiler_context_for_the_editors_own_compiler(hass, ws) -> None:
    """designs/compiler: what the editor's compiler reads besides hass.states, asked once (display-fleet HA-1)."""
    got = await ok(ws, type=f"{T}/compiler")
    assert got["texts"]["empty"] and got["temp_unit"] == "°C"
    assert got["translations"]["component.light.entity_component._.state.on"] == "On"
    assert all(".state." in k for k in got["translations"])
    assert got["library"] is None  # none loaded (setup loads none in the tests)
    assert set(got["themes"]) == {"themes", "default", "default_dark", "custom"}


# --- wiring (HA-5) --------------------------------------------------------------------------


async def test_wire_what_the_person_picks(hass, ws):
    """An entity, a device, an area, a script with fields and a service: each becomes wired tiles."""  # @req HA-5
    area = ar.async_get(hass).async_create("Hall")
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", "d1")})
    reg = er.async_get(hass)
    for domain, uid, state, attrs in (
        ("sensor", "t", "20", {"unit_of_measurement": "°C"}),
        ("light", "l", "on", {"supported_color_modes": ["brightness"]}),
        ("climate", "c", "off", {"supported_features": 0}),
    ):
        e = reg.async_get_or_create(domain, "test", uid, device_id=device.id, suggested_object_id=f"hall_{uid}")
        reg.async_update_entity(e.entity_id, area_id=area.id)
        hass.states.async_set(e.entity_id, state, attrs)
    hidden = reg.async_get_or_create("switch", "test", "h", device_id=device.id, entity_category=EntityCategory.CONFIG)
    hass.states.async_set(hidden.entity_id, "on")

    one = await ok(ws, type=f"{T}/wire", entity_id="light.kitchen")
    assert [(t["tile"], t["kind"]) for t in one["tiles"]] == [({"entity": "light.kitchen"}, "light")]
    by_device = await ok(ws, type=f"{T}/wire", device_id=device.id)
    assert [t["tile"] for t in by_device["tiles"]] == [
        {"entity": "light.hall_l"},
        {"entity": "climate.hall_c", "tile": "sensor"},  # no setpoint: a climate tile would do nothing
        {"entity": "sensor.hall_t"},
    ]
    by_area = await ok(ws, type=f"{T}/wire", area_id=area.id)
    assert [t["tile"]["entity"] for t in by_area["tiles"]] == ["light.hall_l", "climate.hall_c", "sensor.hall_t"]

    async_mock_service(hass, "script", "nap")
    async_set_service_schema(hass, "script", "nap", {"fields": {"minutes": {"required": True, "default": 5}}})
    reg.async_get_or_create("script", "script", "nap", suggested_object_id="nap")
    hass.states.async_set("script.nap", "off", {"friendly_name": "Nap"})
    nap = (await ok(ws, type=f"{T}/wire", entity_id="script.nap"))["tiles"][0]
    assert nap["tile"] == {"entity": "script.nap", "data": {"minutes": 5}}  # HA-25: its tile runs it by its service

    async_mock_service(hass, "light", "turn_on")
    async_set_service_schema(hass, "light", "turn_on", {"fields": {"adv": {"fields": {"flash": {"required": True}}}}})
    call_ = (await ok(ws, type=f"{T}/wire", service="light.turn_on", entity_id="light.kitchen"))["tiles"][0]
    assert call_["tile"]["tile"] == "button" and call_["unfilled"] == ["flash"]  # a section's fields count

    for bad in (
        {"entity_id": "light.nope"},
        {"area_id": "nowhere"},
        {"service": "light.nope", "entity_id": "light.kitchen"},
    ):
        assert (await call(ws, type=f"{T}/wire", **bad))["error"]["code"] == "not_found"
    two = await call(ws, type=f"{T}/wire", entity_id="light.kitchen", area_id=area.id)
    assert two["error"]["code"] == "invalid_format"


async def test_a_room_screen_wires_each_entity(hass, ws):
    """A room's climate without a setpoint compiles as a sensor, not a setpoint that does nothing."""  # @req HA-5
    area = ar.async_get(hass).async_create("Den")
    reg = er.async_get(hass)
    for domain, uid, attrs in (("climate", "fan", {"supported_features": 0}), ("switch", "s", {})):
        e = reg.async_get_or_create(domain, "test", uid, suggested_object_id=f"den_{uid}")
        reg.async_update_entity(e.entity_id, area_id=area.id)
        hass.states.async_set(e.entity_id, "off", attrs)
    full = expand(hass, {"area": area.id}, None)
    assert full["tiles"] == ["switch.den_s", {"entity": "climate.den_fan", "tile": "sensor"}]


async def test_compile_type_checks_every_binding(hass, ws):
    """A light tile on a switch is a mismatch, a warning with its fix; overridden it is badged; neither stops the
    compile or makes it not ok (HA-13)."""  # @req HA-5
    tiles = [
        {"entity": "switch.fan", "tile": "light"},
        {"entity": "switch.fan", "tile": "light", "override": True},
        {"entity": "sensor.outside"},
    ]
    result = await ok(ws, type=f"{T}/compile", design={"name": "K", "pages": [{"tiles": tiles}]}, board="dlc35010r")
    assert result["ok"] and result["screen"]["document"]
    assert [(r["index"], r["binding"], r["status"]) for r in result["wiring"]] == [
        (0, "on", "mismatch"),
        (1, "on", "override"),
        (2, "value", "ok"),
    ]
    found = [(f["severity"], f["code"], f["index"], f.get("fix")) for f in result["findings"]]
    assert found == [("warning", "binding_mismatch", 0, "toggle"), ("warning", "binding_override", 1, None)]
    await ok(ws, type=f"{T}/create", name="Forced", pages=[{"tiles": tiles}])  # saves as it is


async def test_would_run_names_each_step_with_its_entities(hass):
    from custom_components.lumilang.websocket import would_run

    hass.states.async_set("light.kitchen", "off", {"friendly_name": "Kitchen"})
    steps = [
        {"action": "light.turn_{{ 'on' if value > 0 else 'off' }}", "target": {"entity_id": "light.kitchen"}},
        {"action": "script.blinds", "data": {"entity_id": ["cover.a", "light.kitchen"]}},
        {"action": "notify.notify"},
        {"delay": 1},
    ]
    assert would_run(hass, steps, {"value": 3}) == [
        "light.turn_on · Kitchen",
        "script.blinds · cover.a, Kitchen",
        "notify.notify",
        "delay",
    ]


async def test_the_full_check_reads_current_lumilang(hass, ws, aioclient_mock) -> None:
    """A board's compile still writes `states` for older panels; lumilang-mcp's checker gets `while`, which it reads."""
    from custom_components.lumilang.ai import SETTINGS
    from custom_components.lumilang.const import CONF_LUMILANG_MCP

    url = "http://lumilang-mcp.test/mcp"
    await hass.data[SETTINGS].async_set(**{CONF_LUMILANG_MCP: url})
    reply = {"jsonrpc": "2.0", "id": 1, "result": {"structuredContent": {"ok": True, "diagnostics": []}}}
    aioclient_mock.post(url, text=json.dumps(reply))
    result = await ok(ws, type=f"{T}/compile", design={"pages": PAGES}, board="dlc35010r", verify=True)
    assert result["checked_by"] == "lumilang-mcp"
    sent = json.dumps(aioclient_mock.mock_calls[-1][2]["params"]["arguments"]["document"])
    assert '"states"' not in sent and '"while"' in sent
    hass.states.async_set("sensor.pv_power", "1200", {"unit_of_measurement": "W", "device_class": "power"})
    prefs = type("Manager", (), {"data": {"energy_sources": [{"type": "solar", "stat_rate": "sensor.pv_power"}]}})()
    energy = {"pages": [{"tiles": [{"tile": "energy", "size": "2x2"}]}]}
    with patch("custom_components.lumilang.energy.async_get_manager", return_value=prefs):
        await ok(ws, type=f"{T}/compile", design=energy, board="dlc35010r", verify=True)
    state = aioclient_mock.mock_calls[-1][2]["params"]["arguments"]["state"]
    assert state["t0.hv"] == [0] * 12  # the history a tap fills, as the panel draws it until then
