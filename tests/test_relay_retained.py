"""What a configured broker kept, on the relay route: handed to a listener exactly once (HA-105).

A broker clears the retain flag when it delivers to a subscription that was already there (MQTT-3.3.1-9), so a
message published while nothing in Home Assistant listened is only in the broker: subscribing again is what brings it
back. It then arrives on the relay's one filter, where the link already holds it, and a listener must not see it
twice. The loopback here clears the flag and replays on a new subscription, as a real broker does; the test plugin's
own keeps the flag, which hid this.
"""

from __future__ import annotations

import pytest

from custom_components.lumilang import mqtt_codec as codec
from custom_components.lumilang.transport import WsTransport

from .conftest import fire
from .wslink_wire import PID, until


@pytest.fixture
def broker_clears_retain(hass, mqtt_mock):
    """The loopback as a broker behaves: live without the flag, kept, and replayed to a new subscription with it."""
    client = mqtt_mock._mqttc
    held: dict[str, bytes] = {}
    publish, subscribe = client.publish.side_effect, client.subscribe.side_effect

    def keep_and_clear(topic, payload=None, qos=0, retain=False, *rest, **named):
        if retain or named.get("retain"):
            held[topic] = payload or b""
        return publish(topic, payload, qos, False, *rest, **{**named, "retain": False} if "retain" in named else named)

    def replay(topic, qos=0, *rest, **named):
        out = subscribe(topic, qos, *rest, **named)
        for kept_topic, kept in list(held.items()):
            if codec.matches(topic, kept_topic):
                hass.loop.call_soon(fire_kept, kept_topic, kept)
        return out

    def fire_kept(topic: str, payload: bytes) -> None:
        fire(hass, topic.split("/", 2)[2], payload.decode(), retain=True, panel=topic.split("/")[1])

    client.publish.side_effect = keep_and_clear
    client.subscribe.side_effect = replay
    return held


@pytest.fixture
async def relayed(hass, broker_clears_retain, link):
    await hass.async_block_till_done()
    assert link.broker_relay.on, link.broker_relay.reason
    link.panels = WsTransport(link.link)
    return link


async def test_a_retained_message_the_link_already_holds_is_not_handed_on_twice(hass, relayed):
    """The reviewer's own reproduction: the broker sends it again, and a listener has had it once."""
    own, topic = f"disp/{PID}/up/#", f"disp/{PID}/up/health"
    fire(hass, "up/health", {"version": "emu-0.1"}, retain=True, panel=PID)  # held before any listener existed
    await until(lambda: relayed.heard)
    await hass.async_block_till_done()
    assert topic in relayed.link.retained

    got: list = []
    await relayed.panels.async_subscribe(own, lambda t, p, r: got.append((t, p, r)))
    await hass.async_block_till_done()
    fire(hass, "up/health", {"version": "emu-0.1"}, retain=True, panel=PID)  # the replay the subscription asked for
    await hass.async_block_till_done()
    assert got == [(topic, '{"version": "emu-0.1"}', True)]


async def test_what_a_panel_sent_live_carries_no_retain_flag_through_the_relay(hass, relayed):
    """As a broker hands it on: the flag is the mark of a replay, so nothing can tell the routes apart."""
    got: list = []
    await relayed.panels.async_subscribe(f"disp/{PID}/up/#", lambda t, p, r: got.append((t, p, r)))
    await relayed.link.async_publish(f"disp/{PID}/up/status", b"online", True, 1)
    await hass.async_block_till_done()
    assert got == [(f"disp/{PID}/up/status", "online", False)]


async def test_a_broker_that_comes_back_hands_what_it_kept_on_no_second_time(hass, relayed):
    """A reconnect replays every retained topic to this subscription again; a listener has had each one."""
    got: list = []
    await relayed.panels.async_subscribe(f"disp/{PID}/up/#", lambda t, p, r: got.append((t, p, r)))
    fire(hass, "up/health", {"version": "emu-0.1"}, retain=True, panel=PID)
    await hass.async_block_till_done()
    assert len(got) == 1

    hass.data["mqtt"].client._retained_topics.clear()  # what a reconnect leaves: every topic may arrive again
    fire(hass, "up/health", {"version": "emu-0.1"}, retain=True, panel=PID)
    await hass.async_block_till_done()
    assert got == [(f"disp/{PID}/up/health", '{"version": "emu-0.1"}', True)]
