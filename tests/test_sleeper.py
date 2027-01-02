"""A sleeping panel reads the broker's copy when it wakes: rev, one newest state."""  # @req HA-88

from __future__ import annotations

from datetime import timedelta
import json

from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang.const import SLEEPER_QUIET
from custom_components.lumilang.panel import digest

from .conftest import fire, published
from .value_text import said

SPEC = {"tiles": ["sensor.outside"]}


def _read(panel_entry, states) -> str:
    return said(panel_entry.runtime_data.screen["document"], json.loads(states[-1][0]))


async def _after(hass, seconds: float) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def _quiet(hass) -> None:
    await _after(hass, SLEEPER_QUIET + 1)


def _topics(mqtt_mock) -> list[str]:
    return [c.args[0].removeprefix("disp/disp-b2/") for c in mqtt_mock.async_publish.call_args_list]


async def _show(hass, panel_entry, value: str) -> None:
    hass.states.async_set("sensor.outside", value, {"unit_of_measurement": "°C"})
    await panel_entry.runtime_data.async_show_spec(SPEC)
    await hass.async_block_till_done()


async def test_a_panel_that_never_sleeps_gets_no_rev(hass, mqtt_mock, panel_entry):
    await _show(hass, panel_entry, "5")
    assert not published(mqtt_mock, "dn/lumilang/rev")


async def test_rev_follows_the_doc_and_state_it_names(hass, mqtt_mock, panel_entry):
    fire(hass, "up/power", {"v": 1, "mode": "deep", "interval_s": 900}, retain=True)
    await _show(hass, panel_entry, "5")
    rev, retained = published(mqtt_mock, "dn/lumilang/rev")[-1]
    doc, state = published(mqtt_mock, "dn/lumilang/doc")[-1][0], published(mqtt_mock, "dn/lumilang/state")[-1][0]
    assert retained
    assert json.loads(rev) == {"r": 2, "doc": digest(doc), "state": digest(state)}
    topics = _topics(mqtt_mock)
    assert topics.index("dn/lumilang/rev", topics.index("dn/lumilang/doc")) > max(
        topics.index("dn/lumilang/doc"), topics.index("dn/lumilang/state")
    )


async def test_a_sleeper_gets_one_newest_state_and_no_patch(hass, mqtt_mock, panel_entry):
    await _show(hass, panel_entry, "5")
    fire(hass, "up/status", "sleeping", retain=True)
    mqtt_mock.async_publish.reset_mock()
    for value in ("6", "7", "8"):
        hass.states.async_set("sensor.outside", value, {"unit_of_measurement": "°C"})
        await hass.async_block_till_done()  # the binding has queued its patch
        await _after(hass, 1)  # past the patch debounce, short of the quiet period
    assert not mqtt_mock.async_publish.called  # nothing is sent while the panel sleeps
    await _quiet(hass)
    assert not published(mqtt_mock, "dn/lumilang/patch")
    states = published(mqtt_mock, "dn/lumilang/state")
    assert len(states) == 1 and _read(panel_entry, states) == "8 °C" and states[0][1] is True
    assert len(published(mqtt_mock, "dn/lumilang/rev")) == 1


async def test_the_wake_publishes_what_was_held_at_once(hass, mqtt_mock, panel_entry):
    await _show(hass, panel_entry, "5")
    fire(hass, "up/status", "sleeping", retain=True)
    await _show(hass, panel_entry, "9")
    mqtt_mock.async_publish.reset_mock()
    assert not published(mqtt_mock, "dn/lumilang/state")
    fire(hass, "up/status", "online")
    await hass.async_block_till_done()
    assert _read(panel_entry, published(mqtt_mock, "dn/lumilang/state")) == "9 °C"
    assert len(published(mqtt_mock, "dn/lumilang/rev")) == 1


async def test_only_a_live_up_power_is_a_wake(hass, mqtt_mock, panel_entry):
    await _show(hass, panel_entry, "5")
    fire(hass, "up/status", "sleeping", retain=True)
    await _show(hass, panel_entry, "9")
    fire(hass, "up/power", {"v": 1}, retain=True)
    await hass.async_block_till_done()
    assert not published(mqtt_mock, "dn/lumilang/rev")[1:]  # still held
    fire(hass, "up/power", {"v": 1})
    await hass.async_block_till_done()
    assert _read(panel_entry, published(mqtt_mock, "dn/lumilang/state")) == "9 °C"
    assert json.loads(published(mqtt_mock, "dn/lumilang/rev")[-1][0])["state"] == digest(
        published(mqtt_mock, "dn/lumilang/state")[-1][0]
    )


async def test_a_weather_refresh_lands_before_the_next_wake(hass, mqtt_mock, panel_entry):
    hass.states.async_set("weather.home", "sunny", {"temperature": 11, "temperature_unit": "°C"})
    panel = panel_entry.runtime_data
    fire(hass, "up/status", "sleeping", retain=True)
    await panel.async_show_weather("weather.home")
    hass.states.async_set("weather.home", "rainy", {"temperature": 7, "temperature_unit": "°C"})
    await panel.async_show_weather("weather.home")
    await hass.async_block_till_done()
    await _after(hass, 1)  # the bindings' patches go out past their debounce
    assert not published(mqtt_mock, "dn/lumilang/state")
    await _quiet(hass)
    assert json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0]) == panel._state
    assert len(published(mqtt_mock, "dn/lumilang/doc")) == 1 and len(published(mqtt_mock, "dn/lumilang/rev")) == 1
