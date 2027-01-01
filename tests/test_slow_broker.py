"""Behind a slow broker a panel's changes wait as one: nothing piles up, and the newest value is the one sent."""

from __future__ import annotations

import asyncio
import json

from homeassistant.exceptions import HomeAssistantError
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang.const import PATCH_DEBOUNCE
from custom_components.lumilang.transport import HaMqttTransport

from .conftest import published


@pytest.mark.parametrize("ends", ["answers", "fails"])
async def test_a_burst_waits_as_one_change_with_the_newest_value(  # @req HA-95
    hass, mqtt_mock, panel_entry, monkeypatch, freezer, ends
):
    free, waiting = asyncio.Event(), []
    real = HaMqttTransport.async_publish

    async def publish(self, topic, payload, retain=False, qos=1):
        if topic.endswith("dn/lumilang/state") and not free.is_set():
            waiting.append(payload)
            await free.wait()
            if ends == "fails":
                raise HomeAssistantError("No answer from the broker.")
        await real(self, topic, payload, retain, qos)

    async def change(level: int) -> None:
        hass.states.async_set("light.a", "on", {"brightness": level, "supported_color_modes": ["brightness"]})
        await asyncio.sleep(0)
        freezer.tick(PATCH_DEBOUNCE + 0.05)
        async_fire_time_changed(hass)
        for _ in range(5):
            await asyncio.sleep(0)

    hass.states.async_set("light.a", "on", {"brightness": 255, "supported_color_modes": ["brightness"]})
    await panel_entry.runtime_data.async_show_spec({"tiles": [{"entity": "light.a", "size": "2x2"}]})
    await hass.async_block_till_done()
    monkeypatch.setattr(HaMqttTransport, "async_publish", publish)
    before = len(published(mqtt_mock, "dn/lumilang/patch"))
    for level in (26, 51, 77, 102, 128):
        await change(level)
    assert len(waiting) == 1 and len(published(mqtt_mock, "dn/lumilang/patch")) == before + 1
    free.set()
    for _ in range(5):
        await asyncio.sleep(0)
    freezer.tick(PATCH_DEBOUNCE + 0.05)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    patches = [json.loads(p) for p, _ in published(mqtt_mock, "dn/lumilang/patch")[before:]]
    assert [p["t0.lvl"] for p in patches] == [10, 50]
    assert json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])["t0.lvl"] == 50
