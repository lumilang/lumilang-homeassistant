"""HA-89: a sensor for what woke a sleeper and a switch per wake source, once its up/power names them."""

from __future__ import annotations

import json

from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.exceptions import HomeAssistantError
import pytest

from .conftest import fire, published

WOKE_BY = "sensor.kitchen_panel_woke_by"
ACT, NEXT = "switch.kitchen_panel_wake_by_act", "switch.kitchen_panel_wake_by_next"
ALLOWED = ["prev", "next", "act"]
POWER = {"v": 1, "mode": "deep", "interval_s": 900, "wake": "key", "wake_src": "act", "wake_allowed": ALLOWED}


async def test_a_panel_without_wake_names_gets_no_entities(hass, panel_entry):
    fire(hass, "up/power", {"v": 1, "mode": "deep", "interval_s": 900, "wake": "key"}, retain=True)
    await hass.async_block_till_done()
    assert hass.states.get(WOKE_BY) is None and hass.states.get(ACT) is None


async def test_the_source_that_woke_it_and_a_switch_per_source(hass, panel_entry):
    fire(hass, "up/power", POWER, retain=True)
    await hass.async_block_till_done()
    assert hass.states.get(WOKE_BY).state == "act"
    assert hass.states.get(ACT).state == STATE_ON and hass.states.get(NEXT).state == STATE_ON


async def test_a_timer_wake_names_the_timer(hass, panel_entry):
    timer = {key: value for key, value in POWER.items() if key != "wake_src"} | {"wake": "timer"}
    fire(hass, "up/power", timer, retain=True)
    await hass.async_block_till_done()
    assert hass.states.get(WOKE_BY).state == "timer"


async def test_switching_one_off_sends_a_stamped_retained_wake_off(hass, panel_entry, mqtt_mock):
    fire(hass, "up/power", POWER, retain=True)
    await hass.async_block_till_done()
    await hass.services.async_call("switch", "turn_off", {"entity_id": NEXT}, blocking=True)
    await hass.services.async_call("switch", "turn_off", {"entity_id": ACT}, blocking=True)
    await hass.services.async_call("switch", "turn_on", {"entity_id": NEXT}, blocking=True)
    sent = published(mqtt_mock, "dn/config/power")
    assert all(retained for _payload, retained in sent)
    first, second, third = (json.loads(payload) for payload, _retained in sent)
    assert first["wake_off"] == ["next"] and second["wake_off"] == ["next", "act"] and third["wake_off"] == ["act"]
    assert first["~o"] == "h" and first["~n"] < second["~n"] < third["~n"]
    assert set(first) - {"~t"} == {"wake_off", "~o", "~n"}  # nothing else of the sleep settings is sent
    assert hass.states.get(ACT).state == STATE_OFF and hass.states.get(NEXT).state == STATE_ON


async def test_a_source_switched_off_keeps_its_switch_when_the_panel_stops_arming_it(hass, panel_entry):
    fire(hass, "up/power", POWER, retain=True)
    await hass.async_block_till_done()
    await hass.services.async_call("switch", "turn_off", {"entity_id": ACT}, blocking=True)
    fire(hass, "up/power", {**POWER, "wake_allowed": ["prev", "next"]})
    await hass.async_block_till_done()
    assert panel_entry.runtime_data.wake_sources == ["prev", "next", "act"]
    assert hass.states.get(ACT).state == STATE_OFF


async def test_a_name_that_is_no_wake_id_is_not_a_switch(hass, panel_entry):
    fire(hass, "up/power", {**POWER, "wake_allowed": ["prev", "Bad Name", 7, "toolongid"]}, retain=True)
    await hass.async_block_till_done()
    assert panel_entry.runtime_data.wake_sources == ["prev"]


async def test_a_switch_whose_send_failed_shows_what_the_panel_gets_later(hass, panel_entry, mqtt_mock):  # @req HA-89
    """The list goes out once the broker is back, so the switch must not go on showing the old state."""
    fire(hass, "up/power", POWER, retain=True)
    await hass.async_block_till_done()
    publish = mqtt_mock.async_publish.side_effect
    mqtt_mock.async_publish.side_effect = HomeAssistantError("no broker")
    with pytest.raises(HomeAssistantError):  # the person is told that it did not go out
        await hass.services.async_call("switch", "turn_off", {"entity_id": NEXT}, blocking=True)
    assert hass.states.get(NEXT).state == STATE_OFF and hass.states.get(ACT).state == STATE_ON
    mqtt_mock.async_publish.side_effect = publish
    mqtt_mock.async_publish.reset_mock()
    fire(hass, "up/status", "online")
    await hass.async_block_till_done()
    sent = [json.loads(payload)["wake_off"] for payload, _retained in published(mqtt_mock, "dn/config/power")]
    assert sent == [["next"]] and hass.states.get(NEXT).state == STATE_OFF
