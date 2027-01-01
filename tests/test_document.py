"""The `flow` layout: a design as one document for every touch screen.  @req HA-311"""

from __future__ import annotations

import copy
from dataclasses import replace
import json
import os
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
import voluptuous as vol
import yaml

from custom_components.lumilang import display as displays, document as documents, library
from custom_components.lumilang.bindings import async_values, parse_bindings
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS, ControlsAsked, PicturesAsked, pages_of
from custom_components.lumilang.lumilang import check_document, emit_verbs, state_keys
from custom_components.lumilang.panel import ACTIONS_SCHEMA
from custom_components.lumilang.spec import SpecError, async_context, compile_spec

from .conftest import fire

CAPS = frozenset({*library.CAPS, "mdi"})
BOARDS = {
    "c3": replace(displays.BOARDS["esp32c3"], caps=CAPS),
    "seven": replace(displays.BOARDS["esp32_8048s070c"], caps=CAPS),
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


async def test_every_screen_gets_the_same_document(hass: HomeAssistant) -> None:
    if out := os.environ.get("FLOW_OUT"):
        await _drawn_from(hass, out)
    screens = await _screens(hass, SPEC)
    first = screens["seven"]
    for name, screen in screens.items():
        assert screen["document"] == first["document"], name
        assert screen["bindings"] == first["bindings"] and screen["actions"] == first["actions"]
        assert screen["pages"] == 2 and screen["local"]  # the panel turns them itself
        assert [[t["index"] for t in page] for page in screen["placed"]] == [[0, 1, 2, 3, 4], [5, 6, 7]]
    for document, screen in ((first["document"], first),):
        check_document(document)
        ACTIONS_SCHEMA(screen["actions"])
        assert not screen["dead"]
        assert not emit_verbs(document) - set(screen["actions"]) - {"page.show", "page.next", "page.prev"}
        unfed = state_keys(document) - set(screen["bindings"]) - set(screen["state"])
        assert all(key.endswith(".busy") for key in unfed)  # never sent for a reading: it has nothing to wait for


@pytest.mark.parametrize(
    ("language", "heating", "off", "outside", "power"),
    [
        ("de", "Heizt · 20,5 °C", "Aus · 19 °C", ("4,2", "°C"), ("1,235", "MW")),
        ("en", "Heating · 20.5 °C", "Off · 19 °C", ("4.2", "°C"), ("1.235", "MW")),
    ],
)
async def test_readings_are_words_and_units_of_the_homes_language(
    hass: HomeAssistant, language: str, heating: str, off: str, outside: tuple[str, str], power: tuple[str, str]
) -> None:
    values = _values(hass, (await _screens(hass, SPEC, language))["seven"])
    assert (values["t3.txt"], values["t7.txt"]) == (heating, off)
    assert [(values[f"{t}.txt"], values[f"{t}.unit"]) for t in ("t1", "t6")] == [outside, power]


async def test_a_light_and_a_heating_are_as_easy_to_hit_as_in_the_grid(hass: HomeAssistant) -> None:
    new = (await _screens(hass, SPEC))["seven"]["document"]["components"]
    grid = (await _screens(hass, {**SPEC, "layout": "grid"}))["seven"]["document"]["components"]
    assert new["dimmer"] == grid["dimmer"] and new["climate"] == grid["climate"]


async def test_the_sheets_of_many_tiles_are_one_layer(hass: HomeAssistant) -> None:
    screen = (await _screens(hass, {"layout": "flow", "tiles": ["climate.living"] * 5}))["tab5"]
    check_document(screen["document"])
    assert screen["pages"] == 1 and len(screen["document"]["layers"]) == 1  # a panel takes four


async def test_a_long_page_goes_on_where_a_panels_grid_ends(hass: HomeAssistant) -> None:
    screen = (await _screens(hass, {"layout": "flow", "tiles": ["sensor.outside"] * 20}))["tab5"]
    assert [len(page) for page in screen["placed"]] == [16, 4]


async def test_a_screen_without_touch_shows_it_as_the_grid(hass: HomeAssistant) -> None:
    await _screens(hass, SPEC)
    ctx, paper = await async_context(hass, SPEC), displays.BOARDS["nm-epd-420"]
    assert (
        compile_spec(SPEC, paper, ctx)["document"] == compile_spec({**SPEC, "layout": "grid"}, paper, ctx)["document"]
    )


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
    del saved["parts"]["t1"]["bindings"]["t1.unit"]  # by hand: what the maker would write again
    moved = await _settled(hass, {**SPEC, "pages": pages}, saved)
    assert [k["id"] for k in documents._grids(moved["document"])[0]["children"]] == ["t4", "t3", "t2", "t1", "t8"]
    assert _nodes(moved)["t1"] == _nodes(saved)["t1"] and "t1.unit" not in moved["parts"]["t1"]["bindings"]
    assert moved["parts"]["t8"]["tile"]["name"] == "Neu"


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
    with pytest.raises(vol.Invalid, match="changed by hand"):
        await documents.async_settled(
            hass, {**SPEC, "pages": [{"tiles": [{"entity": "light.desk", "name": "X"}]}]}, saved
        )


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
        return [{k: v for k, v in p.items() if k not in ("layout", "fill")} for p in pages]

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
        assert store.get(design_id)["spec"] == before["spec"], was["name"]


async def test_a_design_that_cannot_be_converted_stays_and_says_why(hass: HomeAssistant) -> None:
    clash = [{"tile": "lumilang", "node": {"type": "label", "text": "{a}"}, "bindings": {"a": e}} for e in HOME][:2]
    assert await async_setup_component(hass, DOMAIN, {})
    made = await hass.data[DESIGNS].async_create({"name": "K", "spec": {"pages": [{"tiles": [t]} for t in clash]}})
    with pytest.raises(vol.Invalid, match="two drawings"):
        await hass.data[DESIGNS].async_update(made["id"], {"spec": {**made["spec"], "layout": "flow"}})
    assert hass.data[DESIGNS].get(made["id"]) == made


async def test_a_panel_with_old_software_is_not_sent_it_and_says_why(hass: HomeAssistant, panel_entry: Any) -> None:
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"layout": "flow", "tiles": ["light.desk"]})  # never heard: it may be new enough
    fire(hass, "up/health", {"version": "0.2.0", "up_ms": 5000})
    await hass.async_block_till_done()
    with pytest.raises(SpecError, match="software too old for this design"):
        await panel.async_show_spec({"layout": "flow", "tiles": ["light.desk"]})


async def test_a_whole_screen_drawn_by_an_ai_fills_its_page_until_it_gets_a_neighbour(hass: HomeAssistant) -> None:
    drawn = {
        "tile": "lumilang",
        "node": {"type": "col", "height": "fill", "children": [{"type": "label", "text": "A"}]},
    }
    alone = await _settled(hass, {"layout": "flow", "tiles": [drawn]})
    page = documents._grids(alone["document"])[0]
    assert page["type"] == "col" and page["children"][0]["height"] == "fill"
    both = await _settled(hass, {"layout": "flow", "tiles": [drawn, "light.desk"]}, alone)
    page = documents._grids(both["document"])[0]
    assert page["columns"] == 1 and "height" not in page["children"][0]
    assert both["parts"]["t0"] == alone["parts"]["t0"]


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
