"""HA-62: the endpoint is reachable from wherever HA is, so it is safe before a login: what a socket may do before its
CONNECT is bounded, an address that keeps failing is shut, and what the link does not speak is refused with a close."""

from __future__ import annotations

import asyncio

from aiohttp import WSServerHandshakeError
import pytest

from custom_components.lumilang.wslink_broker import MAX_ADDRESSES, MAX_WAITING_PER_ADDRESS

from .wslink_wire import CONNACK_REFUSED, PID, closed, connect, login, publish, subscribe, until, ws

UNACCEPTABLE_LEVEL = b"\x20\x02\x00\x01"


async def refused_status(link) -> int:
    with pytest.raises(WSServerHandshakeError) as err:
        await ws(link)
    return err.value.status


async def test_one_address_has_two_sockets_waiting_at_most(hass, link):
    waiting = [await ws(link) for _ in range(MAX_WAITING_PER_ADDRESS)]
    await until(lambda: len(link.link.waiting) == MAX_WAITING_PER_ADDRESS)
    assert await refused_status(link) == 429
    await waiting.pop().close()
    await until(lambda: len(link.link.waiting) == MAX_WAITING_PER_ADDRESS - 1)
    assert (await login(link))[1][3] == 0  # room again, and a login does not wait for the others


async def test_five_wrong_secrets_in_a_minute_shut_the_address_for_ten(hass, link):
    now = [1000.0]
    link.link.now = lambda: now[0]
    for _ in range(4):
        assert (await login(link, secret="nope"))[1] == CONNACK_REFUSED
    now[0] += 61  # the minute is over: the four are forgotten
    for _ in range(5):
        assert (await login(link, secret="nope"))[1] == CONNACK_REFUSED
    assert await refused_status(link) == 429  # shut, even for the right secret
    now[0] += 599
    assert await refused_status(link) == 429
    now[0] += 2
    assert (await login(link))[1][3] == 0


async def test_the_address_table_is_bounded(hass, link):
    for i in range(MAX_ADDRESSES * 2):
        link.link._strike(f"10.1.{i // 250}.{i % 250}")
    assert len(link.link.bad) <= MAX_ADDRESSES


async def test_mqtt_5_is_refused_with_the_version_it_does_not_speak_and_a_close(hass, link):
    sock = await ws(link)
    await sock.send_bytes(connect(PID, PID, link.secret, level=5))
    assert (await sock.receive()).data == UNACCEPTABLE_LEVEL
    await closed(sock)
    assert link.link.live == {}


async def test_a_will_at_qos_2_is_refused(hass, link):
    sock = await ws(link)
    await sock.send_bytes(connect(PID, PID, link.secret, will=(f"disp/{PID}/up/status", b"offline", 2)))
    assert (await sock.receive()).data == CONNACK_REFUSED


@pytest.mark.parametrize(
    "packet",
    [publish(f"disp/{PID}/up/status", b"x", qos=2), subscribe(f"disp/{PID}/dn/#", qos=2)],
    ids=["publish at QoS 2", "subscribe at QoS 2"],
)
async def test_qos_2_is_refused_with_a_close_and_nothing_is_passed_on(hass, link, packet):
    sock, _ = await login(link)
    await sock.send_bytes(packet)
    await closed(sock)
    await asyncio.sleep(0.1)
    assert link.heard == []
