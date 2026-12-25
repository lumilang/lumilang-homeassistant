"""C2: what HA could not send while the broker was down goes out once it is back, so a panel reconnecting to the
broker's retained copy reads HA's current state with no one re-saving the screen."""

from __future__ import annotations

import asyncio
import json

from homeassistant.components.mqtt.const import MQTT_CONNECTION_STATE
from homeassistant.components.mqtt.models import DATA_MQTT
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_send
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang.const import PATCH_DEBOUNCE
from custom_components.lumilang.transport import HaMqttTransport

from .conftest import fire, published


@pytest.fixture
def broker(monkeypatch):
    """A broker that can go away: every publish fails while `down` holds."""
    state = {"down": False}
    real = HaMqttTransport.async_publish

    async def publish(self, topic, payload, retain=False, qos=1):
        if state["down"]:
            raise HomeAssistantError("The client is not currently connected.")
        await real(self, topic, payload, retain, qos)

    monkeypatch.setattr(HaMqttTransport, "async_publish", publish)
    return state


async def _change_while_down(hass, mqtt_mock, panel_entry, broker, freezer) -> int:
    hass.states.async_set("light.a", "off")
    await panel_entry.runtime_data.async_show_spec({"tiles": ["light.a"]})
    broker["down"] = True
    hass.states.async_set("light.a", "on")
    await hass.async_block_till_done()
    freezer.tick(PATCH_DEBOUNCE + 1)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    broker["down"] = False
    return len(published(mqtt_mock, "dn/lumilang/state"))


def _reconnect(hass) -> None:
    """HA's client is connected again: it forgets which retained messages it delivered, and says so."""
    hass.data[DATA_MQTT].client._retained_topics.clear()
    async_dispatcher_send(hass, MQTT_CONNECTION_STATE, True)


def _on(mqtt_mock) -> int:
    return json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])["t0.on"]


@pytest.mark.parametrize("back", ["home assistant reconnects", "the panel says online"])
async def test_a_change_made_while_the_broker_was_down_reaches_the_panel(
    hass, mqtt_mock, panel_entry, broker, freezer, back
):
    before = await _change_while_down(hass, mqtt_mock, panel_entry, broker, freezer)
    if back == "home assistant reconnects":
        _reconnect(hass)
    else:
        fire(hass, "up/status", "online")
    await hass.async_block_till_done()
    assert len(published(mqtt_mock, "dn/lumilang/state")) == before + 1 and _on(mqtt_mock) == 1


async def test_nothing_is_sent_again_when_nothing_was_missed(hass, mqtt_mock, panel_entry, broker, monkeypatch):
    monkeypatch.setattr("custom_components.lumilang.panel.DOC_SETTLE_S", 1.0)
    await panel_entry.runtime_data.async_show_spec({"tiles": ["light.a"]})
    await hass.async_block_till_done()
    own = published(mqtt_mock, "dn/lumilang/doc")[-1][0]
    before = len(mqtt_mock.async_publish.mock_calls)
    _reconnect(hass)
    await asyncio.sleep(0.1)  # HA has resubscribed and waits for the replay
    fire(hass, "dn/lumilang/doc", own, retain=True)  # the broker kept it: its replay on HA's new subscription
    fire(hass, "up/status", "online")
    await hass.async_block_till_done()
    sent = [c.args[0] for c in mqtt_mock.async_publish.call_args_list[before:] if c.args[3]]  # live time (HA-40) aside
    assert sent == []


async def test_a_broker_that_kept_nothing_gets_the_screen_again(hass, mqtt_mock, panel_entry, broker):
    """A broker without persistence comes back empty: no retained document replays, so HA sends doc and state."""
    await panel_entry.runtime_data.async_show_spec({"tiles": ["light.a"]})
    docs, states = len(published(mqtt_mock, "dn/lumilang/doc")), len(published(mqtt_mock, "dn/lumilang/state"))
    _reconnect(hass)
    await hass.async_block_till_done()
    assert len(published(mqtt_mock, "dn/lumilang/doc")) == docs + 1
    assert len(published(mqtt_mock, "dn/lumilang/state")) == states + 1
