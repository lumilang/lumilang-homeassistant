"""What somebody shows lights a dimmed or dark panel; what Home Assistant does by itself does not. @req HA-283"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.core import Context
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang import asking, control, identify, wake
from custom_components.lumilang.const import CONF_WAKE_DELAY, CONF_WAKE_SENSORS, DOMAIN
from custom_components.lumilang.designs import DESIGNS

from .conftest import fire, published

HEALTH = {"version": "0.2.0", "up_ms": 5000, "present": "off", "present_s": 60, "timeouts": [60, 180, 0]}
SPEC = {"tiles": ["light.a"]}
SCREEN = "switch.kitchen_panel_screen_on"
PAGES = {"pages": [{"title": "One", "tiles": ["light.a"]}, {"title": "Two", "tiles": ["light.b"]}]}


@pytest.fixture(autouse=True)
def quick_answers(monkeypatch):
    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.01)


@pytest.fixture
async def panel(hass, mqtt_mock, panel_entry):
    fire(hass, "up/health", HEALTH, retain=True)
    await hass.async_block_till_done()
    return panel_entry.runtime_data


def _lit(mqtt_mock) -> list[str]:
    """The DISPLAY lines sent since the last look."""
    lines = [line.split(" ", 1)[1] for line, _r in published(mqtt_mock, "dn/ctrl") if " DISPLAY" in line]
    mqtt_mock.async_publish.reset_mock()
    return lines


async def test_a_screen_somebody_shows_lights_the_panel(hass, mqtt_mock, panel):
    _lit(mqtt_mock)
    await panel.async_show_spec(PAGES)
    await hass.async_block_till_done()
    assert _lit(mqtt_mock) == ["DISPLAY ON 0"]
    await panel.async_show_spec(PAGES)  # sent again: the same document, still asked for
    await hass.async_block_till_done()
    assert _lit(mqtt_mock) == ["DISPLAY ON 0"]
    await panel.async_page("next")
    await hass.async_block_till_done()
    assert _lit(mqtt_mock) == ["DISPLAY ON 0"]


async def test_what_happens_by_itself_stays_dark(hass, mqtt_mock, panel):
    hass.states.async_set("light.a", "off")
    await panel.async_show_spec(SPEC)
    await hass.async_block_till_done()
    _lit(mqtt_mock)
    hass.states.async_set("light.a", "on")  # a bound value
    await hass.async_block_till_done()
    await panel.async_patch({"x": 1})
    await panel.async_try_show_spec(SPEC, 0)  # a recompile
    hass.states.async_set("light.b", "off")
    await panel.async_replace_entity("light.a", "light.b")  # an entity renamed
    await panel.async_restore_glass()
    await hass.async_block_till_done()
    assert _lit(mqtt_mock) == []


async def test_a_presence_hold_and_an_alerts_are_kept(hass, mqtt_mock, panel):
    panel.presence.someone = True
    _lit(mqtt_mock)
    await panel.async_show_spec(SPEC)
    await hass.async_block_till_done()
    assert _lit(mqtt_mock) == [f"DISPLAY ON {wake.HOLD}"]
    panel.overlay = _alert(600)
    wake.async_shown(hass, panel)
    await hass.async_block_till_done()
    assert _lit(mqtt_mock) == ["DISPLAY ON 600"]
    panel.overlay = None


def _alert(left: int) -> SimpleNamespace:
    return SimpleNamespace(state={}, glass=lambda doc: doc, up=True, left=lambda: left, heard=lambda back: None)


async def _switch(hass, mqtt_mock, service: str, context: Context | None = None) -> list[str]:
    """Call the Screen on switch, answering its line as the firmware does: on a busy machine that takes its time."""
    with patch.object(control, "ANSWER_WITHIN", 10):
        call = hass.async_create_task(
            hass.services.async_call("switch", service, {"entity_id": SCREEN}, blocking=True, context=context)
        )
        for _ in range(20):
            await asyncio.sleep(0)
        tags = [line.split(" ", 1)[0] for line, _r in published(mqtt_mock, "dn/ctrl") if " DISPLAY" in line]
        if tags:
            fire(hass, "up/ctrl", f'@@BEGIN {tags[-1][1:]}\n@@DISPLAY {{"result":"ok"}}\n@@DONE {tags[-1][1:]}')
        await call
    return _lit(mqtt_mock)


async def test_an_alert_stays_lit_under_the_switch(hass, mqtt_mock, panel, hass_admin_user):
    await hass.async_block_till_done()
    panel.overlay = _alert(600)
    _lit(mqtt_mock)
    assert await _switch(hass, mqtt_mock, "turn_on") == ["DISPLAY ON 600"]  # the presence blueprint's minute
    assert await _switch(hass, mqtt_mock, "turn_off") == []  # an automation's
    assert panel.overlay.dark_after
    assert await _switch(hass, mqtt_mock, "turn_on") == ["DISPLAY ON 600"] and not panel.overlay.dark_after
    assert await _switch(hass, mqtt_mock, "turn_off", Context(user_id=hass_admin_user.id)) == ["DISPLAY OFF"]
    panel.overlay = None
    assert await _switch(hass, mqtt_mock, "turn_off") == ["DISPLAY OFF"]


async def test_identify_resend_and_a_question_light_the_panel(hass, mqtt_mock, panel):
    await panel.async_show_spec(SPEC)
    await hass.async_block_till_done()
    _lit(mqtt_mock)
    await panel.async_resend()
    await hass.async_block_till_done()
    assert _lit(mqtt_mock) == ["DISPLAY ON 0"]
    await identify.async_identify(hass, panel, "here")
    await hass.async_block_till_done()
    assert _lit(mqtt_mock) == ["DISPLAY ON 0"]
    asked = hass.async_create_task(panel.asks._async_put(asking.Words("h", "q", "yes", "no")))
    for _ in range(20):
        await asyncio.sleep(0)
    assert _lit(mqtt_mock) == [f"DISPLAY ON {int(asking.ASK_FOR)}"]
    panel.asks.end()
    await asked


async def _left_the_room(hass, mqtt_mock, panel_entry) -> None:
    """A presence sensor saw someone and stopped: a 3 minute off delay runs."""
    hass.states.async_set("binary_sensor.hall", "off", {"device_class": "motion"})
    hass.config_entries.async_update_entry(
        panel_entry, options={CONF_WAKE_SENSORS: ["binary_sensor.hall"], CONF_WAKE_DELAY: 3}
    )
    await hass.async_block_till_done()
    for value in ("on", "off"):
        hass.states.async_set("binary_sensor.hall", value, {"device_class": "motion"})
        await hass.async_block_till_done()
    assert _lit(mqtt_mock)[-1] == "DISPLAY ON 180"


def _seconds(lines: list[str]) -> int:
    assert len(lines) == 1 and lines[0].startswith("DISPLAY ON "), lines
    return int(lines[0].rsplit(" ", 1)[1])


async def test_off_then_show_keeps_the_off_delay(hass, mqtt_mock, panel, panel_entry):
    await _left_the_room(hass, mqtt_mock, panel_entry)
    await panel.async_show_spec(SPEC)
    await hass.async_block_till_done()
    assert 170 <= _seconds(_lit(mqtt_mock)) <= 180
    hass.states.async_set("binary_sensor.hall", "on", {"device_class": "motion"})  # someone again: the delay is over
    await hass.async_block_till_done()
    assert panel.presence.off_until is None
    _lit(mqtt_mock)
    panel.presence.async_set_enabled(False)
    wake.async_shown(hass, panel)
    await hass.async_block_till_done()
    assert _lit(mqtt_mock) == ["DISPLAY ON 0"]


async def test_off_then_alert_ok_keeps_the_off_delay(hass, mqtt_mock, panel, panel_entry):
    await _left_the_room(hass, mqtt_mock, panel_entry)
    data = {"device_id": panel.device_id, "title": "Door", "timeout": 20}
    await hass.services.async_call(DOMAIN, "alert", data, blocking=True)
    await hass.async_block_till_done()
    assert 170 <= _seconds(_lit(mqtt_mock)) <= 180  # longer than the alert's 20 s
    await panel.overlay.async_end("ok")
    await hass.async_block_till_done()
    assert 170 <= _seconds(_lit(mqtt_mock)) <= 180


async def test_a_darkened_screen_forgets_the_off_delay(hass, mqtt_mock, panel, panel_entry):
    await _left_the_room(hass, mqtt_mock, panel_entry)
    assert await _switch(hass, mqtt_mock, "turn_off") == ["DISPLAY OFF"]
    assert await _switch(hass, mqtt_mock, "turn_on") == ["DISPLAY ON 0"]


@pytest.mark.parametrize(
    ("between", "dark"), [(None, True), ("turn_on", False), ("presence", False)], ids=["kept", "turned on", "presence"]
)
async def test_an_automations_off_under_an_alert_waits_for_its_end(hass, mqtt_mock, panel, between, dark):
    data = {"device_id": panel.device_id, "title": "Door", "timeout": 20}
    await hass.services.async_call(DOMAIN, "alert", data, blocking=True)
    await hass.async_block_till_done()
    _lit(mqtt_mock)
    assert await _switch(hass, mqtt_mock, "turn_off") == []
    if between == "turn_on":
        await _switch(hass, mqtt_mock, "turn_on")
    if between == "presence":
        panel.presence.someone = True
    await panel.overlay.async_end("timeout")
    await hass.async_block_till_done()
    assert _lit(mqtt_mock) == (["DISPLAY OFF"] if dark else [])


async def test_a_saved_edit_lights_the_panel(hass, mqtt_mock, panel):
    designs = hass.data[DESIGNS]
    made = await designs.async_create({"name": "Kitchen", "spec": SPEC})
    await panel.async_show_design(made["id"])
    await hass.async_block_till_done()
    _lit(mqtt_mock)
    await designs.async_update(made["id"], {"spec": {"tiles": ["light.b"]}})
    await hass.async_block_till_done()
    assert _lit(mqtt_mock) == ["DISPLAY ON 0"]


def _weather(panel) -> set[str]:
    """The weather entities the shown screen is bound to."""
    return {b["entity_id"] for b in panel.screen["bindings"].values() if "weather." in b.get("entity_id", "")}


async def test_a_cycles_turn_and_a_restart_stay_dark(hass, mqtt_mock, panel, panel_entry, freezer):
    for entity_id in ("weather.home", "weather.garden"):
        hass.states.async_set(entity_id, "rainy", {"temperature": 11, "temperature_unit": "°C"})
    freezer.move_to("2026-10-17T12:07:00+00:00")
    steps = [{"type": "weather", "entity_id": e} for e in ("weather.home", "weather.garden")]
    await hass.services.async_call(DOMAIN, "cycle", {"device_id": panel.device_id, "screens": steps}, blocking=True)
    await hass.async_block_till_done()
    _lit(mqtt_mock)
    first = _weather(panel)
    freezer.move_to("2026-10-17T12:15:00+00:00")
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert _weather(panel) != first and _lit(mqtt_mock) == []
    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    fire(hass, "up/health", HEALTH, retain=True)
    await hass.async_block_till_done()
    assert panel_entry.runtime_data.screen and _lit(mqtt_mock) == []
