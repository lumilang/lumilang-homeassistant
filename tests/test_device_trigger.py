"""Device triggers: a tile used, a verb sent or an alert ended on a panel starts an automation."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.components import automation
from homeassistant.components.device_automation import DeviceAutomationType
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    async_get_device_automations,
    async_mock_service,
)

from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.device_trigger import REASONS

from .conftest import fire

SPEC = {
    "tiles": [
        "light.kitchen",
        {
            "tile": "lumilang",
            "node": {"type": "button", "id": "evening", "text": "Evening", "on": {"tap": "scene_evening"}},
            "actions": {"scene_evening": [{"action": "scene.turn_on", "target": {"entity_id": "scene.evening"}}]},
        },
    ],
}


def _trigger(device_id: str, type_: str, subtype: str) -> dict:
    return {"trigger": "device", "domain": DOMAIN, "device_id": device_id, "type": type_, "subtype": subtype}


async def _ours(hass, device_id: str) -> set[tuple[str, str]]:
    found = await async_get_device_automations(hass, DeviceAutomationType.TRIGGER, device_id)
    return {(t["type"], t["subtype"]) for t in found if t["domain"] == DOMAIN}


async def test_triggers_follow_the_screen(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    ended = {("alert_ended", r) for r in REASONS}
    assert await _ours(hass, panel.device_id) == ended
    hass.states.async_set("light.kitchen", "on")
    await panel.async_show_spec({"pages": [SPEC, {"tiles": ["light.pantry"]}]})
    # Every page's tiles: an automation can name a tile on a page not shown now.
    assert await _ours(hass, panel.device_id) == {
        ("tile_used", "light.kitchen"),
        ("tile_used", "light.pantry"),
        ("emit", "scene_evening"),
        *ended,
    }


async def test_a_device_trigger_fires_on_emit(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    hass.states.async_set("light.kitchen", "off")
    async_mock_service(hass, "light", "turn_on")
    async_mock_service(hass, "scene", "turn_on")
    runs = async_mock_service(hass, "test", "automation")
    await panel.async_show_spec(SPEC)
    assert await async_setup_component(
        hass,
        automation.DOMAIN,
        {
            automation.DOMAIN: [
                {
                    "triggers": [_trigger(panel.device_id, "tile_used", "light.kitchen")],
                    "actions": {"action": "test.automation", "data": {"what": "tile"}},
                },
                {
                    "triggers": [_trigger(panel.device_id, "emit", "scene_evening")],
                    "actions": {"action": "test.automation", "data": {"what": "{{ trigger.event.data.verb }}"}},
                },
            ]
        },
    )
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.tap", "value": 1})
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "scene_evening"})
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "unrelated"})
    await hass.async_block_till_done()
    assert [c.data["what"] for c in runs] == ["tile", "scene_evening"]


async def test_an_alert_ended_trigger(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    runs = async_mock_service(hass, "test", "automation")
    trigger = _trigger(panel.device_id, "alert_ended", "timeout")
    assert await async_setup_component(
        hass,
        automation.DOMAIN,
        {automation.DOMAIN: [{"triggers": [trigger], "actions": {"action": "test.automation"}}]},
    )
    data = {"device_id": panel.device_id, "title": "Door", "buttons": ["Open"], "timeout": 5}
    await hass.services.async_call(DOMAIN, "alert", data, blocking=True)
    fire(hass, "up/lumilang/emit", {"doc": "df_alert", "v": "alert.open"})
    await hass.async_block_till_done()
    assert runs == []  # ended `ok`
    await hass.services.async_call(DOMAIN, "alert", data, blocking=True)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done()
    assert len(runs) == 1
