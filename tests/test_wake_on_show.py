"""What somebody shows lights a dimmed or dark panel; what Home Assistant does by itself does not. @req HA-283"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from custom_components.lumilang import control, wake

from .conftest import fire, published

HEALTH = {"version": "0.2.0", "up_ms": 5000, "present": "off", "present_s": 60, "timeouts": [60, 180, 0]}
SPEC = {"tiles": ["light.a"]}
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


async def test_a_presence_hold_is_kept_and_an_alerts_left_alone(hass, mqtt_mock, panel):
    panel.presence.someone = True
    _lit(mqtt_mock)
    await panel.async_show_spec(SPEC)
    await hass.async_block_till_done()
    assert _lit(mqtt_mock) == [f"DISPLAY ON {wake.HOLD}"]
    panel.overlay = SimpleNamespace(state={}, glass=lambda doc: doc)
    wake.async_shown(hass, panel)
    await hass.async_block_till_done()
    assert _lit(mqtt_mock) == []
    panel.overlay = None
