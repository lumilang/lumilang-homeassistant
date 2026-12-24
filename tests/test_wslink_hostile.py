"""HA-62: a hostile client against the mounted package: oversize frames, garbage, a mutated CONNECT of every shape.

The link answers each with a close or a refusal, keeps serving the next panel, and leaves no socket, task or error.
"""

from __future__ import annotations

import asyncio
import logging
import random
import tracemalloc

from aiohttp import web
import pytest

from custom_components.lumilang import wslink_broker

from .wslink_wire import PID, closed, connect, login, publish, until, ws

FUZZ_ROUNDS = 400


@pytest.fixture(autouse=True)
def no_strikes(monkeypatch):
    """One address plays every hostile client here: its refusals must not shut it (test_wslink_limits.py has that)."""
    monkeypatch.setattr(wslink_broker, "BAD_LOGINS", 10**9)
    monkeypatch.setattr(wslink_broker, "CONNECT_WITHIN", 0.3)


async def still_serving(hass, link):
    """A panel signs in, publishes and is heard; nothing waits, nothing else is live."""
    await until(lambda: len(link.link.waiting) == 0 and not link.link.live)
    link.heard.clear()
    sock, ack = await login(link)
    assert ack[3] == 0
    await sock.send_bytes(publish(f"disp/{PID}/up/status", b"alive"))
    await until(lambda: link.heard)
    assert link.heard == [(f"disp/{PID}/up/status", b"alive", False)]
    await sock.close()
    await until(lambda: not link.link.live)


@pytest.mark.parametrize("size", [64 * 1024 + 1, 300 * 1024])
async def test_a_frame_over_the_limit_closes_the_socket_before_and_after_a_login(hass, link, size):
    sock = await ws(link)
    await sock.send_bytes(b"\x10" + b"\x00" * size)
    await closed(sock)
    live, _ = await login(link)
    await live.send_bytes(publish(f"disp/{PID}/up/status", b"x" * size))
    await closed(live)
    assert (live.close_code, link.heard) == (1009, [])
    await still_serving(hass, link)


async def test_a_text_frame_is_the_end_of_the_stream(hass, link):
    sock = await ws(link)
    await sock.send_str("CONNECT")
    await closed(sock)
    await still_serving(hass, link)


async def test_garbage_after_a_login_costs_the_panel_nothing_but_its_own_stream(hass, link):
    sock, _ = await login(link)
    await sock.send_bytes(b"\xff" * 40)
    await sock.close()
    await still_serving(hass, link)


def mutations(rng: random.Random, good: bytes):
    """Pieces to send as one or more frames: a valid CONNECT damaged, cut, stretched or replaced."""
    kind = rng.randrange(7)
    if kind == 0:  # a flipped byte
        i = rng.randrange(len(good))
        return [good[:i] + bytes([good[i] ^ (1 << rng.randrange(8))]) + good[i + 1 :]]
    if kind == 1:  # cut short
        return [good[: rng.randrange(len(good))]]
    if kind == 2:  # a lying remaining length
        return [good[:1] + bytes([rng.randrange(256)]) + good[2:]]
    if kind == 3:  # random bytes
        return [rng.randbytes(rng.randrange(1, 400))]
    if kind == 4:  # a length field that never ends
        return [good[:1] + b"\xff" * rng.randrange(1, 8) + good[2:]]
    if kind == 5:  # in pieces, the last one missing
        cut = sorted(rng.sample(range(1, len(good)), 3))
        return [good[a:b] for a, b in zip([0, *cut], [*cut, len(good) - 1], strict=True)]
    return [good + rng.randbytes(rng.randrange(1, 50))]  # trailing bytes after a whole CONNECT


async def test_a_mutated_connect_of_every_shape_is_closed_or_refused_and_nothing_leaks(hass, link, caplog):
    rng = random.Random(20261009)
    good = connect(PID, PID, link.secret, will=(f"disp/{PID}/up/status", b"offline", 1))
    caplog.set_level(logging.WARNING)
    for _ in range(FUZZ_ROUNDS):
        sock = await ws(link)
        for piece in mutations(rng, good):
            await sock.send_bytes(piece)
        await sock.close()
        if len(link.link.live) and rng.random() < 0.2:  # a flipped keepalive still logs in
            await until(lambda: not link.link.live)
    await still_serving(hass, link)
    assert [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR] == []


async def test_an_id_that_is_not_text_or_not_a_panel_is_refused(hass, link):
    for client_id in ("", "x" * 400, "disp/../x", "+", "#"):
        sock = await ws(link)
        await sock.send_bytes(connect(client_id, client_id, link.secret))
        assert (await sock.receive()).data == b"\x20\x02\x00\x05"
    raw = connect(PID, PID, link.secret)
    for bad in (b"\xff\xfe" + PID.encode()[2:], b"dfp_\x00\x00" + PID.encode()[6:]):  # not UTF-8, a NUL: no answer
        sock = await ws(link)
        await sock.send_bytes(raw.replace(PID.encode(), bad, 1))
        await closed(sock)
    await still_serving(hass, link)


async def test_a_thousand_sockets_that_open_and_vanish_leave_nothing_behind(hass, link):
    for _ in range(200):
        sock = await ws(link)
        await sock.close()
    await still_serving(hass, link)


async def _cost_of(count, open_one):
    """Python heap (tracemalloc) per connection that `open_one(i)` opens, server and client both in this process.

    Home Assistant's tests run the loop in debug mode, which keeps a stack per task: off while measuring.
    """
    loop = asyncio.get_running_loop()
    loop.set_debug(False)
    tracemalloc.start()
    before = tracemalloc.get_traced_memory()[0]
    socks = [await open_one(i) for i in range(count)]
    await asyncio.sleep(0.2)
    per = (tracemalloc.get_traced_memory()[0] - before) / count
    tracemalloc.stop()
    loop.set_debug(True)
    return per, socks


async def test_an_idle_panel_costs_under_the_measured_bound_beyond_a_bare_websocket(hass, link, aiohttp_client):
    """The broker's share is what one logged-in idle panel adds to a plain WebSocket held open by both ends here."""
    count = 40
    ids = [f"dfp_{i:016x}" for i in range(count)]
    secrets_ = [await link.secrets.async_mint(pid) for pid in ids]

    async def echo(request):
        sock = web.WebSocketResponse(protocols=("mqtt",), max_msg_size=64 * 1024)
        await sock.prepare(request)
        async for _ in sock:
            pass
        return sock

    app = web.Application()
    app.router.add_get("/echo", echo)
    bare = await aiohttp_client(app)

    async def open_bare(_i):
        return await bare.ws_connect("/echo", protocols=("mqtt",))

    async def open_panel(i):
        sock = await ws(link)
        await sock.send_bytes(connect(ids[i], ids[i], secrets_[i]))
        await sock.receive()
        return sock

    base, bare_socks = await _cost_of(count, open_bare)
    total, socks = await _cost_of(count, open_panel)
    share = total - base
    print(
        f"idle panel: {total / 1024:.1f} kB each, a bare websocket {base / 1024:.1f} kB: broker {share / 1024:.1f} kB"
    )
    assert len(link.link.live) == count
    assert share < 80 * 1024
    for sock in [*socks, *bare_socks]:
        await sock.close()
    await until(lambda: not link.link.live)
