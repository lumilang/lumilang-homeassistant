"""What somebody shows lights a dimmed or dark panel; what Home Assistant does by itself does not. @req HA-283"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from homeassistant.core import Context
import pytest

from custom_components.lumilang import asking, control, identify, wake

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
    return SimpleNamespace(state={}, glass=lambda doc: doc, up=True, left=lambda: left)


async def _switch(hass, mqtt_mock, service: str, context: Context | None = None) -> list[str]:
    """Call the Screen on switch, answering its line as the firmware does."""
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
