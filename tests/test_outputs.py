"""HA-94: a light for the RGB output and a switch per relay, once the panel reports them (display-fleet DEV-42)."""

from __future__ import annotations

import json

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE

from .conftest import fire, published

LED = "light.kitchen_panel_led"
RELAY = "switch.kitchen_panel_relay_1"
REPORT = {
    "v": 1,
    "out": {
        "led": {"k": "rgb", "on": True, "rgb": [255, 0, 10], "br": 128, "boot": "restore", "start": "restored"},
        "relay1": {"k": "relay", "on": False, "boot": "off", "start": "off", "why": "crash"},
    },
}


def _online(hass):
    fire(hass, "up/status", "online", retain=True)


async def test_no_up_out_no_entities(hass, panel_entry):
    _online(hass)
    await hass.async_block_till_done()
    assert hass.states.get(LED) is None and hass.states.get(RELAY) is None


async def test_up_out_adds_a_light_and_a_switch_with_the_policy(hass, panel_entry):
    _online(hass)
    fire(hass, "up/out", REPORT)
    await hass.async_block_till_done()
    led, relay = hass.states.get(LED), hass.states.get(RELAY)
    assert (led.state, led.attributes["rgb_color"], led.attributes["brightness"]) == (STATE_ON, (255, 0, 10), 128)
    assert (led.attributes["boot"], led.attributes["start"]) == ("restore", "restored")
    assert relay.state == STATE_OFF and "why" in relay.attributes and relay.attributes["why"] == "crash"
    assert "why" not in led.attributes


async def test_a_command_is_not_retained_and_the_state_is_the_panels(hass, panel_entry, mqtt_mock):
    _online(hass)
    fire(hass, "up/out", REPORT)
    await hass.async_block_till_done()
    await hass.services.async_call("switch", "turn_on", {"entity_id": RELAY}, blocking=True)
    await hass.services.async_call(
        "light", "turn_on", {"entity_id": LED, "rgb_color": [0, 255, 0], "brightness": 40}, blocking=True
    )
    ((relay, relay_retained),) = published(mqtt_mock, "dn/out/relay1")
    ((led, led_retained),) = published(mqtt_mock, "dn/out/led")
    assert json.loads(relay) == {"on": True} and not relay_retained
    assert json.loads(led) == {"on": True, "rgb": [0, 255, 0], "br": 40} and not led_retained
    assert hass.states.get(RELAY).state == STATE_OFF  # the panel has not said so
    fire(hass, "up/out", {"v": 1, "out": {"relay1": {"k": "relay", "on": True, "boot": "off", "start": "off"}}})
    await hass.async_block_till_done()
    assert hass.states.get(RELAY).state == STATE_ON


async def test_the_entities_follow_the_panel_offline(hass, panel_entry):
    fire(hass, "up/out", REPORT, retain=True)  # a retained state is not now
    await hass.async_block_till_done()
    assert hass.states.get(LED).state == STATE_UNAVAILABLE
    _online(hass)
    fire(hass, "up/health", {"version": "1.2.0", "up_ms": 5, "heap": 1024})
    await hass.async_block_till_done()
    assert hass.states.get(LED).state == STATE_ON
    fire(hass, "up/status", "offline")
    await hass.async_block_till_done()
    assert hass.states.get(RELAY).state == STATE_UNAVAILABLE


async def test_garbage_and_unknown_kinds_add_nothing(hass, panel_entry):
    _online(hass)
    fire(hass, "up/out", "not json")
    fire(hass, "up/out", {"v": 1, "out": {"fan": {"k": "pwm", "on": True}, "relay2": 5}})
    await hass.async_block_till_done()
    assert not hass.states.async_entity_ids("light") and not hass.states.async_entity_ids("switch")
