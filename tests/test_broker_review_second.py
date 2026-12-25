"""The second independent review of the panel broker (2026-12-23), written by the reviewer: each test failed on the
broker it read (9b23d30) and passes since. Numbers in the names are that review's."""  # @req HA-62

from __future__ import annotations

import asyncio
import logging
import os
import stat
import time

from homeassistant.helpers.json import save_json
import pytest

from custom_components.lumilang import wslink_broker

from .test_broker_review import HELD_CPU, STALL, LoopLag, read_all, sign_in
from .test_local_broker import ACCOUNT, IDENT
from .wslink_wire import CONNACK_OK, CONNACK_REFUSED, DISCONNECT, _packet, _s, connect, publish, until, ws


async def _short_id_panel(broker, account="dfp_5555555555555555", panel_id="a"):
    key = await broker.secrets.async_mint(account)
    return await sign_in(broker, panel_id, account, key)


@pytest.mark.parametrize("panel_id", ["a", IDENT])
async def test_new_1_one_subscribe_with_thousands_of_filters_never_holds_the_loop(hass, broker, panel_id):
    """_subscribe rebuilds self.filters once per filter and checks MAX_SUBSCRIPTIONS only after: O(n^2) on the loop.
    Ten logins in a row, each sending one full SUBSCRIBE, as a panel that reconnects at once would."""
    key = await broker.secrets.async_mint("dfp_5555555555555555")
    prefix = f"disp/{panel_id}/dn/"
    count = (wslink_broker.MAX_PACKET - 8) // (len(prefix) + 3 + 3)
    filters = b"".join(_s(f"{prefix}{n:03x}") + b"\x01" for n in range(count))
    packet = _packet(0x82, b"\x00\x01" + filters)
    assert len(packet) <= wslink_broker.MAX_PACKET
    held, stalled = [], []
    for _ in range(10):
        reader, writer = await sign_in(broker, panel_id, "dfp_5555555555555555", key)
        async with LoopLag() as lag:
            writer.write(packet)
            await read_all(reader, 3.0)
        held.append(lag.worst_cpu)
        stalled.append(lag.worst)
    logging.getLogger(__name__).warning(
        "id of %s chars, SUBSCRIBE of %s filters: loop held worst %.0f ms of CPU (%.0f ms of wall clock), "
        "summed over 10 logins %.0f ms of CPU",
        len(panel_id),
        count,
        max(held) * 1e3,
        max(stalled) * 1e3,
        sum(held) * 1e3,
    )
    assert max(held) < HELD_CPU, f"one SUBSCRIBE held the event loop {max(held) * 1e3:.0f} ms of CPU"
    assert max(stalled) < STALL, f"one SUBSCRIBE stalled the event loop {max(stalled) * 1e3:.0f} ms"


async def test_new_2_retained_publishes_past_the_cap_write_one_warning(hass, broker, caplog):
    """Finding 13 again by another packet: every retained PUBLISH over MAX_RETAINED logs a WARNING."""
    _reader, writer = await sign_in(broker)
    for n in range(wslink_broker.MAX_RETAINED):
        writer.write(publish(f"disp/{IDENT}/up/t{n}", b"x", retain=True))
    writer.write(b"".join(publish(f"disp/{IDENT}/up/over{n}", b"x", retain=True) for n in range(300)))
    await asyncio.sleep(0.5)
    writer.write(DISCONNECT)
    warnings = [r for r in caplog.records if r.levelno >= logging.WARNING and "lumilang" in r.name]
    logging.getLogger(__name__).warning("%s warnings from 300 retained publishes", len(warnings))
    assert len(warnings) <= 1, f"{len(warnings)} warnings from one panel's 300 retained publishes"


@pytest.mark.parametrize("widen", [0.0, 0.05])
async def test_new_3_two_logins_racing_for_a_live_id_leave_no_orphan_and_no_will(hass, broker, widen):
    """Both new logins await async_close(old), then both assign live[id]: the first is orphaned, still connected,
    outside MAX_LIVE, and its retained will 'offline' is heard while the panel is online on the other.
    The window is widened by 50 ms in async_close (an old connection slow to let go); nothing in _serve excludes it."""
    original = broker.link.async_close

    async def slow_close(panel_id):
        await asyncio.sleep(widen)
        await original(panel_id)

    broker.link.async_close = slow_close
    will = (f"disp/{IDENT}/up/status", b"offline", 1)
    _r1, first = await sign_in(broker, will=will)
    hello = bytearray(connect(IDENT, ACCOUNT, broker.secret, will=will))
    hello[(3 if hello[1] & 0x80 else 2) + 7] |= 0x20  # a retained will, as the firmware's status will is
    hello = bytes(hello)
    pairs = [await asyncio.open_connection("127.0.0.1", broker.port) for _ in range(2)]
    for _reader, writer in pairs:
        writer.write(hello)
    await asyncio.sleep(0.3)
    live_port = broker.link.live[IDENT].connection.writer.get_extra_info("peername")[1]
    orphan = next((r, w) for r, w in pairs if w.get_extra_info("sockname")[1] != live_port)
    orphan_open = not (await read_all(orphan[0], 0.3)).endswith(b"<end>")  # no end: the server kept it
    broker.heard.clear()
    orphan[1].transport.abort()
    await asyncio.sleep(0.3)
    stale = any(t == f"disp/{IDENT}/up/status" and m == b"offline" for t, m, _r in broker.heard)
    stale_kept = broker.link.retained.get(f"disp/{IDENT}/up/status", (b"",))[0] == b"offline"
    still_live = IDENT in broker.link.live
    for _r, w in pairs:
        w.transport.abort()
    first.transport.abort()
    assert not orphan_open and not (stale and still_live), (
        f"orphan kept open: {orphan_open}; its will heard while {IDENT} is live: {stale and still_live},"
        f" retained 'offline' left: {stale_kept}"
    )


async def test_new_4_concurrent_upgrades_from_one_address_keep_the_two_waiting_cap(hass, link):
    """handle() counts waiting sockets before `await ws.prepare`; _login appends after: N parallel upgrades all pass."""
    seen = []

    async def watch():
        while True:
            seen.append(len(link.link.waiting))
            await asyncio.sleep(0)

    watcher = asyncio.get_running_loop().create_task(watch())
    socks = await asyncio.gather(*(ws(link) for _ in range(12)), return_exceptions=True)
    await asyncio.sleep(0.1)
    watcher.cancel()
    accepted = [s for s in socks if not isinstance(s, BaseException)]
    for sock in accepted:
        await sock.close()
    assert len(accepted) <= wslink_broker.MAX_WAITING_PER_ADDRESS, (
        f"{len(accepted)} of 12 upgrades from one address accepted, waiting reached {max(seen)}"
    )


async def test_new_5_a_socket_pushed_out_of_the_waiting_line_is_not_struck(hass, broker):
    """Eviction aborts the oldest waiter and _serve counts that as its failed login: others can get a panel shut."""
    victim = "127.0.0.50"
    attacker = iter(f"127.0.{block}.{host}" for block in range(1, 9) for host in range(2, 250))
    for _ in range(wslink_broker.BAD_LOGINS):
        _vr, vw = await asyncio.open_connection("127.0.0.1", broker.port, local_addr=(victim, 0))
        await until(lambda: any(c.address == victim for c in broker.link.waiting))
        crowd = []
        for _ in range(wslink_broker.MAX_WAITING):
            address = next(attacker)
            crowd.append((await asyncio.open_connection("127.0.0.1", broker.port, local_addr=(address, 0)))[1])
        await until(lambda: not any(c.address == victim for c in broker.link.waiting))
        vw.transport.abort()
        for writer in crowd:
            writer.transport.abort()
        await until(lambda: not broker.link.waiting)
    reader, writer = await asyncio.open_connection("127.0.0.1", broker.port, local_addr=(victim, 0))
    writer.write(connect(IDENT, ACCOUNT, broker.secret))
    answer = await read_all(reader, 1.0)
    assert answer.startswith(CONNACK_OK), (
        f"the victim's right secret got {answer!r}; shut: {victim in broker.link.shut}"
    )


async def test_new_6_a_will_topic_with_a_wildcard_is_refused(hass, broker):
    """A PUBLISH topic with + or # is refused (codec.read); a will topic is only prefix-checked."""
    hello = bytearray(connect(IDENT, ACCOUNT, broker.secret, will=(f"disp/{IDENT}/up/#", b"x", 1)))
    hello[(3 if hello[1] & 0x80 else 2) + 7] |= 0x20  # the will's retain flag
    reader, writer = await asyncio.open_connection("127.0.0.1", broker.port)
    writer.write(bytes(hello))
    assert await asyncio.wait_for(reader.readexactly(4), 5) == CONNACK_REFUSED
    writer.transport.abort()
    assert f"disp/{IDENT}/up/#" not in broker.link.retained


async def test_new_7_strikes_from_257_other_addresses_never_unshut_an_address(hass, broker):
    """The shut table drops its oldest entry past MAX_ADDRESSES: an attacker's own shut is undone by more addresses."""
    for _ in range(wslink_broker.BAD_LOGINS):
        broker.link._strike("10.0.0.1")
    assert broker.link._shut("10.0.0.1")
    for n in range(wslink_broker.MAX_ADDRESSES + 1):
        for _ in range(wslink_broker.BAD_LOGINS):
            broker.link._strike(f"10.1.{n // 250}.{n % 250}")
    assert broker.link._shut("10.0.0.1"), "the shut address was forgotten"


def test_new_8_private_store_files_are_owner_only_on_disk(tmp_path):
    """What Store(private=True) writes, on a real disk, also over an older 0644 file."""
    path = tmp_path / "lumilang.wslink"
    path.write_text("{}")
    os.chmod(path, 0o644)
    save_json(str(path), {"x": 1}, private=True)
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    fresh = tmp_path / "lumilang.wslink_retained"
    save_json(str(fresh), {"x": 1}, private=True)
    assert stat.S_IMODE(os.stat(fresh).st_mode) == 0o600


async def test_new_9_a_flood_of_large_retained_publishes_holds_the_loop_briefly(hass, broker):
    """Level only: loop lag while one panel sends 400 retained publishes of 64 KiB at its cap."""
    reader, writer = await sign_in(broker)
    big = b"y" * 60000
    async with LoopLag() as lag:
        start = time.perf_counter()
        for n in range(400):
            writer.write(publish(f"disp/{IDENT}/up/t{n % 40}", big, retain=True))
        await read_all(reader, 3.0)
    logging.getLogger(__name__).warning(
        "400 x 60 KB retained publishes: loop held at most %.1f ms of CPU (%.1f ms of wall clock), %.1f s",
        lag.worst_cpu * 1e3,
        lag.worst * 1e3,
        time.perf_counter() - start,
    )


async def test_new_3b_revoking_after_a_login_race_silences_every_connection(hass, broker):
    """A stolen login raced twice keeps a session outside link.live: async_revoke closes only live[id]."""
    from custom_components.lumilang import wslink

    _r1, first = await sign_in(broker)
    hello = connect(IDENT, ACCOUNT, broker.secret)
    pairs = [await asyncio.open_connection("127.0.0.1", broker.port) for _ in range(2)]
    for _reader, writer in pairs:
        writer.write(hello)
    answers = [await read_all(r, 0.5) for r, _w in pairs]  # the later login wins; the earlier may be cut first
    assert any(answer.startswith(CONNACK_OK) for answer in answers)
    await asyncio.sleep(0.2)
    await wslink.async_revoke(hass, ACCOUNT)
    await asyncio.sleep(0.2)
    broker.heard.clear()
    for _r, w in pairs:
        if not w.is_closing():
            w.write(publish(f"disp/{IDENT}/up/after-revoke", b"still here"))
    await asyncio.sleep(0.3)
    heard = [t for t, _m, _r in broker.heard if t.endswith("after-revoke")]
    for _r, w in pairs:
        w.transport.abort()
    first.transport.abort()
    assert heard == [], f"after revocation HA still heard {heard} from the revoked login"
