"""The energy tile: HA's Energy preferences drawn as power flowing, with nothing to set up."""  # @req HA-45

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from homeassistant.core import ServiceCall, SupportsResponse
import pytest
import voluptuous as vol

from custom_components.lumilang import display as displays, energy
from custom_components.lumilang.bindings import async_values, parse_bindings
from custom_components.lumilang.lumilang import check_document, emit_verbs
from custom_components.lumilang.spec import SPEC_SCHEMA, Context, compile_spec

from .conftest import fire
from .test_waits import _idle, _patches, announce  # noqa: F401  # announce: the fixture

SOLAR = {"type": "solar", "stat_energy_from": "sensor.pv_energy", "stat_rate": "sensor.pv_power"}
GRID = {"type": "grid", "stat_energy_from": "sensor.grid_in", "stat_energy_to": None, "stat_rate": "sensor.grid_power"}
BATTERY = {"type": "battery", "stat_energy_from": "sensor.b_out", "stat_energy_to": "sensor.b_in"}
BATTERY |= {"stat_rate": "sensor.battery_power"}
DEVICES = [
    {"stat_consumption": "sensor.fridge_e", "stat_rate": "sensor.fridge_power", "name": "Fridge"},
    {"stat_consumption": "sensor.hp_e", "stat_rate": "sensor.heat_pump_power"},
    {"stat_consumption": "sensor.tv_e"},  # energy only: no live power, not drawn
]
ALL = {"energy_sources": [SOLAR, GRID, BATTERY], "device_consumption": DEVICES}
BOARD = displays.BOARDS["esp32_8048s070c"]
STATES = {
    "sensor.pv_power": ("2.4", "kW"),
    "sensor.grid_power": ("900", "W"),
    "sensor.battery_power": ("-500", "W"),
    "sensor.fridge_power": ("120", "W"),
    "sensor.heat_pump_power": ("1450", "W"),
}


def _set(hass, **over: tuple[str, str]) -> None:
    for e, (v, unit) in (STATES | {f"sensor.{k}": x for k, x in over.items()}).items():
        hass.states.async_set(e, v, {"unit_of_measurement": unit, "friendly_name": e.split(".")[1].replace("_", " ")})


def _screen(prefs: dict[str, Any] | None, spec: dict[str, Any] | None = None, display=BOARD) -> dict[str, Any]:
    ctx = Context(energy=energy.setup_of(prefs, {"sensor.heat_pump_power": "Heat pump"}))
    return compile_spec(spec or {"tiles": [{"tile": "energy"}]}, display, ctx)


def _nodes(node: Any) -> list[dict[str, Any]]:
    if not isinstance(node, dict):
        return []
    return [node, *(n for kid in node.get("children") or [] for n in _nodes(kid))]


def _ids(screen: dict[str, Any]) -> set[str]:
    return {n["id"] for n in _nodes(screen["document"]["root"]) if "id" in n}


def _values(hass, screen: dict[str, Any]) -> dict[str, Any]:
    return async_values(hass, parse_bindings(hass, screen["bindings"]))


def test_the_tile_reads_each_sources_power_sensor_from_the_energy_preferences():
    legacy = {"type": "grid", "flow_from": [], "flow_to": [], "power": [{"stat_rate": "sensor.meter"}]}
    external = {"type": "solar", "stat_energy_from": "x", "stat_rate": "tibber:power"}
    setup = energy.setup_of(
        {"energy_sources": [SOLAR, legacy, external], "device_consumption": DEVICES}, {"sensor.heat_pump_power": "HP"}
    )
    assert setup.solar == ("sensor.pv_power",) and setup.grid == ("sensor.meter",) and setup.battery == ()
    assert setup.devices == (("sensor.fridge_power", "Fridge"), ("sensor.heat_pump_power", "HP"))
    assert energy.setup_of(None).empty and energy.setup_of({"energy_sources": [], "device_consumption": []}).empty


async def test_every_source_is_a_circle_with_its_power_and_a_flowing_link_to_home(hass):
    _set(hass)
    screen = _screen(ALL)
    check_document(screen["document"])
    ids = _ids(screen)
    assert {f"t0e_{k}" for k in ("solar", "grid", "battery", "home", "d0", "d1")} <= ids
    lines = [n for n in _nodes(screen["document"]["root"]) if n["type"] == "line"]
    assert all(n["motion"]["kind"] == "flow" and "route" in n for n in lines)
    assert len(lines) <= energy.MAX_ROUTES
    assert "tick" not in str(screen["document"])  # the panel moves the dots; HA sends readings only
    got = _values(hass, screen)
    assert (got["t0.solar"], got["t0.grid"], got["t0.battery"], got["t0.home"]) == (
        "2.4 kW",
        "900 W",
        "500 W",
        "2.8 kW",
    )
    assert (got["t0.solar_in"], got["t0.grid_in"], got["t0.grid_out"]) == (2400, 900, 0)
    assert (got["t0.battery_in"], got["t0.battery_out"]) == (0, 500)  # charging: the link runs home to battery


async def test_the_devices_drawing_the_most_come_first_and_rank_again_as_they_change(hass):
    _set(hass)
    screen = _screen(ALL, {"layout": "focus", "tiles": [{"tile": "energy"}]})
    got = _values(hass, screen)
    assert (got["t0.d0_n"], got["t0.d0_w"], got["t0.d1_n"]) == ("Heat pump", 1450, "Fridge")
    _set(hass, fridge_power=("2", "kW"))
    got = _values(hass, screen)
    assert (got["t0.d0_n"], got["t0.d0"], got["t0.d1_n"]) == ("Fridge", "2.0 kW", "Heat pump")
    small = _values(hass, _screen(ALL))  # a circle too small for its reading: it goes by the name
    assert small["t0.d0"] == "2.0 kW · Fridge" and "t0.d0_n" not in small


async def test_a_home_without_a_battery_has_no_battery_circle(hass):
    _set(hass)
    screen = _screen({"energy_sources": [SOLAR, GRID], "device_consumption": []})
    check_document(screen["document"])
    assert "t0e_battery" not in _ids(screen) and not any(k.startswith("t0.battery") for k in screen["bindings"])
    assert _values(hass, screen)["t0.home"] == "3.3 kW"


async def test_a_home_without_solar_has_no_solar_circle(hass):
    _set(hass)
    screen = _screen({"energy_sources": [GRID, BATTERY], "device_consumption": DEVICES})
    check_document(screen["document"])
    assert "t0e_solar" not in _ids(screen) and "t0.solar" not in screen["bindings"]
    assert _values(hass, screen)["t0.home"] == "400 W"


async def test_an_exporting_home_runs_the_grids_dots_out_to_the_grid(hass):
    _set(hass, grid_power=("-1.8", "kW"), battery_power=("0", "W"))
    screen = _screen(ALL)
    got = _values(hass, screen)
    assert (got["t0.grid"], got["t0.grid_in"], got["t0.grid_out"], got["t0.home"]) == ("1.8 kW", 0, 1800, "600 W")
    lines = {n["id"]: n for n in _nodes(screen["document"]["root"]) if n["type"] == "line"}
    out, into = lines["t0e_grid_out"], lines["t0e_grid_in"]
    assert out["route"] == {"from": "t0e_home", "to": "t0e_grid"} and out["hidden"] == "{t0.grid_out < 1}"
    assert into["hidden"] == "{t0.grid_out > 0}"  # one link a screen shows, the way power runs


def test_an_energy_dashboard_without_power_sensors_says_so():
    screen = _screen({"energy_sources": [{"type": "solar", "stat_energy_from": "sensor.pv_energy"}]})
    texts = [n.get("text") for n in _nodes(screen["document"]["root"])]
    assert "No power sensors in Home Assistant's Energy dashboard yet" in texts and not screen["bindings"]


@pytest.mark.parametrize(("size", "rows"), [("2x2", 2), ("3x3", 3)])
def test_it_is_2x2_or_3x3_in_a_grid(size: str, rows: int):
    screen = _screen(ALL, {"tiles": [{"tile": "energy", "size": size}]})
    assert screen["placed"][0][0]["rows"] == rows and screen["placed"][0][0]["span"] == int(size[0])
    with pytest.raises(vol.Invalid):
        SPEC_SCHEMA({"tiles": [{"entity": "light.kitchen", "size": "3x3"}]})
    with pytest.raises(vol.Invalid):
        SPEC_SCHEMA({"tiles": [{"tile": "energy", "size": "1x1"}]})


def test_it_fills_a_focus_page_and_stands_upright_on_portrait_glass():
    page = {"layout": "focus", "tiles": [{"tile": "energy"}]}
    wide = _screen(ALL, page)
    upright = _screen(ALL, page, displays.Display(320, 480, 165, nodes=200))
    for s in (wide, upright):
        check_document(s["document"])
        assert next(n for n in _nodes(s["document"]["root"]) if n.get("id") == "t0")["height"] == "fill"

    def at(screen: dict[str, Any], part: str) -> dict[str, float]:
        return next(n["at"] for n in _nodes(screen["document"]["root"]) if n.get("id") == f"t0e_{part}")

    assert at(wide, "solar")["x"] == at(wide, "battery")["x"] and at(wide, "solar")["y"] < at(wide, "battery")["y"]
    assert at(upright, "grid")["y"] == at(upright, "home")["y"] == at(upright, "battery")["y"]
    assert at(upright, "solar")["y"] < at(upright, "home")["y"]


def _history_service(hass, calls: list[ServiceCall]) -> None:
    async def get_statistics(call: ServiceCall) -> dict[str, Any]:
        calls.append(call)
        hours = [{"start": f"2026-10-05T{h:02d}:00:00+00:00", "mean": m} for h, m in enumerate([0, 400, 2000, 3600])]
        return {"statistics": {"sensor.pv_power": hours}}

    hass.services.async_register("recorder", "get_statistics", get_statistics, supports_response=SupportsResponse.ONLY)


async def test_a_tap_opens_the_sheet_on_the_panel_and_ha_fills_it_with_the_sensors_history(
    hass, mqtt_mock, panel_entry
):
    _set(hass)
    calls: list[ServiceCall] = []
    _history_service(hass, calls)
    manager = type("Manager", (), {"data": ALL})()
    with patch("custom_components.lumilang.energy.async_get_manager", return_value=manager):
        await panel_entry.runtime_data.async_show_spec({"tiles": [{"tile": "energy"}]})
    await _idle(hass)
    screen = panel_entry.runtime_data.screen
    solar = next(n for n in _nodes(screen["document"]["root"]) if n.get("id") == "t0e_solar")
    assert solar["on"]["tap"] == {"set": {"t0.sheet": 1}, "emit": "t0.h1"}  # opened on the panel, no reply awaited
    assert "t0.h1" in emit_verbs(screen["document"]) and screen["state"]["t0.sheet"] == 0
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.h1", "from": "", "value": 1})
    await _idle(hass)
    assert calls[0].data["statistic_ids"] == ["sensor.pv_power"] and calls[0].data["types"] == ["mean"]
    sent = next(p for p in _patches(mqtt_mock) if "t0.hv" in p)
    # Two-hour means 200 and 2800 W, on a 0..2800 scale: bars' tops at 2 + 96 % of their share, zero at 2 %.
    assert (sent["t0.hv"], sent["t0.hz"], sent["t0.hk"]) == ([8.9, 98.0], 2.0, 1)
    assert (sent["t0.hn"], sent["t0.hx"]) == ("Solar · 2.4 kW", "Peak 2.8 kW")


async def test_a_devices_tap_asks_for_the_history_of_the_device_drawing_the_most_now(hass, mqtt_mock, panel_entry):
    _set(hass)
    calls: list[ServiceCall] = []
    _history_service(hass, calls)
    manager = type("Manager", (), {"data": ALL})()
    with patch("custom_components.lumilang.energy.async_get_manager", return_value=manager):
        await panel_entry.runtime_data.async_show_spec({"layout": "focus", "tiles": [{"tile": "energy"}]})
    await _idle(hass)
    _set(hass, fridge_power=("3", "kW"))  # the fridge overtakes the heat pump after the screen was sent
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.h4", "from": "", "value": 1})  # the first device
    await _idle(hass)
    assert calls[0].data["statistic_ids"] == ["sensor.fridge_power"]
    assert next(p for p in _patches(mqtt_mock) if "t0.hn" in p)["t0.hn"] == "Fridge · 3.0 kW"
