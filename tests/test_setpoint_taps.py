"""@req HA-201: quick taps on + and - make two calls at most and end on the last value."""

from __future__ import annotations

import asyncio
from datetime import timedelta

from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.lumilang.const import SETPOINT_QUIET

from .conftest import fire


async def _settle(hass) -> None:
    for _ in range(3):
        await hass.async_block_till_done()
        await asyncio.sleep(0)


async def _after(hass, seconds: float) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await _settle(hass)


def _tap(hass, verb: str, value: float) -> None:
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": verb, "from": "", "value": value})


async def _thermostat(hass, panel_entry):
    hass.states.async_set("climate.living", "heat", {"temperature": 20, "min_temp": 7, "max_temp": 35})
    await panel_entry.runtime_data.async_show_spec({"tiles": ["climate.living"]})
    await _settle(hass)


async def test_a_single_tap_reaches_the_service_at_once(hass, mqtt_mock, panel_entry):
    calls = async_mock_service(hass, "climate", "set_temperature")
    await _thermostat(hass, panel_entry)
    _tap(hass, "t0.sp", 20.5)
    await _settle(hass)
    assert [c.data["temperature"] for c in calls] == [20.5]  # no wait
    await _after(hass, SETPOINT_QUIET + 0.1)
    assert [c.data["temperature"] for c in calls] == [20.5]


async def test_five_fast_taps_make_two_calls_and_end_on_the_last(hass, mqtt_mock, panel_entry):
    calls = async_mock_service(hass, "climate", "set_temperature")
    await _thermostat(hass, panel_entry)
    for value in (20.5, 21, 21.5, 22, 22.5):
        _tap(hass, "t0.sp", value)
        await _settle(hass)
    assert [c.data["temperature"] for c in calls] == [20.5]  # the first at once, the rest held
    await _after(hass, SETPOINT_QUIET + 0.1)
    assert [c.data["temperature"] for c in calls] == [20.5, 22.5]


async def test_taps_while_the_device_still_answers_follow_it_one_at_a_time(hass, mqtt_mock, panel_entry):
    running, release, seen = 0, asyncio.Event(), []

    async def slow(call) -> None:
        nonlocal running
        running += 1
        assert running == 1  # never two calls on their way to the device
        seen.append(call.data["temperature"])
        await release.wait()
        running -= 1

    async def _spin() -> None:  # block_till_done would wait for the call that is meant to stay open
        for _ in range(10):
            await asyncio.sleep(0)

    async def _fire(seconds: float) -> None:
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
        await _spin()

    hass.services.async_register("climate", "set_temperature", slow)
    await _thermostat(hass, panel_entry)
    _tap(hass, "t0.sp", 20.5)
    await _spin()
    assert seen == [20.5]  # at once, and on its way, not answered
    for value in (21, 21.5):
        _tap(hass, "t0.sp", value)
        await _spin()
    await _fire(SETPOINT_QUIET + 0.1)
    assert seen == [20.5]  # the next waits for the first, though its quiet has passed
    release.set()
    await _spin()
    await _fire(0.1)
    assert seen == [20.5, 21.5]  # the last tap is the one that arrives
    await hass.async_block_till_done()


async def test_a_held_tap_is_not_lost_when_the_panel_is_unloaded(hass, mqtt_mock, panel_entry):
    calls = async_mock_service(hass, "climate", "set_temperature")
    await _thermostat(hass, panel_entry)
    for value in (20.5, 21, 21.5):
        _tap(hass, "t0.sp", value)
        await _settle(hass)
    assert [c.data["temperature"] for c in calls] == [20.5]  # 21 and 21.5 held
    assert await hass.config_entries.async_unload(panel_entry.entry_id)
    await _settle(hass)
    assert [c.data["temperature"] for c in calls] == [20.5, 21.5]
