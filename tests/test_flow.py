"""The `flow` layout: a design as one document for every touch screen.  @req HA-311"""

from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
from typing import Any

from homeassistant.core import HomeAssistant
import pytest

from custom_components.lumilang import display as displays, library
from custom_components.lumilang.bindings import async_values, parse_bindings
from custom_components.lumilang.lumilang import check_document, emit_verbs, state_keys
from custom_components.lumilang.panel import ACTIONS_SCHEMA
from custom_components.lumilang.spec import async_context, compile_spec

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
    small, first = screens.pop("c3"), screens["seven"]
    for name, screen in screens.items():
        assert screen["document"] == first["document"], name
        assert screen["bindings"] == first["bindings"] and screen["actions"] == first["actions"]
        assert screen["pages"] == 2 and screen["local"]  # the panel turns them itself
        assert [[t["index"] for t in page] for page in screen["placed"]] == [[0, 1, 2, 3, 4], [5, 6, 7]]
    # A panel of little memory is sent the same page alone.
    assert small["pages"] == 2 and not small["local"]
    page = next(k for k in first["document"]["root"]["children"] if k["id"] == "grid0")
    alone = next(k for k in small["document"]["root"]["children"] if k["id"] == "grid")
    assert alone["children"] == page["children"]
    for document, screen in ((first["document"], first), (small["document"], small)):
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
