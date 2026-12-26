"""HA-105: what Home Assistant's MQTT broker kept before a panel had a listener here still reaches it.

A panel publishes its announce, status and health retained. While nothing in Home Assistant is subscribed to those
topics, the broker keeps them and this process hears each one live, with the retain flag cleared (MQTT-3.3.1-9), so
nothing is kept here either. A panel added afterwards would then wait a whole health interval for its first
reading - which is what a real broker showed. A listener new to the link therefore asks the broker again.
"""

from __future__ import annotations

import pytest

from custom_components.lumilang.transport import WsTransport

from .conftest import fire
from .wslink_wire import PID, until


@pytest.fixture
async def relayed(hass, mqtt_mock, link):
    """The broker with Home Assistant's MQTT behind it, and the filters asked of that broker."""
    await hass.async_block_till_done()
    assert link.broker_relay.on, link.broker_relay.reason
    link.filters = lambda: [call.args[0] for call in mqtt_mock.async_subscribe.call_args_list]
    link.panels = WsTransport(link.link)
    return link


async def test_a_listener_new_to_the_link_asks_the_broker_for_what_it_kept(hass, relayed):
    own = f"disp/{PID}/up/#"
    assert own not in relayed.filters()
    await relayed.panels.async_subscribe(own, lambda *_args: None)
    await hass.async_block_till_done()
    assert own in relayed.filters(), relayed.filters()


async def test_a_second_listener_asks_again_for_the_same_filter(hass, relayed):
    """A panel reloaded while the first ask is still open needs what the broker took in between: on a real broker,
    an entry reload left its readings behind until every listener asked for itself."""
    own = f"disp/{PID}/up/#"
    await relayed.panels.async_subscribe(own, lambda *_args: None)
    await hass.async_block_till_done()
    asked = relayed.filters().count(own)
    await relayed.panels.async_subscribe(own, lambda *_args: None)  # a second listener, the same filter
    await hass.async_block_till_done()
    assert relayed.filters().count(own) == asked + 1


async def test_what_the_broker_replays_is_handed_on_once(hass, relayed):
    await relayed.panels.async_subscribe(f"disp/{PID}/up/#", lambda *_args: None)
    await hass.async_block_till_done()
    relayed.heard.clear()
    fire(hass, "up/health", {"version": "emu-0.1"}, retain=True, panel=PID)
    await until(lambda: relayed.heard)
    await hass.async_block_till_done()
    assert relayed.heard == [(f"disp/{PID}/up/health", b'{"version": "emu-0.1"}', True)]
