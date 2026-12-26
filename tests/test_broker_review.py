"""The independent review of Home Assistant's panel broker (2026-12-23): each finding, as the attack it described.

Numbers in the names are the review's. Every test fails on the broker the review read (the vendored amqtt behind our
door) and passes on ours; the event-loop stalls are measured, not assumed.
"""  # @req HA-62

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import sys
import time
from unittest.mock import patch

from homeassistant.helpers.storage import Store

from custom_components.lumilang import wslink, wslink_broker
from custom_components.lumilang.install import INSTALLS, Reservation, claim_hash

from .conftest import ANNOUNCE
from .test_local_broker import ACCOUNT, IDENT
from .wslink_wire import CONNACK_OK, DISCONNECT, WireStream, _packet, _s, connect, dial, publish, subscribe, until

OTHER, OTHER_ID = "dfp_aaaaaaaaaaaaaaaa", "fedcba9876543210fedcba9876543210"
PINGREQ = b"\xc0\x00"


async def sign_in(broker, panel_id=IDENT, account=ACCOUNT, secret=None, **kw) -> WireStream:
    stream = await dial(broker)
    stream.write(connect(panel_id, account, secret or broker.secret, **kw))
    assert await asyncio.wait_for(stream.readexactly(4), 5) == CONNACK_OK
    return stream


async def read_all(stream, within=0.5) -> bytes:
    """What arrives before the connection ends or `within` passes; b"<end>" marks an end."""
    out = b""
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(within):
            try:
                while chunk := await stream.read(65536):
                    out += chunk
            except ConnectionError:
                pass  # an abort with unread bytes arrives as a reset
            out += b"<end>"
    return out


#: LoopLag.worst_work for each flooding panel. A packet now arrives as a WebSocket frame, which aiohttp unmasks and
#: frames in Python, where the raw stream handed the bytes over: the flood reached 590, 2,129, 8,407, 19,126 and
#: 41,737 calls and loop passes at 1, 2, 5, 10 and 20 panels (one lab pod, HA 2026.2.3), so about 2,090 a panel at
#: 20 against the 490 the stream took. 2,600 keeps that margin and still catches work that grows with the packet.
FLOOD_WORK = 2600
#: The same for each filter of one SUBSCRIBE: reading one takes 7, so any further step per filter is over.
FILTER_WORK = 8
#: Seconds. One long call into C, a blocking read and a sleep count as no work: only this sees them.
STALL = 1.0
WORK_TOOL = 3  # sys.monitoring's first id without a purpose of its own
WORK_EVENTS = (sys.monitoring.events.PY_START, sys.monitoring.events.PY_RESUME, sys.monitoring.events.JUMP)


class LoopLag:
    """What held the event loop: `worst_work`, the most work in one pass of it, and `worst`, in seconds.

    Work is a count, which a slower or busier machine hardly changes: every Python function entered or resumed and
    every turn of a Python loop, outside the tests' own files (lumilang-homeassistant#23).
    """

    def __init__(self) -> None:
        self.worst = 0.0
        self.work = self.worst_work = 0

    def _count(self, code, *_where) -> object:
        if "/tests/" in code.co_filename:
            return sys.monitoring.DISABLE
        self.work += 1
        self.worst_work = max(self.worst_work, self.work)
        return None

    async def __aenter__(self) -> LoopLag:
        async def tick() -> None:
            while True:
                start = time.perf_counter()
                await asyncio.sleep(0.001)
                self.worst = max(self.worst, time.perf_counter() - start - 0.001)

        # Home Assistant 2026.9's test harness runs the loop in debug mode, a real one does not.
        self.loop = asyncio.get_running_loop()
        self.debug = self.loop.get_debug()
        self.loop.set_debug(False)
        one_pass = self.loop._run_once

        def counted_pass() -> None:
            self.work = 0
            one_pass()

        self.loop._run_once = counted_pass
        sys.monitoring.use_tool_id(WORK_TOOL, "loop work")
        for event in WORK_EVENTS:
            sys.monitoring.register_callback(WORK_TOOL, event, self._count)
        sys.monitoring.set_events(WORK_TOOL, sum(WORK_EVENTS))
        self.task = self.loop.create_task(tick())
        return self

    async def __aexit__(self, *_exc) -> None:
        self.task.cancel()
        sys.monitoring.set_events(WORK_TOOL, 0)
        for event in WORK_EVENTS:
            sys.monitoring.register_callback(WORK_TOOL, event, None)
        sys.monitoring.free_tool_id(WORK_TOOL)
        del self.loop._run_once
        self.loop.set_debug(self.debug)


async def test_1_a_panel_never_receives_another_panels_retained_screen(hass, broker):
    second = await broker.secrets.async_mint(OTHER)
    await broker.link.async_publish(f"disp/{IDENT}/dn/lumilang/doc", b"SCREEN-OF-A", True, 1)
    first = await sign_in(broker)
    first.write(subscribe(f"disp/{IDENT}/dn/#", 1))
    await asyncio.sleep(0.2)
    for a_filter in (None, f"disp/{OTHER_ID}/dn/#"):
        stream = await sign_in(broker, OTHER_ID, OTHER, second)
        if a_filter:
            stream.write(subscribe(a_filter, 1))
        assert b"SCREEN-OF-A" not in await read_all(stream, 0.4)
        stream.write(DISCONNECT)
        await stream.close()
    await first.abort()


async def test_2_a_packet_whose_length_disagrees_with_its_type_ends_the_connection(hass, broker):
    hidden = publish(f"disp/{IDENT}/up/x", b"y" * 100)
    for bad in (
        _packet(0xC0, hidden),  # a PINGREQ with a body that holds a PUBLISH
        _packet(0x40, b"\x00\x01\x00"),  # a PUBACK one byte long
        publish(f"disp/{IDENT}/up/+", b"x"),  # a wildcard in a published topic
        _packet(0x62, b"\x00\x01"),  # PUBREL: QoS 2 is not served
        _packet(0x80, b"\x00\x01" + _s(f"disp/{IDENT}/dn/#") + b"\x00"),  # SUBSCRIBE without its reserved flag
    ):
        broker.heard.clear()
        stream = await sign_in(broker)
        stream.write(bad)
        assert (await read_all(stream)).endswith(b"<end>")
        assert broker.heard == []


async def _ping_flood(broker, keys: list[str]) -> tuple[list[bytes], float]:
    """What each flooding panel heard, and the seconds from the first login to the last end."""
    start = time.monotonic()
    connections = [await sign_in(broker, f"{n:032x}", f"dfp_{n:016x}", key) for n, key in enumerate(keys)]
    for connection in connections:
        connection.write(PINGREQ * 32768)  # 64 KiB of the smallest packet there is
    answers = [await read_all(connection, 2.0) for connection in connections]
    return answers, time.monotonic() - start


async def test_3_a_burst_of_small_packets_is_cut_off_and_never_holds_the_loop(hass, broker):
    keys = [await broker.secrets.async_mint(f"dfp_{n:016x}") for n in range(20)]
    for count in (1, 20):
        async with LoopLag() as lag:
            answers, seconds = await _ping_flood(broker, keys[:count])
        assert all(answer.endswith(b"<end>") for answer in answers)
        answered = max(len(answer) - len(b"<end>") for answer in answers) // 2  # PINGRESPs, out of 32768 sent
        assert answered <= wslink_broker.PACKET_BURST + wslink_broker.PACKET_RATE * seconds  # the burst and its refill
        logging.getLogger(__name__).warning(
            "%s flooding panels: at most %s calls and loop passes in one pass of the loop (%.1f ms of wall clock), "
            "at most %s PINGREQs answered",
            count,
            lag.worst_work,
            lag.worst * 1e3,
            answered,
        )
        assert 0 < lag.worst_work < FLOOD_WORK * count, f"{count} connections: {lag.worst_work} calls and loop passes"
        assert lag.worst < STALL, f"{count} connections stalled the loop {lag.worst * 1e3:.0f} ms"
        await until(lambda: not broker.link.live)


async def test_5_a_panel_that_stops_reading_is_cut_off_and_its_removal_does_not_hang(hass, broker):
    stream = await sign_in(broker)
    stream.write(subscribe(f"disp/{IDENT}/dn/#", 1))
    await asyncio.sleep(0.2)
    for n in range(200):  # 200 x 32 KiB, never read
        await broker.link.async_publish(f"disp/{IDENT}/dn/x{n % 4}", b"z" * 32768, False, 1)
    await until(lambda: not broker.link.live, within=wslink_broker.WRITE_WITHIN + 5)
    start = time.monotonic()
    await wslink.async_revoke(hass, ACCOUNT)
    assert time.monotonic() - start < 1
    await stream.abort()


async def test_6_a_silent_panel_is_let_go_after_its_keepalive(hass, broker):
    stream = await sign_in(broker, keepalive=1)
    stream.write(b"\x30\x40ab")  # half a packet, then nothing
    start = time.monotonic()
    assert (await read_all(stream, 4)).endswith(b"<end>")
    assert time.monotonic() - start < 2.5


async def test_7_nothing_is_queued_for_a_panel_that_is_away(hass, broker):
    stream = await sign_in(broker, clean=False)
    stream.write(subscribe(f"disp/{IDENT}/dn/#", 1) + DISCONNECT)
    await until(lambda: not broker.link.live)
    for n in range(50):
        await broker.link.async_publish(f"disp/{IDENT}/dn/live", f"{n}".encode(), False, 1)
    stream = await sign_in(broker, clean=False)
    assert await read_all(stream, 0.4) == b""  # a session is never kept: nothing waits for it
    stream.write(DISCONNECT)


async def test_8_logins_succeed_while_another_panel_subscribes_in_a_loop(hass, broker):
    second = await broker.secrets.async_mint(OTHER)
    other = await sign_in(broker, OTHER_ID, OTHER, second)
    stop = False

    async def churn() -> None:
        while not stop:
            topic = f"disp/{OTHER_ID}/dn/x"
            other.write(subscribe(topic, 1) + _packet(0xA2, b"\x00\x02" + _s(topic)))
            await asyncio.sleep(0.02)

    task = asyncio.get_running_loop().create_task(churn())
    for _ in range(20):
        stream = await sign_in(broker)
        stream.write(DISCONNECT)
    stop = True
    await task
    await other.abort()


async def test_9_a_panel_holds_a_bounded_number_of_subscriptions(hass, broker):
    stream = await sign_in(broker)
    for n in range(wslink_broker.MAX_SUBSCRIPTIONS + 1):
        stream.write(subscribe(f"disp/{IDENT}/dn/f{n}", 1, pid=n + 1))
    assert (await read_all(stream)).endswith(b"<end>")


async def test_10_a_retained_will_counts_against_the_panels_retained_limit(hass, broker):
    for n in range(wslink_broker.MAX_RETAINED):
        broker.link._retain_up(IDENT, f"disp/{IDENT}/up/t{n}", b"x", 1)
    stream = await sign_in(broker, will=(f"disp/{IDENT}/up/status", b"offline", 1))
    await stream.abort()
    await until(lambda: not broker.link.live)
    assert f"disp/{IDENT}/up/status" not in broker.link.retained


async def test_11_and_12_a_claim_needs_the_login_it_names_and_unknown_accounts_cost_nothing(hass, broker):
    installs = hass.data[INSTALLS]
    for n in range(200):
        hello = {**ANNOUNCE, "id": IDENT, "account": f"dfp_{n:016x}", "claim": "c" * 22}
        assert not await installs.async_claim(IDENT, json.dumps(hello))
    assert installs._claim_locks == {}
    stream = await sign_in(broker)  # IDENT is now ACCOUNT's
    stream.write(DISCONNECT)
    hello = {**ANNOUNCE, "id": OTHER_ID, "account": ACCOUNT, "claim": "c" * 22}
    link = Reservation(ACCOUNT, "Hall panel", None, None, None, time.time(), claim_hash("c" * 22), builtin=True)
    with patch.dict(installs.reserved, {ACCOUNT: link}):
        assert not await installs.async_claim(OTHER_ID, json.dumps(hello))  # another panel naming ACCOUNT


async def test_13_a_flood_of_acknowledgements_writes_no_warnings(hass, broker, caplog):
    stream = await sign_in(broker)
    stream.write(_packet(0x40, b"\x00\x07") * 300)
    await asyncio.sleep(0.3)
    stream.write(DISCONNECT)
    assert [r for r in caplog.records if r.levelno >= logging.WARNING and "lumilang" in r.name] == []


async def test_14_the_stores_are_private_and_hold_only_what_home_assistant_sent(hass, broker):
    stores = [broker.link._store, broker.secrets._store, hass.data[INSTALLS]._store]
    assert all(isinstance(store, Store) and store._private for store in stores)
    await broker.link.async_publish(f"disp/{IDENT}/dn/doc", b"screen", True, 1)
    broker.link._retain_up(IDENT, f"disp/{IDENT}/up/dn/x", b"panel's own", 1)
    assert list(broker.link._dn()["dn"]) == [f"disp/{IDENT}/dn/doc"]
    broker.link.forget(IDENT)
    assert broker.link._dn() == {"dn": {}}


async def test_15_a_dollar_topic_ends_the_connection_and_leaves_nothing_live(hass, broker):
    stream = await sign_in(broker)
    stream.write(publish("$SYS/x", b"x"))
    assert (await read_all(stream)).endswith(b"<end>")
    await until(lambda: not broker.link.live)


async def test_a_new_login_cuts_off_a_stalled_old_one_and_its_will_is_not_sent(hass, broker):
    old = await sign_in(broker, will=(f"disp/{IDENT}/up/status", b"offline", 1))
    old.transport().pause_reading()  # the old connection stalls
    broker.heard.clear()
    start = time.monotonic()
    stream = await sign_in(broker)
    assert time.monotonic() - start < 1
    await asyncio.sleep(0.3)
    assert (f"disp/{IDENT}/up/status", b"offline", True) not in broker.heard
    stream.write(DISCONNECT)
    await old.abort()
