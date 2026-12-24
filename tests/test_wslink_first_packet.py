"""HA-62: what a socket may do before its CONNECT, which the endpoint answers to anyone who can reach Home Assistant."""

from __future__ import annotations

from custom_components.lumilang import wslink_broker

from .wslink_wire import PID, closed, connect, publish, ws


async def test_a_silent_socket_is_closed_after_the_time_allowed(hass, link, monkeypatch):
    monkeypatch.setattr(wslink_broker, "CONNECT_WITHIN", 0.2)
    await closed(await ws(link))


async def test_more_than_one_kilobyte_before_a_connect_is_closed_unanswered(hass, link):
    sock = await ws(link)
    await sock.send_bytes(b"\x10\xff\x0f" + b"x" * 2000)
    await closed(sock)


async def test_a_packet_that_is_not_a_connect_first_is_closed_unanswered(hass, link):
    sock = await ws(link)
    await sock.send_bytes(publish(f"disp/{PID}/up/status", b"x"))
    await closed(sock)


async def test_a_connect_may_arrive_in_pieces(hass, link):
    sock = await ws(link)
    packet = connect(PID, PID, link.secret)
    for i in range(0, len(packet), 7):
        await sock.send_bytes(packet[i : i + 7])
    assert (await sock.receive()).data[3] == 0
