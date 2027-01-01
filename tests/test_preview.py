"""The editor's live preview on a panel: opt-in, never the saved screen, runs nothing, and gives the glass back."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import json

from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.lumilangopt import optimise
from custom_components.lumilang.preview import IDLE

from .conftest import fire, published

T = f"{DOMAIN}/designs"
DESIGN = {"pages": [{"title": "Hall", "tiles": ["switch.fan"]}]}


@pytest.fixture
async def saved(hass, mqtt_mock, panel_entry):
    """A panel showing its own screen, with the publishes of setting it up forgotten."""
    hass.states.async_set("switch.fan", "off", {"friendly_name": "Fan"})
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen"})
    await panel_entry.runtime_data.async_show_spec({"tiles": ["light.kitchen"]})
    await hass.async_block_till_done()
    mqtt_mock.async_publish.reset_mock()
    return panel_entry.runtime_data


async def _start(client, **kw) -> dict:
    await client.send_json_auto_id({"type": f"{T}/preview", "panel_id": "disp-b2", "design": DESIGN, **kw})
    return await client.receive_json()


async def test_a_preview_sends_the_design_unretained_and_keeps_the_saved_screen(hass, mqtt_mock, saved, hass_ws_client):
    client = await hass_ws_client(hass)
    screen_before, sent_before = saved.screen, dict(saved.sent)
    await hass.async_block_till_done()
    assert published(mqtt_mock, "dn/lumilang/doc") == []  # nothing goes to the panel until a preview is asked for
    assert (await _start(client))["success"]
    await hass.async_block_till_done()
    docs = published(mqtt_mock, "dn/lumilang/doc")
    assert len(docs) == 1 and docs[0][1] is False and json.loads(docs[0][0])["lumilang"] == 1
    assert published(mqtt_mock, "dn/lumilang/theme") == []  # the panel's own look stays
    assert saved.screen is screen_before and saved.sent == sent_before

    mqtt_mock.async_publish.reset_mock()
    await client.send_json_auto_id({"type": f"{T}/preview_update", "panel_id": "disp-b2", "design": DESIGN})
    assert (await client.receive_json())["success"]
    assert published(mqtt_mock, "dn/lumilang/doc") == [] and len(published(mqtt_mock, "dn/lumilang/patch")) == 1
    renamed = {"pages": [{"title": "Hallway", "tiles": ["switch.fan"]}]}
    await client.send_json_auto_id({"type": f"{T}/preview_update", "panel_id": "disp-b2", "design": renamed})
    assert (await client.receive_json())["success"]
    assert len(published(mqtt_mock, "dn/lumilang/doc")) == 1  # the structure changed: the document again


async def test_a_preview_wears_the_glass_the_editor_shows(hass, mqtt_mock, saved, hass_ws_client):  # @req HA-35
    """The editor's light or dark glass goes with the preview and its updates: the panel gets the colours shown."""
    client = await hass_ws_client(hass)

    async def next_doc(message: dict) -> str:
        """The document the panel is sent for `message`: it runs after the answer, so wait for the publish."""
        mqtt_mock.async_publish.reset_mock()
        await client.send_json_auto_id(message)
        assert (await client.receive_json())["success"]
        for _ in range(100):
            await hass.async_block_till_done()
            if docs := published(mqtt_mock, "dn/lumilang/doc"):
                return docs[-1][0]
            await asyncio.sleep(0.02)
        raise AssertionError("no document was sent")

    start = {"type": f"{T}/preview", "panel_id": "disp-b2", "design": DESIGN}
    update = {**start, "type": f"{T}/preview_update"}
    light = await next_doc({**start, "glass": "light"})
    assert await next_doc(update) != light  # no glass: the look's own, dark at night
    assert await next_doc({**update, "glass": "light"}) == light


async def test_ending_puts_the_saved_screen_back(hass, mqtt_mock, saved, hass_ws_client):
    client = await hass_ws_client(hass)
    reply = await _start(client)
    await hass.async_block_till_done()
    mqtt_mock.async_publish.reset_mock()
    await client.send_json_auto_id({"type": "unsubscribe_events", "subscription": reply["id"]})
    await client.receive_json()
    await hass.async_block_till_done()
    assert [r for _, r in published(mqtt_mock, "dn/lumilang/doc")] == [True]
    assert json.loads(published(mqtt_mock, "dn/lumilang/doc")[0][0]) == optimise(saved.screen["document"])[0]
    assert saved.preview is None


async def test_taps_on_a_previewing_panel_run_nothing_and_are_named(hass, mqtt_mock, saved, hass_ws_client):
    calls = async_mock_service(hass, "switch", "turn_on")
    client = await hass_ws_client(hass)
    await _start(client)
    await hass.async_block_till_done()
    state = json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])
    tid = next(k for k in state if k.endswith(".on")).split(".")[0]
    fire(hass, "up/lumilang/emit", {"v": f"{tid}.tap", "value": 1})
    await hass.async_block_till_done()
    events = [(await client.receive_json())["event"] for _ in range(2)]
    assert {"tapped": True} in events and {"would_run": ["switch.turn_on · Fan"]} in events
    assert calls == []


async def test_a_panel_in_use_asks_first(hass, mqtt_mock, saved, hass_ws_client):
    fire(hass, "up/lumilang/emit", {"v": "x.tap"})
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    reply = await _start(client)
    assert reply["error"]["code"] == "in_use" and reply["error"]["message"].startswith("tap:")
    assert (await _start(client, force=True))["success"]


async def test_idle_another_editor_or_home_assistant_ends_it(hass, mqtt_mock, saved, hass_ws_client):
    first, second = await hass_ws_client(hass), await hass_ws_client(hass)
    await _start(first)
    await _start(second)
    assert (await first.receive_json())["event"] == {"ended": "replaced"}
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=IDLE + 1))
    await hass.async_block_till_done()
    assert (await second.receive_json())["event"] == {"ended": "idle"}
    assert saved.preview is None

    third = await hass_ws_client(hass)
    await _start(third)
    await hass.services.async_call(DOMAIN, "alert", {"device_id": saved.device_id, "title": "Door"}, blocking=True)
    assert (await third.receive_json())["event"] == {"ended": "alert"}


async def test_the_saved_screen_waits_while_previewing(hass, mqtt_mock, saved, hass_ws_client):
    client = await hass_ws_client(hass)
    reply = await _start(client)
    await hass.async_block_till_done()
    mqtt_mock.async_publish.reset_mock()
    hass.states.async_set("light.kitchen", "off", {"friendly_name": "Kitchen"})
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await saved.async_show_spec({"tiles": ["switch.fan"]})  # an automation shows a screen meanwhile
    await hass.async_block_till_done()
    assert published(mqtt_mock, "dn/lumilang/state") == [] and published(mqtt_mock, "dn/lumilang/doc") == []
    await client.send_json_auto_id({"type": "unsubscribe_events", "subscription": reply["id"]})
    await client.receive_json()
    await hass.async_block_till_done()
    docs = published(mqtt_mock, "dn/lumilang/doc")
    assert json.loads(docs[-1][0]) == optimise(saved.screen["document"])[0] and saved.screen["spec"] == {
        "tiles": ["switch.fan"]
    }


async def test_a_preview_gives_a_panel_short_of_memory_few_pictures(hass, saved, hass_ws_client):  # @req HA-303
    await hass.config.async_update(internal_url="http://ha.local:8123")
    hass.states.async_set("camera.door", "idle", {"friendly_name": "Door"})
    fire(hass, "up/health", {"up_ms": 50_000, "heap": 90_000})
    design = {"pages": [{"title": "Door", "tiles": ["camera.door"]}]}
    assert (await _start(await hass_ws_client(hass), design=design))["success"]
    for _ in range(500):  # the answer comes before the design is compiled and its camera has a link
        if (feed := hass.data[DOMAIN].get("camera")) and feed.links:
            break
        await asyncio.sleep(0.01)

    def paces() -> set[float]:
        return {link.pace for link in hass.data[DOMAIN]["camera"].links.values()}

    links = hass.data[DOMAIN]["camera"].links
    assert paces() == {0.0}
    links.clear()
    fire(hass, "up/health", {"up_ms": 60_000, "heap": 21_000})
    await hass.async_block_till_done()
    assert paces() == {5.0}
