"""A tile's name is the entity's own where the whole one would be cut, and the device's name stands once as the page's
title (HA-211): the five tiles of one printer no longer all begin with the printer's name and end in an ellipsis."""

from __future__ import annotations

import dataclasses
import math
import re
from typing import Any

from homeassistant.helpers import device_registry as dr, entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import display as displays
from custom_components.lumilang.spec import HEAD_FONTS, ROW_H, TITLE_AIRS, Grid, _line, async_context, compile_spec

PRINTER = "Workshop printer"
OWN = {
    "sensor.nozzle": "Nozzle temperature",
    "sensor.bed": "Bed temperature",
    "sensor.chamber": "Chamber temperature",
    "fan.part": "Part cooling fan",
    "switch.light": "Chamber light",
}
NARROW = displays.BOARDS["dlc35010r"]  # 480x320, two columns
WIDE = displays.BOARDS["esp32_8048s070c"]


def _device(hass, name: str, *entities: tuple[str, str]) -> None:
    """A device and the entities that are its own: HA's friendly name is the device's name, then the entity's."""
    source = MockConfigEntry(domain="demo")
    source.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=source.entry_id, identifiers={("demo", name)}, name=name
    )
    for entity_id, own in entities:
        domain, key = entity_id.split(".")
        er.async_get(hass).async_get_or_create(
            domain,
            "demo",
            f"{name}-{key}",
            config_entry=source,
            device_id=device.id,
            suggested_object_id=key,
            has_entity_name=True,
            original_name=own,
        )
        hass.states.async_set(entity_id, "20", {"friendly_name": f"{name} {own}", "unit_of_measurement": "°C"})


def _names(screen: dict[str, Any]) -> list[str]:
    """The name each tile of the compiled page shows, in the spec's order."""
    found: dict[int, str] = {}

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if re.fullmatch(r"t\d+", str(node.get("id"))) and "name" in node:
                found[int(node["id"][1:])] = node["name"]
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(screen["document"])
    return [found[k] for k in sorted(found)]


async def _compile(hass, pages: list[dict[str, Any]], display=NARROW, page: int = 0, **top: Any) -> dict[str, Any]:
    spec = {"pages": pages, **top}
    ctx = await async_context(hass, spec)
    return compile_spec(spec, display, ctx, None, page)


def _printer(hass) -> None:
    _device(hass, PRINTER, *OWN.items())


async def test_tiles_of_one_device_show_their_own_names_and_the_device_is_the_title(hass) -> None:
    _printer(hass)
    screen = await _compile(hass, [{"tiles": [{"entity": e} for e in OWN]}], header="title")
    assert _names(screen) == list(OWN.values())
    assert screen["titles"] == [PRINTER]


async def test_a_name_the_person_typed_wins_and_so_does_a_title(hass) -> None:
    _printer(hass)
    tiles = [{"entity": "sensor.nozzle", "name": "Hot end"}, {"entity": "sensor.bed"}, {"entity": "fan.part"}]
    screen = await _compile(hass, [{"title": "Corner", "tiles": tiles}], header="title")
    # the printer's name is not on the screen now, so the entities keep the whole name beside the one typed
    assert _names(screen) == ["Hot end", f"{PRINTER} Bed temperature", f"{PRINTER} Part cooling fan"]
    assert screen["titles"] == ["Corner"]
    for typed in (PRINTER, f"{PRINTER}, cellar"):
        title = await _compile(hass, [{"title": typed, "tiles": tiles}], header="title")
        assert _names(title) == ["Hot end", "Bed temperature", "Part cooling fan"], typed
    # a title that says only a part of the device's name does not say the device
    part = await _compile(hass, [{"title": "Printer", "tiles": tiles}], header="title")
    assert _names(part) == _names(screen)


async def test_a_typed_title_no_header_draws_does_not_shorten_a_name(hass) -> None:
    _printer(hass)
    for header in ("status", "none"):
        screen = await _compile(hass, [{"title": PRINTER, "tiles": [{"entity": e} for e in OWN]}], header=header)
        assert _names(screen) == [f"{PRINTER} {own}" for own in OWN.values()], header


async def test_a_page_where_every_name_fits_is_as_it_was(hass) -> None:
    _device(hass, "Hall", ("sensor.nozzle", "Temp"), ("sensor.bed", "Humidity"))
    screen = await _compile(hass, [{"tiles": [{"entity": "sensor.nozzle"}, {"entity": "sensor.bed"}]}], WIDE)
    assert _names(screen) == ["Hall Temp", "Hall Humidity"]
    assert screen["titles"] == [None]


async def test_a_page_of_two_devices_has_no_title_and_so_keeps_the_whole_names(hass) -> None:
    _printer(hass)
    _device(hass, "Oven", ("sensor.oven", "Door"))
    screen = await _compile(hass, [{"tiles": [{"entity": "sensor.nozzle"}, {"entity": "sensor.oven"}]}])
    assert _names(screen) == [f"{PRINTER} Nozzle temperature", "Oven Door"]
    assert screen["titles"] == [None]


async def test_the_short_name_is_used_only_where_the_device_name_stands_on_the_screen(hass) -> None:
    _printer(hass)
    for header in ("status", "none"):
        screen = await _compile(hass, [{"tiles": [{"entity": e} for e in OWN]}], header=header)
        assert _names(screen) == [f"{PRINTER} {own}" for own in OWN.values()], header
        assert screen["titles"] == [None], header
    screen = await _compile(hass, [{"tiles": [{"entity": e} for e in OWN]}], header="title")
    assert _names(screen) == list(OWN.values())


async def test_a_dashboard_card_keeps_the_whole_names(hass) -> None:
    _printer(hass)
    card = dataclasses.replace(NARROW, card="pages")
    screen = await _compile(hass, [{"tiles": [{"entity": e} for e in OWN]}], card, header="title")
    assert _names(screen) == [f"{PRINTER} {own}" for own in OWN.values()]
    assert screen["titles"] == [None]


def _name_lines_in(screen: dict[str, Any]) -> list[int]:
    """The `lines` each tile's component instance was asked for."""
    out: list[int] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if re.fullmatch(r"t\d+", str(node.get("id"))):
                out.append(node.get("lines", 1))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(screen["document"])
    return out


async def test_a_reading_tiles_long_name_gets_a_second_line_before_it_is_cut(hass) -> None:
    _device(hass, "Hall", ("sensor.nozzle", "Chamber temperature"), ("sensor.bed", "Bed"))
    screen = await _compile(
        hass,
        [
            {
                "tiles": [
                    {"entity": "sensor.nozzle", "name": "Chamber temperature"},
                    {"entity": "sensor.bed", "name": "Bed"},
                ]
            }
        ],
    )
    assert _name_lines_in(screen) == [2, 2]  # the component's `lines`: a wrapped label is only as tall as its text


async def test_a_page_tile_names_the_page_as_its_header_does(hass) -> None:
    _printer(hass)
    pages = [{"tiles": [{"tile": "page", "page": 2}]}, {"tiles": [{"entity": e} for e in OWN]}]
    screen = await _compile(hass, pages, header="title")
    assert PRINTER in _names(screen)
    assert screen["titles"][1] == PRINTER


async def test_two_devices_that_would_read_alike_keep_their_full_names(hass) -> None:
    _printer(hass)
    _device(hass, "Cellar workshop oven", ("sensor.oven", "Bed temperature"))
    tiles = [{"entity": "sensor.bed"}, {"entity": "sensor.oven"}, {"entity": "sensor.nozzle"}]
    screen = await _compile(hass, [{"tiles": tiles}])
    full = [f"{PRINTER} Bed temperature", "Cellar workshop oven Bed temperature"]
    assert _names(screen) == [*full, f"{PRINTER} Nozzle temperature"]  # one rule: the printer's tiles all keep theirs
    assert screen["titles"] == [None]


# --- the air around a page title (HA-212) ---------------------------------------------------------------------------

NO_ROOM = {"esp32_8048s070c"}  # 800x480: its six rows leave nothing over, the title stays as it was


def test_a_title_has_air_around_it_where_the_rows_leave_room_and_the_rows_stay() -> None:
    for board, display in displays.BOARDS.items():
        before, after = Grid.for_display(display, "title"), Grid.for_display(display, "title", True)
        assert after.rows == before.rows, board
        assert after.row_mm >= ROW_H, board  # a row is never made lower than a row
        px = dict(HEAD_FONTS)[after.head]
        air = after.top_mm - _line(display.dpi, px)
        assert (air >= min(TITLE_AIRS)) == (board not in NO_ROOM), (board, air)
        if board in NO_ROOM:
            assert after == before


def test_a_screen_without_a_title_or_a_header_of_title_is_as_it_was() -> None:
    for display in displays.BOARDS.values():
        for header in ("status", "none", None):
            assert Grid.for_display(display, header, True) == Grid.for_display(display, header)


async def test_a_page_title_given_by_a_device_gets_its_air_and_an_untitled_design_does_not(hass) -> None:
    _printer(hass)
    hass.states.async_set("sensor.plain", "1", {"friendly_name": "Plain"})
    spec = {"header": "title", "pages": [{"tiles": [{"entity": e} for e in OWN]}]}
    bare_spec = {"header": "title", "pages": [{"tiles": [{"entity": "sensor.plain"}]}]}
    with_title = compile_spec(spec, NARROW, await async_context(hass, spec), None, 0)
    bare = compile_spec(bare_spec, NARROW, await async_context(hass, bare_spec), None, 0)
    assert with_title["titles"] == [PRINTER] and bare["titles"] == [None]

    def band(screen: dict[str, Any]) -> str:
        return next(n["height"] for n in _walk(screen["document"]) if n.get("id") == "head")

    assert band(with_title) != band(bare)
    assert band(bare) == f"{math.floor(Grid.for_display(NARROW, 'title').top_mm * 10) / 10}mm"


def _walk(node: Any):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)
