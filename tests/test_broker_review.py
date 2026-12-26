"""The independent review of Home Assistant's panel broker (2026-12-23): each finding, as the attack it described.

Numbers in the names are the review's. Every test fails on the broker the review read (the vendored amqtt behind our
door) and passes on ours; the event-loop stalls are measured, not assumed.
"""  # @req HA-62

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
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


#: The CPU one turn of the event loop may hold it for. A finding of the review is work that grows with the packet
#: (_subscribe was O(n^2) in its filters), and CPU is what that work costs; the tests below print the figure they
#: reached, so a miss says at once what to set it to. 20 ms sat inside the runner's own noise: the flood of 20
#: panels held the loop at most 13.3 ms on main and 12.3 ms here (worst of three runs each, one lab pod, HA
#: 2026.2.3), and 20.6 ms on a loaded CI runner. 30 ms clears that and still catches work that grows with the
#: packet, which costs hundreds of ms.
HELD_CPU = 0.030
#: A hold that burns no CPU -- a blocking read, a sleep, a lock on the loop thread -- shows only in wall time, and on a
#: shared runner wall time is mostly the runner's own descheduling: the gate before this read 50.1, 63 and 217 ms on
#: three heads that touch no Python. A second is far above that and still catches a true stall, at the price of no
#: longer catching a no-CPU hold under it, which is the one thing this change loosens.
STALL = 1.0


class LoopLag:
    """How long the event loop was held, measured two ways around a 1 ms timer.

    `worst` is the timer's wall-clock lateness, which follows the runner: on a shared runner the operating system
    descheduling this process stretches it with no broker involved, and the same assertion has read 50.1, 63 and 217 ms
    on three heads that touch no Python at all (lumilang-homeassistant#23). So what the tests assert is `worst_cpu`,
    the CPU the loop's own thread burnt between two turns: the work one callback did, which is what the review's
    findings describe. In this shape, with a loop held by a known amount of integer work, 12 busy workers beside it on
    a 16-CPU host moved the wall figure from 23-25 ms to 41-92 ms and the CPU figure from 24-26 ms to 28-29 ms, while
    four times the work moved the CPU figure to 110 ms: it follows the work and not the machine's load. `worst` is
    kept, logged, and held to STALL, so a hold that burns no CPU is still caught.
    """

    def __init__(self) -> None:
        self.worst = 0.0
        self.worst_cpu = 0.0

    async def __aenter__(self) -> LoopLag:
        async def tick() -> None:
            while True:
                start, cpu = time.perf_counter(), time.thread_time()
                await asyncio.sleep(0.001)
                self.worst = max(self.worst, time.perf_counter() - start - 0.001)
                self.worst_cpu = max(self.worst_cpu, time.thread_time() - cpu)

        # Home Assistant 2026.9's test harness runs the loop in debug mode, a real one does not.
        self.loop = asyncio.get_running_loop()
        self.debug = self.loop.get_debug()
        self.loop.set_debug(False)
        self.task = self.loop.create_task(tick())
        return self

    async def __aexit__(self, *_exc) -> None:
        self.task.cancel()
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
            "%s flooding panels: loop held at most %.1f ms of CPU (%.1f ms of wall clock), "
            "at most %s PINGREQs answered",
            count,
            lag.worst_cpu * 1e3,
            lag.worst * 1e3,
            answered,
        )
        assert lag.worst_cpu < HELD_CPU, f"{count} connections held the loop {lag.worst_cpu * 1e3:.0f} ms of CPU"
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
