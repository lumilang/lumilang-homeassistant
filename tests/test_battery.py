"""A panel's battery from up/power as one set of entities (readings.py). @req HA-97

The payloads are the ones the firmware writes (lumilang-firmware panel/main/power_report.c), one per kind of board.
"""

from __future__ import annotations

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.helpers import entity_registry as er
import pytest

from custom_components.lumilang.const import DOMAIN

from .conftest import fire

SLEEPER = {"v": 1, "mode": "deep", "interval_s": 900, "seq": 4, "wake": "timer"}
AWAKE = {"v": 1, "mode": "off", "interval_s": 0, "seq": 1, "wake": "first"}
KEYS = ("battery", "charging", "usb_power", "charger_fault")


def _shown(hass) -> dict[str, str]:
    """The set's entities a person sees without enabling any, by key."""
    found = {}
    for entity in er.async_get(hass).entities.values():
        key = entity.unique_id.removeprefix("disp-b2_")
        if key in (*KEYS, "battery_voltage", "battery_current") and (state := hass.states.get(entity.entity_id)):
            found[key] = state.state
    return found


async def _send(hass, power: dict, retain: bool = False) -> None:
    fire(hass, "up/power", power, retain=retain)
    await hass.async_block_till_done()


@pytest.fixture
async def online(hass, panel_entry):
    fire(hass, "up/status", "online", retain=True)
    await hass.async_block_till_done()
    return panel_entry


@pytest.mark.parametrize(
    ("sent", "shown"),
    [
        pytest.param({}, {}, id="mains"),
        pytest.param({"batt": {"mv": 3912, "pct": 71}}, {"battery": "71"}, id="divider or gauge"),
        pytest.param({"batt": {"mv": 7810, "pct": 64, "ma": 412}}, {"battery": "64"}, id="power monitor"),
        pytest.param({"batt": {"ext": True}}, {"usb_power": "on"}, id="power chip without a cell"),
        pytest.param({"batt": {"chg": True}}, {"charging": "on"}, id="status pin that never blinked"),
        pytest.param(
            {"batt": {"mv": 3850, "pct": 45, "ma": 300, "chg": True, "ext": True}},
            {"battery": "45", "charging": "on", "usb_power": "on"},
            id="power chip that reads no fault",
        ),
        pytest.param(
            {"batt": {"mv": 3904, "pct": 56, "ma": 500, "chg": True, "ext": True, "fault": False}},
            {"battery": "56", "charging": "on", "usb_power": "on", "charger_fault": "off"},
            id="charger chip",
        ),
        pytest.param(
            {"batt": {"mv": "low", "pct": True, "ma": "1", "chg": "yes", "ext": 1, "fault": "no"}}, {}, id="malformed"
        ),
    ],
)
async def test_each_board_shows_what_it_measures(hass, online, sent, shown):
    await _send(hass, AWAKE | sent)
    assert _shown(hass) == shown


@pytest.mark.parametrize(("key", "entity"), [("chg", "charging"), ("ext", "usb_power"), ("fault", "charger_fault")])
async def test_what_a_charger_cannot_tell_has_no_entity_until_its_key_arrives(hass, online, key, entity):
    """A panel that cannot see a fault must not say there is none; the same for charging and USB power."""
    others = {"mv": 3904, "pct": 56, "ma": 500, "chg": False, "ext": True, "fault": False}
    del others[key]
    for level in (56, 55, 54):
        await _send(hass, AWAKE | {"batt": others | {"pct": level}})
    assert _shown(hass).keys() == {"battery", "charging", "usb_power", "charger_fault"} - {entity}
    assert er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, f"disp-b2_{entity}") is None

    for value, state in ((True, "on"), (False, "off")):  # a status pin proves it signals faults with its first blink
        await _send(hass, AWAKE | {"batt": others | {key: value}})
        assert _shown(hass)[entity] == state
    await _send(hass, AWAKE | {"batt": others})  # the panel restarted and cannot tell yet
    assert _shown(hass)[entity] == STATE_UNAVAILABLE


async def test_kinds_and_what_is_off_until_enabled(hass, online):
    await _send(hass, AWAKE | {"batt": {"mv": 3710, "pct": 17, "ma": 300, "chg": True, "ext": True, "fault": False}})
    registry = er.async_get(hass)
    rows = {entity.unique_id.removeprefix("disp-b2_"): entity for entity in registry.entities.values()}
    disabled = {key for key, entity in rows.items() if entity.disabled_by is er.RegistryEntryDisabler.INTEGRATION}
    assert disabled == {"battery_voltage", "battery_current"}
    kinds = {key: rows[key].original_device_class for key in (*KEYS, *disabled)}
    assert kinds == {
        "battery": "battery",
        "charging": "battery_charging",
        "usb_power": "plug",
        "charger_fault": "problem",
        "battery_voltage": "voltage",
        "battery_current": "current",
    }
    for key in disabled:
        registry.async_update_entity(rows[key].entity_id, disabled_by=None)
    assert await hass.config_entries.async_reload(online.entry_id)
    fire(hass, "up/status", "online", retain=True)
    await _send(hass, AWAKE | {"batt": {"mv": 3710, "pct": 17, "ma": -120}})
    voltage, current = hass.states.get("sensor.kitchen_panel_battery_voltage"), _shown(hass)["battery_current"]
    assert (float(voltage.state), voltage.attributes["unit_of_measurement"], current) == (3.71, "V", "-120")


async def test_a_sleeper_keeps_its_battery_between_reports_and_over_a_restart(hass, panel_entry):
    fire(hass, "up/status", "sleeping", retain=True)
    await _send(hass, SLEEPER | {"batt": {"mv": 3912, "pct": 71, "ext": False}})
    await _send(hass, SLEEPER | {"seq": 5}, retain=True)  # three wakes of four say nothing of the battery
    assert _shown(hass) == {"battery": "71", "usb_power": "off"}

    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    fire(hass, "up/status", "sleeping", retain=True)
    await _send(hass, SLEEPER | {"seq": 5}, retain=True)
    assert _shown(hass) == {"battery": "71", "usb_power": "off"}

    fire(hass, "up/status", "offline")
    await hass.async_block_till_done()
    assert set(_shown(hass).values()) == {STATE_UNAVAILABLE}


async def test_an_awake_panel_that_lost_its_battery_reading_does_not_show_the_old_one(hass, online):
    await _send(hass, AWAKE | {"batt": {"mv": 7810, "pct": 64, "chg": True}})
    await _send(hass, AWAKE)
    assert _shown(hass) == {"battery": STATE_UNAVAILABLE, "charging": STATE_UNAVAILABLE}
