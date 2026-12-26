"""FleetTransport and WsTransport are one thing to the panel logic above them (HA-62): a subscription gets what is
published to it, retained first and flagged so, wildcards and unsubscribing work as in MQTT."""

from __future__ import annotations

import asyncio
import socket

import pytest

from custom_components.lumilang.transport import BrokerConfig as FleetConfig, FleetTransport, WsTransport

from .open_broker import OpenBroker
from .wslink_wire import until


class Heard:
    def __init__(self) -> None:
        self.got: list[tuple[str, str, bool]] = []

    def __call__(self, topic: str, payload: str, retain: bool) -> None:
        self.got.append((topic, payload, retain))


@pytest.fixture
async def fleet_transport(hass, socket_enabled):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    broker = OpenBroker()
    await broker.start(port)
    transport = FleetTransport(hass, FleetConfig("127.0.0.1", port))
    await transport.async_connect()
    yield transport
    await transport.async_close()
    await broker.stop()


@pytest.fixture
def ws_transport(link):
    return WsTransport(link.link)


@pytest.fixture(params=["fleet", "ws"])
def transport(request):
    """Both, each with a real broker behind it."""
    return request.getfixturevalue(f"{request.param}_transport")


async def test_a_subscription_gets_what_matches_and_nothing_else(transport):
    heard = Heard()
    await transport.async_subscribe("disp/a/dn/#", heard)
    await asyncio.sleep(0.3)  # a fleet subscription takes a round trip
    await transport.async_publish("disp/a/dn/lumilang/patch", '{"x":1}')
    await transport.async_publish("disp/b/dn/lumilang/patch", "other panel")
    await until(lambda: heard.got)
    await asyncio.sleep(0.2)
    assert heard.got == [("disp/a/dn/lumilang/patch", '{"x":1}', False)]


async def test_a_retained_message_reaches_a_later_subscriber_flagged_retained(transport):
    await transport.async_publish("disp/a/dn/lumilang/doc", "doc", retain=True)
    stored = Heard()  # the broker forwards live only after it stored the message: a later subscriber gets it retained
    await transport.async_subscribe("disp/a/#", stored)
    await until(lambda: stored.got)
    heard = Heard()
    await transport.async_subscribe("disp/+/dn/lumilang/doc", heard)
    await until(lambda: heard.got)
    assert heard.got == [("disp/a/dn/lumilang/doc", "doc", True)]


async def test_an_unsubscribed_callback_hears_nothing_more(transport):
    heard = Heard()
    unsubscribe = await transport.async_subscribe("disp/a/dn/#", heard)
    await asyncio.sleep(0.3)
    await transport.async_publish("disp/a/dn/x", "one")
    await until(lambda: heard.got)
    unsubscribe()
    await asyncio.sleep(0.1)
    await transport.async_publish("disp/a/dn/x", "two")
    await asyncio.sleep(0.3)
    assert [p for _t, p, _r in heard.got] == ["one"]
