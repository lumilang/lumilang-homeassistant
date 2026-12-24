"""Today's energy (display-fleet HA-73): four kWh texts from the Energy preferences, the binding, the 2x2 tile."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path

from homeassistant.components.energy import data as energy_data
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
import voluptuous as vol

from custom_components.lumilang import display as displays, energy_day
from custom_components.lumilang.bindings import SOURCES, BindingSet, parse_bindings
from custom_components.lumilang.spec import SPEC_SCHEMA, compile_spec
from custom_components.lumilang.tiles import TEXTS

from .test_spec import CTX, _ok

GOLDEN = Path(__file__).parent / "golden" / "energy_today.2x2.json"
NOW = datetime(2026, 10, 9, 12, 20, tzinfo=UTC)
SOLAR = {"type": "solar", "stat_energy_from": "sensor.pv_energy"}
BATTERY = {"type": "battery", "stat_energy_from": "sensor.bat_out", "stat_energy_to": "sensor.bat_in"}
UNIFIED = {"type": "grid", "stat_energy_from": "sensor.grid_in", "stat_energy_to": "sensor.grid_out"}
LEGACY = {
    "type": "grid",
    "flow_from": [{"stat_energy_from": "sensor.grid_in"}],
    "flow_to": [{"stat_energy_to": "sensor.grid_out"}],
}
DAY = {
    "sensor.grid_in": 8.04,
    "sensor.grid_out": 2.5,
    "sensor.pv_energy": 11.26,
    "sensor.bat_out": 1.0,
    "sensor.bat_in": 0.5,
}


def test_both_grid_formats_name_the_same_meters():  # @req HA-73
    for grid in (UNIFIED, LEGACY):
        got = energy_day.meters({"energy_sources": [grid, SOLAR, BATTERY]})
        assert got == {
            "grid": ["sensor.grid_in"],
            "export": ["sensor.grid_out"],
            "solar": ["sensor.pv_energy"],
            "out": ["sensor.bat_out"],
            "in": ["sensor.bat_in"],
        }


def test_several_grids_and_a_meter_named_twice_are_summed_once():  # @req HA-73
    two = {"type": "grid", "stat_energy_from": "sensor.grid_in2", "stat_energy_to": None}
    got = energy_day.meters({"energy_sources": [UNIFIED, two, UNIFIED]})
    assert got["grid"] == ["sensor.grid_in", "sensor.grid_in2"] and got["export"] == ["sensor.grid_out"]


def test_the_parts_are_kwh_texts_and_home_is_what_came_in_less_what_went_out():  # @req HA-73
    ids = energy_day.meters({"energy_sources": [UNIFIED, SOLAR, BATTERY]})
    assert energy_day.parts(DAY, ids, TEXTS) == {
        "grid": "8.0 kWh",
        "solar": "11.3 kWh",
        "home": "17.3 kWh",  # 8.04 + 11.26 + 1.0 - 2.5 - 0.5
        "export": "2.5 kWh",
    }
    assert energy_day.parts(DAY, ids, TEXTS | {"decimal": ","})["grid"] == "8,0 kWh"


def test_a_part_without_meters_is_a_dash_and_a_negative_sum_is_zero():  # @req HA-73
    ids = energy_day.meters({"energy_sources": [SOLAR]})
    p = energy_day.parts(DAY, ids, TEXTS)
    assert p["grid"] == p["export"] == energy_day.DASH and p["solar"] == "11.3 kWh" == p["home"]
    only_out = energy_day.meters({"energy_sources": [UNIFIED]})
    assert energy_day.parts({"sensor.grid_in": 1.0, "sensor.grid_out": 3.0}, only_out, TEXTS)["home"] == "0.0 kWh"


def test_no_preferences_says_not_set_up_once_and_dashes_the_rest():  # @req HA-73
    for prefs in (None, {}, {"energy_sources": []}):
        assert energy_day.parts({}, energy_day.meters(prefs), TEXTS) == {
            "grid": TEXTS["energy_unset"],
            "solar": energy_day.DASH,
            "home": energy_day.DASH,
            "export": energy_day.DASH,
        }


def _prefs(*sources):
    return {"energy_sources": list(sources), "device_consumption": [], "device_consumption_water": []}


def _grid():
    """The grid source in the shape this Home Assistant stores (2026.9 has one source a meter pair)."""
    if energy_data.STORAGE_MINOR_VERSION >= 3:
        return {
            **UNIFIED,
            "stat_cost": None,
            "entity_energy_price": None,
            "number_energy_price": None,
            "stat_compensation": None,
            "entity_energy_price_export": None,
            "number_energy_price_export": None,
            "cost_adjustment_day": 0,
        }
    return {
        "type": "grid",
        "flow_from": [
            {
                "stat_energy_from": "sensor.grid_in",
                "stat_cost": None,
                "entity_energy_price": None,
                "number_energy_price": None,
            }
        ],
        "flow_to": [
            {
                "stat_energy_to": "sensor.grid_out",
                "stat_compensation": None,
                "entity_energy_price": None,
                "number_energy_price": None,
            }
        ],
        "power": [],
        "cost_adjustment_day": 0,
    }


def _bindings(hass, parts=energy_day.PARTS):
    return parse_bindings(hass, {f"e.{p}": {"energy": "zone.home", "part": p} for p in parts})


async def _read(hass, freezer, monkeypatch, day):
    """One read of every part with the recorder's answer `day`, and the meters it was asked for."""
    freezer.move_to(NOW)
    asked = []

    class Recorder:
        async def async_add_executor_job(self, fn, *args):
            asked.append(args[1])
            return day

    monkeypatch.setattr("homeassistant.components.recorder.get_instance", lambda _hass: Recorder())
    return await energy_day.read(hass, "zone.home", _bindings(hass), TEXTS), asked


async def test_a_read_asks_the_recorder_once_for_every_meter_the_preferences_name(
    hass, freezer, monkeypatch
):  # @req HA-73
    await (await energy_data.async_get_manager(hass)).async_update(_prefs(_grid(), SOLAR, BATTERY))
    got, asked = await _read(hass, freezer, monkeypatch, DAY)
    assert asked == [set(DAY)] and got["e.home"] == "17.3 kWh" and got["e.export"] == "2.5 kWh"


async def test_no_preferences_ask_the_recorder_nothing_and_say_so(hass, freezer, monkeypatch):  # @req HA-73
    got, asked = await _read(hass, freezer, monkeypatch, DAY)
    assert asked == [] and got["e.grid"] == TEXTS["energy_unset"] and got["e.solar"] == energy_day.DASH


async def test_no_recorder_reads_dashes_and_never_raises(hass, freezer):  # @req HA-73
    await (await energy_data.async_get_manager(hass)).async_update(_prefs(SOLAR))
    freezer.move_to(NOW)
    got = await energy_day.read(hass, "zone.home", _bindings(hass), TEXTS)
    assert got["e.solar"] == energy_day.DASH and got["e.grid"] == TEXTS["energy_unset"]


async def test_a_failing_recorder_keeps_the_values_as_they_were(hass, freezer, monkeypatch):  # @req HA-73
    await (await energy_data.async_get_manager(hass)).async_update(_prefs(SOLAR))

    class Broken:
        async def async_add_executor_job(self, *_):
            raise OSError("database is locked")

    freezer.move_to(NOW)
    monkeypatch.setattr("homeassistant.components.recorder.get_instance", lambda _hass: Broken())
    assert await energy_day.read(hass, "zone.home", _bindings(hass), TEXTS) is None


def test_an_entitys_statistic_is_read_by_the_5_minute_and_an_external_one_by_the_hour(hass, monkeypatch):  # @req HA-73
    asked = []

    def during(_hass, start, end, ids, period, units, types):
        asked.append((period, sorted(ids), units, types, end))
        return {i: [{"change": 1.5}, {"change": None}, {"change": 0.5}] for i in ids}

    monkeypatch.setattr("homeassistant.components.recorder.statistics.statistics_during_period", during)
    day = energy_day._since_midnight(hass, {"sensor.pv", "tibber:consumption"})
    assert day == {"sensor.pv": 2.0, "tibber:consumption": 2.0}
    assert asked == [
        ("5minute", ["sensor.pv"], {"energy": "kWh"}, {"change"}, None),
        ("hour", ["tibber:consumption"], {"energy": "kWh"}, {"change"}, None),
    ]


def test_the_recorders_statistics_call_takes_the_arguments_this_makes():  # @req HA-73
    """Not run against a live recorder (none here): the arity and the 5 minute period this Home Assistant has."""
    import inspect

    from homeassistant.components.recorder.statistics import statistics_during_period

    sig = inspect.signature(statistics_during_period)
    sig.bind(None, datetime(2026, 10, 9, tzinfo=UTC), None, {"x"}, "5minute", {"energy": "kWh"}, {"change"})
    assert "5minute" in str(sig.parameters["period"].annotation)


async def test_the_binding_reads_when_the_screen_starts_and_every_five_minutes_never_sooner(
    hass, freezer, monkeypatch
):  # @req HA-73
    freezer.move_to(NOW)
    calls = []

    async def read(_hass, eid, bindings, _texts):
        calls.append(eid)
        return {b.key: "1.0 kWh" for b in bindings}

    monkeypatch.setitem(SOURCES, "energy", replace(SOURCES["energy"], read=read))
    hass.states.async_set("zone.home", "0")
    bs = BindingSet(hass, _bindings(hass, ("solar",)), lambda _d: None)
    assert bs.async_start()["e.solar"] == energy_day.DASH
    await hass.async_block_till_done()
    hass.states.async_set("zone.home", "1")  # someone arrives: within the five minutes nothing more is asked
    await hass.async_block_till_done()
    assert len(calls) == 1
    freezer.tick(timedelta(minutes=5))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(calls) == 2 and bs.values["e.solar"] == "1.0 kWh"
    bs.async_stop()


def test_a_binding_says_in_plain_words_what_is_wrong():  # @req HA-73
    def bad(spec):
        with pytest.raises(vol.Invalid) as err:
            parse_bindings(None, {"e.x": {"energy": "zone.home", **spec}})
        return str(err.value)

    assert bad({"count": 3}) == "binding e.x: today's energy takes no options, not count"
    assert "a energy has no part 'first'" in bad({"part": "first"})
    with pytest.raises(vol.Invalid):
        parse_bindings(None, {"e.x": {"energy": "light.kitchen"}})


GLASSES = [
    displays.Display(480, 320, 165, nodes=200),
    displays.Display(800, 480, 133, nodes=200),
    displays.Display(320, 240, 167),
    displays.Display(466, 466, 326, "round", nodes=200),
    displays.Display(400, 300, 119, touch=False, color="bwr"),
]


@pytest.mark.parametrize("glass", GLASSES)
def test_todays_energy_is_a_2x2_tile_of_four_scalar_values_on_every_glass(glass):  # @req HA-73
    screen = compile_spec({"tiles": [{"tile": "energy_today"}]}, glass, CTX)
    _ok(screen)
    assert '"type": "energy_today"' in json.dumps(screen["document"]["root"])
    b = screen["bindings"]
    assert set(b) == {f"t0.{p}" for p in energy_day.PARTS} and not screen["actions"]
    assert all(v["energy"] == "zone.home" and v["default"] == energy_day.DASH for v in b.values())


def test_the_tile_is_named_from_the_language_and_takes_no_other_size():  # @req HA-73
    glass = displays.Display(480, 320, 165, nodes=200)
    assert TEXTS["energy_today"] in json.dumps(
        compile_spec({"tiles": [{"tile": "energy_today"}]}, glass, CTX)["document"]
    )
    for size in ("1x1", "2x1", "3x3"):
        with pytest.raises(vol.Invalid):
            SPEC_SCHEMA({"tiles": [{"tile": "energy_today", "size": size}]})
    SPEC_SCHEMA({"tiles": [{"tile": "energy_today", "size": "2x2"}]})


def test_energy_today_golden():
    """The 3.5" tile; UPDATE_GOLDEN=1 rewrites it after a deliberate change."""
    screen = compile_spec({"tiles": [{"tile": "energy_today"}]}, displays.Display(480, 320, 165, nodes=200), CTX)
    got = {k: screen[k] for k in ("document", "bindings", "actions", "state")}
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    assert got == json.loads(GOLDEN.read_text())
