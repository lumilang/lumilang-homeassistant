"""Every device kind a tile shows: what it says, what its control calls, that it follows HA, and HA's words for
unavailable and unknown. One row per kind, as the matrix driven on a panel against HA's demo devices."""

from __future__ import annotations

from datetime import timedelta
import json

from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.lumilang import icons
from custom_components.lumilang.const import DN_DOC

from .conftest import fire
from .value_text import said

pytestmark = pytest.mark.usefixtures("confirmed", "instant_setpoints")  # what asks first is test_asking.py's

# entity, state, attributes, what the tile says (a number text arrives as the number), the control (its verb, value,
# service, data) or None, a later state
ROWS = [
    (
        "light.dim",
        "on",
        {"brightness": 128, "supported_color_modes": ["brightness"]},
        "50%",
        ("t0.lvl", 204, "light.turn_on", {"brightness": 204}),
        "off",
    ),
    (
        "light.white",
        "on",
        {"brightness": 255, "supported_color_modes": ["color_temp"]},
        "100%",
        ("t0.c0", 0, "light.turn_on", {"color_temp_kelvin": 2700}),
        "off",
    ),
    ("light.colour", "off", {"supported_color_modes": ["hs"]}, "Off", ("t0.tap", 1, "light.turn_on", {}), "on"),
    ("switch.kettle", "off", {}, "Off", ("t0.tap", 1, "switch.turn_on", {}), "on"),
    ("input_boolean.guest", "on", {}, "On", ("t0.tap", 0, "input_boolean.turn_off", {}), "off"),
    (
        "cover.shade",
        "open",
        {"current_position": 40, "current_tilt_position": 50, "supported_features": 255},
        "Open · 40%",
        ("t0.lvl", 70, "cover.set_cover_position", {"position": 70}),
        "closed",
    ),
    (
        "cover.moving",
        "closing",
        {"current_position": 40, "supported_features": 15},
        "Closing · 40%",
        ("t0.tap", 1, "cover.stop_cover", {}),
        "open",
    ),
    (
        "climate.living",
        "heat",
        {"temperature": 21, "current_temperature": 20.5, "hvac_modes": ["off", "heat"]},
        "Heat · 20.5 °C",
        ("t0.sp", 22, "climate.set_temperature", {"temperature": 22}),
        "off",
    ),
    (
        "fan.ceiling",
        "on",
        {"percentage": 33, "percentage_step": 33.333},
        "On · 33%",
        ("t0.lvl", 1, "fan.set_percentage", {"percentage": 0}),
        "off",
    ),
    (
        "media_player.speaker",
        "paused",
        {"media_title": "Song"},
        "Paused",
        ("t0.pp", 1, "media_player.media_play_pause", {}),
        "playing",
    ),
    ("lock.door", "locked", {"supported_features": 1}, "Locked", ("t0.unlock", 0, "lock.unlock", {}), "unlocked"),
    ("scene.evening", "2026-12-01T18:00:00+00:00", {}, None, ("t0.tap", 1, "scene.turn_on", {}), None),
    ("script.bedtime", "off", {}, None, ("t0.tap", 1, "script.turn_on", {}), None),
    ("button.doorbell", "unknown", {}, None, ("t0.tap", 1, "button.press", {}), None),
    ("sensor.outside", "12.34", {"unit_of_measurement": "°C", "device_class": "temperature"}, "12.34 °C", None, "13"),
    ("binary_sensor.window", "on", {"device_class": "window"}, "Open", None, "off"),
    ("vacuum.robot", "docked", {}, "Docked", ("t0.go", 0, "vacuum.start", {}), "cleaning"),
    (
        "alarm_control_panel.house",
        "disarmed",
        {"supported_features": 3},
        "Disarmed",
        ("t0.arm_away", 0, "alarm_control_panel.alarm_arm_away", {}),
        "armed_away",
    ),
    (
        "select.mode",
        "eco",
        {"options": ["eco", "boost"]},
        "eco",
        ("t0.o1", 0, "select.select_option", {"option": "boost"}),
        "boost",
    ),
    (
        "input_select.scene",
        "a",
        {"options": ["a", "b"]},
        "a",
        ("t0.o1", 0, "input_select.select_option", {"option": "b"}),
        "b",
    ),
    (
        "number.volume",
        "30",
        {"min": 0, "max": 100, "step": 1},
        "30",
        ("t0.lvl", 40, "number.set_value", {"value": 40.0}),
        "35",
    ),
    (
        "input_number.target",
        "30.0",
        {"min": 0, "max": 100, "step": 1, "unit_of_measurement": "%"},
        "30%",
        ("t0.lvl", 45, "input_number.set_value", {"value": 45.0}),
        "35.0",
    ),
    ("siren.alarm", "off", {}, "Off", ("t0.tap", 1, "siren.turn_on", {}), "on"),
    (
        "valve.garden",
        "open",
        {"current_position": 40, "supported_features": 15},
        "Open · 40%",
        ("t0.lvl", 70, "valve.set_valve_position", {"position": 70}),
        "closed",
    ),
    (
        "humidifier.bedroom",
        "on",
        {"humidity": 45, "min_humidity": 30, "max_humidity": 80},
        "On · 45%",
        ("t0.lvl", 10, "humidifier.set_humidity", {"humidity": 30}),
        "off",
    ),
    (
        "water_heater.tank",
        "eco",
        {"temperature": 50, "current_temperature": 48.5, "operation_list": ["eco", "performance"]},
        "Eco · 48.5 °C",
        ("t0.sp", 55, "water_heater.set_temperature", {"temperature": 55}),
        "performance",
    ),
    ("timer.laundry", "idle", {}, "Idle", ("t0.pp", 1, "timer.start", {}), "active"),
]
IDS = [row[0] for row in ROWS]


async def _show(hass, panel_entry, entity_id, state, attrs):
    hass.states.async_set(entity_id, state, attrs)
    size = "2x2" if entity_id == "cover.shade" else "2x1"
    await panel_entry.runtime_data.async_show_spec({"tiles": [{"entity": entity_id, "size": size}]})
    return panel_entry.runtime_data


async def _change(hass, entity_id, state, attrs):
    """A change in HA, and the fold that sends it (patches within 100 ms go as one)."""
    hass.states.async_set(entity_id, state, attrs)
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()


@pytest.mark.parametrize(("entity_id", "state", "attrs", "says", "control", "later"), ROWS, ids=IDS)
async def test_the_tile_says_what_ha_has(hass, mqtt_mock, panel_entry, entity_id, state, attrs, says, control, later):
    panel = await _show(hass, panel_entry, entity_id, state, attrs)
    assert said(panel.screen["document"], panel._state) == (says or "")


@pytest.mark.parametrize(
    ("entity_id", "state", "attrs", "says", "control", "later"),
    [row for row in ROWS if row[4]],
    ids=[row[0] for row in ROWS if row[4]],
)
async def test_each_control_does_what_it_says(
    hass, mqtt_mock, panel_entry, entity_id, state, attrs, says, control, later
):
    verb, value, service, data = control
    calls = async_mock_service(hass, *service.split("."))
    await _show(hass, panel_entry, entity_id, state, attrs)
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": verb, "from": "", "value": value})
    await hass.async_block_till_done()
    assert [call.data for call in calls] == [{"entity_id": [entity_id], **data}]


@pytest.mark.parametrize(
    ("entity_id", "state", "attrs", "says", "control", "later"),
    [row for row in ROWS if row[3] and row[5]],
    ids=[row[0] for row in ROWS if row[3] and row[5]],
)
async def test_the_tile_follows_a_change_in_ha(
    hass, mqtt_mock, panel_entry, entity_id, state, attrs, says, control, later
):
    panel = await _show(hass, panel_entry, entity_id, state, attrs)
    await _change(hass, entity_id, later, attrs)
    assert said(panel.screen["document"], panel._state) not in ("", says)


@pytest.mark.parametrize(
    ("entity_id", "state", "attrs", "says", "control", "later"),
    [row for row in ROWS if row[3]],
    ids=[row[0] for row in ROWS if row[3]],
)
@pytest.mark.parametrize(("gone", "word"), [("unavailable", "Unavailable"), ("unknown", "Unknown")])
async def test_unavailable_and_unknown_read_as_ha_says_them(
    hass, mqtt_mock, panel_entry, entity_id, state, attrs, says, control, later, gone, word
):
    panel = await _show(hass, panel_entry, entity_id, state, attrs)
    await _change(hass, entity_id, gone, attrs)
    assert word in said(panel.screen["document"], panel._state)


def _nodes(node):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _nodes(value)
    elif isinstance(node, list):
        for item in node:
            yield from _nodes(item)


def _keys_drawn(panel) -> dict[str, str]:
    """Each tile key's text as the glass draws it: a bound text `{x}` reads the tile's `t0.x`."""
    document = json.loads(panel.sent[DN_DOC])
    keys = [n for n in _nodes(document) if n.get("type") == "button" and "id" in n and isinstance(n.get("text"), str)]
    return {
        n["id"]: panel._state.get(f"t0.{n['text'][1:-1]}") if n["text"].startswith("{") else n["text"] for n in keys
    }


@pytest.mark.parametrize(
    ("entity_id", "state", "glyph"),
    [
        ("media_player.den", "playing", "pause"),
        ("media_player.den", "paused", "play"),
        ("timer.laundry", "active", "pause"),
        ("timer.laundry", "paused", "play"),
    ],
)
async def test_the_play_key_draws_pause_while_it_runs_and_play_else(
    hass, mqtt_mock, panel_entry, entity_id, state, glyph
):
    panel = await _show(hass, panel_entry, entity_id, state, {"media_title": "A"} if "media" in entity_id else {})
    assert _keys_drawn(panel)["pp"] == icons.glyph(glyph)


@pytest.mark.parametrize(("entity_id", "state", "attrs", "says", "control", "later"), ROWS, ids=IDS)
async def test_no_key_draws_the_unknown_icon_sign(
    hass, mqtt_mock, panel_entry, entity_id, state, attrs, says, control, later
):
    panel = await _show(hass, panel_entry, entity_id, state, attrs)
    drawn = _keys_drawn(panel)
    assert icons.glyph("info") not in drawn.values(), drawn
