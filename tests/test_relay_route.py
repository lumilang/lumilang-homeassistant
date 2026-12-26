"""HA-105: Home Assistant's MQTT integration added or removed under a connected panel changes the route only.

Both directions: the panel keeps its connection and no event it sent is lost or doubled. A switch happens when
somebody installs or removes the MQTT integration, perhaps once in an installation's life, which is why it is
tested rather than watched.
"""

from __future__ import annotations

from custom_components.lumilang.wslink import WSLINK

from .wslink_wire import PID, login, publish, until

TOPIC = f"disp/{PID}/up/input"


async def send(sock, number: int) -> None:
    await sock.send_bytes(publish(TOPIC, str(number).encode(), qos=1))


def inputs(state) -> list[bytes]:
    return [payload for topic, payload, _retain in state.heard if topic == TOPIC]


async def test_the_route_changes_under_a_live_panel_without_a_reconnection_or_a_lost_event(
    hass, mock_hass_config, mqtt_mock_entry, link
):
    sock, _ack = await login(link)
    signed_in = link.link.live[PID]
    link.heard.clear()
    sent = 0
    for _ in range(3):  # Home Assistant serving the panel itself
        sent += 1
        await send(sock, sent)
    await until(lambda: len(inputs(link)) == sent)

    await mqtt_mock_entry()  # the MQTT integration appears
    await hass.async_block_till_done()
    assert link.broker_relay.on, link.broker_relay.reason
    for _ in range(3):  # ...and the broker it brought carries the panel
        sent += 1
        await send(sock, sent)
    await until(lambda: len(inputs(link)) == sent)

    entry = hass.config_entries.async_entries("mqtt")[0]
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not link.broker_relay.on
    for _ in range(3):  # ...and it is gone again
        sent += 1
        await send(sock, sent)
    await until(lambda: len(inputs(link)) == sent)

    assert inputs(link) == [str(n).encode() for n in range(1, sent + 1)]
    assert link.link.live[PID] is signed_in and not sock.closed  # the same session throughout
    await sock.close()


async def test_what_was_queued_when_the_route_changed_still_goes_out(hass, mock_hass_config, mqtt_mock_entry, link):
    """A panel's message reaches the broker from a callback that cannot wait, so it waits in a queue; the switch
    away empties that queue before it gives up the filter, and nothing the panel sent is lost."""
    await login(link)
    await mqtt_mock_entry()
    await hass.async_block_till_done()
    relay = link.broker_relay
    assert relay.on, relay.reason
    link.heard.clear()
    for number in range(1, 6):  # queued here and now, with the worker not yet run
        relay.publish(TOPIC, str(number).encode(), False, 1)
    entry = hass.config_entries.async_entries("mqtt")[0]
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not relay.on
    await until(lambda: len(inputs(link)) == 5)  # the one the broker never took is handed on here
    assert inputs(link) == [str(number).encode() for number in range(1, 6)]


async def test_what_home_assistant_knew_reaches_the_broker_it_moves_to(hass, mock_hass_config, mqtt_mock_entry, link):
    """Own broker to relay: the retained screen goes to the broker that now holds it, so a panel reading it later
    finds it there as well."""
    doc = f"disp/{PID}/dn/lumilang/doc"
    await link.link.async_publish(doc, b'{"doc":1}', True, 1)
    mqtt_mock = await mqtt_mock_entry()
    await hass.async_block_till_done()
    assert link.broker_relay.on
    published = [(call.args[1], call.args[3]) for call in mqtt_mock.async_publish.call_args_list if call.args[0] == doc]
    assert published == [(b'{"doc":1}', True)]


async def test_a_panel_still_reads_its_screen_after_the_route_changed_back(
    hass, mock_hass_config, mqtt_mock_entry, link
):
    """Relay to own broker: what the relay carried is still here, so the panel's next subscribe answers."""
    doc = f"disp/{PID}/dn/lumilang/doc"
    await mqtt_mock_entry()
    await hass.async_block_till_done()
    await link.link.async_publish(doc, b'{"doc":2}', True, 1)
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entries("mqtt")[0]
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert not hass.data[WSLINK].broker_relay.on
    assert link.link.retained[doc] == (b'{"doc":2}', 1)
