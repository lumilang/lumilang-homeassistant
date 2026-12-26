"""HA-105: a panel's message that the broker relays to Home Assistant's MQTT reaches the integration once.

A duplicate here looks like a doubled tap or a light flipping twice, never like a loop, so only this test would ever
catch it. The mocked MQTT client hands every publish back to its subscribers, as a broker does, so the round trip
these tests rely on is the real one.
"""

from __future__ import annotations

import pytest

from .wslink_wire import PID, login, publish, until


@pytest.fixture
async def relayed(hass, mqtt_mock, link):
    """The broker with Home Assistant's MQTT behind it."""
    await hass.async_block_till_done()
    assert link.broker_relay.on, link.broker_relay.reason
    return link


async def test_a_panels_message_reaches_the_integration_once_on_the_relay(hass, relayed):
    sock, _ack = await login(relayed)
    relayed.heard.clear()
    await sock.send_bytes(publish(f"disp/{PID}/up/status", b"online", qos=1))
    await until(lambda: relayed.heard)
    await hass.async_block_till_done()
    assert relayed.heard == [(f"disp/{PID}/up/status", b"online", False)]
    await sock.close()


async def test_home_assistants_own_message_reaches_its_listeners_once_on_the_relay(hass, relayed):
    relayed.heard.clear()
    await relayed.link.async_publish(f"disp/{PID}/dn/lumilang/patch", b'{"x":1}', False, 1)
    await until(lambda: relayed.heard)
    await hass.async_block_till_done()
    assert relayed.heard == [(f"disp/{PID}/dn/lumilang/patch", b'{"x":1}', False)]


async def test_this_catches_a_message_handed_on_where_it_is_published_as_well(hass, relayed, monkeypatch):
    """The fault the two tests above forbid, planted: the broker relays a panel's message and also hands it on here."""
    link = relayed.link
    handed = link._hand_on

    def twice(topic: str, payload: bytes, retain: bool, qos: int) -> None:
        handed(topic, payload, retain, qos)
        link.inbound(topic, payload, False, qos)

    monkeypatch.setattr(link, "_hand_on", twice)
    sock, _ack = await login(relayed)
    relayed.heard.clear()
    await sock.send_bytes(publish(f"disp/{PID}/up/status", b"online", qos=1))
    await until(lambda: len(relayed.heard) > 1)
    assert relayed.heard == [(f"disp/{PID}/up/status", b"online", False)] * 2
    await sock.close()
