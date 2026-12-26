"""The broker panels sign in to inside Home Assistant (HA-62, HA-105): MQTT 3.1.1 over a WebSocket, which opens no
port of its own. An installation updated from a version that listened on a LAN port keeps that port for the panels
that were on it, and for nothing else, until each has moved to the WebSocket (HA-108).

A panel reads only `disp/<its id>/dn/#` and writes only `disp/<its id>/up/#`, so nothing is ever routed from one
panel to another: Home Assistant's publishes go to the one panel they name, and a panel's go to Home Assistant's
listeners. Every connection is one task that reads, checks and handles one packet at a time, with a bound on
everything it can make Home Assistant hold (bytes, packets per second, subscriptions, retained topics, queued output).
Every message it hands on, from a panel or from Home Assistant, leaves through `Link.inbound` alone, so the route
behind it (this broker, or the relay to the configured one) changes nothing a listener can see.

A panel signs in as `guest`, with no password, for GUEST_FOR s (SEC-36): with an id no login or panel holds, to join
(publish its live `up/announce` and `up/adopt`, read its `dn/adopt`); with the id of a panel that joined on the LAN and
is not signed in, to have the server prove its pairing key (publish `up/verify`, read `dn/verify`). Nothing else.
"""  # @req HA-62 @req HA-105 @req HA-108 @req SEC-36

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
import contextlib
from http import HTTPStatus
import logging
import re
import time
from typing import Any

from aiohttp import WSMsgType, web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from . import mqtt_codec as codec
from .const import DOMAIN, TOPIC_ROOT
from .wslink import PATH, Secrets

_LOGGER = logging.getLogger(__name__)
MAX_PACKET = 64 * 1024  # bytes of one packet, either way; a longer one from a panel ends its connection
MAX_LIVE = 64  # panels connected at once; the next gets "server unavailable"
MAX_RETAINED = 32  # retained up/ topics one panel may hold; a further one is passed on live only, and logged
MAX_RETAINED_BYTES = 256 * 1024  # bytes of those
MAX_QUEUED = 256 * 1024  # bytes waiting to reach one panel; a panel that falls this far behind is disconnected
MAX_SUBSCRIPTIONS = 16  # filters one connection holds; a SUBSCRIBE past them ends it
WRITE_WITHIN = 10.0  # s one write to a panel may take before its connection is aborted
CONNECT_MAX = 1024  # bytes of the first packet; a panel's CONNECT with its will is about 200
CONNECT_WITHIN = 5.0  # s for it to arrive whole
KEEPALIVE_MAX = 300  # s of silence allowed when a panel asks for none (0) or for more
PACKET_RATE = 100.0  # packets a second one connection may send on average...
PACKET_BURST = 400.0  # ...and at once; past that the connection ends
MAX_WAITING = 8  # sockets that have not yet sent a whole CONNECT; a ninth pushes out the oldest
MAX_WAITING_PER_ADDRESS = 2
BAD_LOGINS = 5  # refused or silent CONNECTs from one address within BAD_WINDOW s shut it for SHUT_FOR s
BAD_WINDOW = 60.0
SHUT_FOR = 600.0
MAX_ADDRESSES = 256  # addresses remembered; the oldest go first
SUBPROTOCOL = "mqtt"
CLIENT_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")  # a panel's topic id: one topic level, never a wildcard
DN_TOPIC = re.compile(rf"{TOPIC_ROOT}/[A-Za-z0-9_-]{{1,64}}/dn/.+")
SAVE_AFTER = 5.0  # s between a retained dn/ change and its write
GUEST = "guest"  # the username of a panel joining with a code (SEC-36); it brings no password
JOIN, VERIFY = "join", "verify"  # what a guest came for; each has the topics it may publish and the one it may read
GUEST_TOPICS = {JOIN: (("up/announce", "up/adopt"), "dn/adopt"), VERIFY: (("up/verify",), "dn/verify")}
MAX_GUESTS = 4
MAX_GUESTS_PER_ADDRESS = 2
GUEST_FOR = 600.0  # s a guest stays signed in, busy or not


class Ended(Exception):
    """The connection ends here; the reason is logged once."""


class Misuse(Ended):
    """A packet outside what the login allows: a guest's counts as a refused login (`Link._strike`)."""


class Connection:
    """One connection: bytes in, bytes out through a bounded queue, and an abort that never waits."""

    def __init__(self, address: str, abort: Callable[[], None]) -> None:
        self.address, self._abort = address, abort
        self.buffer = bytearray()
        self.queue: deque[bytes] = deque()
        self.queued = 0
        self.wake = asyncio.Event()
        self.emptied = asyncio.Event()
        self.closed = False
        self.pushed_out = False  # aborted by the door to make room, not for anything it did
        self.sender: asyncio.Task[None] | None = None
        self.local = ""  # host:port the panel dialed (endpoint), which a pairing proof names
        self.tcp = False  # the old LAN port, kept for the panels that have not moved to the WebSocket

    async def receive(self) -> bytes | None:
        raise NotImplementedError

    async def transmit(self, data: bytes) -> None:
        raise NotImplementedError

    def send(self, data: bytes) -> None:
        if self.closed:
            return
        if self.queued + len(data) > MAX_QUEUED:
            _LOGGER.warning("local broker: %s is %s B behind; disconnected", self.address, MAX_QUEUED)
            self.abort()
            return
        self.queue.append(data)
        self.queued += len(data)
        self.wake.set()

    async def _send_loop(self) -> None:
        while not self.closed:
            await self.wake.wait()
            self.wake.clear()
            while self.queue and not self.closed:
                data = self.queue.popleft()
                self.queued -= len(data)
                try:
                    async with asyncio.timeout(WRITE_WITHIN):
                        await self.transmit(data)
                except (TimeoutError, ConnectionError, OSError, RuntimeError):
                    self.abort()  # a panel that stopped reading, or a socket already gone
            self.emptied.set()

    def start_sending(self, hass: HomeAssistant) -> None:
        self.sender = hass.async_create_background_task(self._send_loop(), "lumilang broker send")

    async def flush(self) -> None:
        """Wait, briefly, for what is queued to leave (a refusal's CONNACK)."""
        self.emptied.clear()
        if self.queue and not self.closed:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(1.0):
                    await self.emptied.wait()

    def abort(self) -> None:
        if not self.closed:
            self.closed = True
            self.queue.clear()
            self.wake.set()
            self._abort()

    async def packet(self, limit: int, within: float | None) -> bytes:
        """The next whole packet, checked against `limit`; Ended at the socket's end, a bad header or silence."""
        deadline = None if within is None else asyncio.get_running_loop().time() + within
        while True:
            try:
                sizes = codec.frame(self.buffer, limit)
            except ValueError as err:
                raise Ended(str(err)) from None
            if sizes is not None and len(self.buffer) >= sizes[1]:  # a packet already read costs no timer
                out = bytes(self.buffer[: sizes[1]])
                del self.buffer[: sizes[1]]
                return out
            try:
                async with asyncio.timeout_at(deadline):
                    data = await self.receive()
            except TimeoutError:
                raise Ended("silent too long") from None
            if not data:
                raise Ended("closed by the panel")
            self.buffer += data


def endpoint(sockname: Any) -> str:
    """`host:port` of this end of a socket, as a panel dialed it; an IPv6 host in brackets."""
    if not sockname:
        return ""
    host, port = str(sockname[0]), sockname[1]
    return f"[{host}]:{port}" if ":" in host else f"{host}:{port}"


class TcpConnection(Connection):
    """A panel on the port an older version listened on, kept open for the panels that were on it alone."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter, address: str) -> None:
        super().__init__(address, writer.transport.abort)
        self.reader, self.writer = reader, writer
        self.tcp = True
        self.local = endpoint(writer.get_extra_info("sockname"))

    async def receive(self) -> bytes | None:
        try:
            return await self.reader.read(4096)
        except (ConnectionError, OSError):
            return None

    async def transmit(self, data: bytes) -> None:
        self.writer.write(data)
        await self.writer.drain()


class WsConnection(Connection):
    def __init__(self, ws: web.WebSocketResponse, transport: Any, address: str) -> None:
        super().__init__(address, transport.abort if transport else lambda: None)
        self.ws = ws
        self.local = endpoint(transport.get_extra_info("sockname") if transport else None)

    async def receive(self) -> bytes | None:
        msg = await self.ws.receive()
        return msg.data if msg.type == WSMsgType.BINARY else None  # close, error or a text frame: the end

    async def transmit(self, data: bytes) -> None:
        await self.ws.send_bytes(data)


def _panel_sent(topic: str) -> bool:
    """A panel's own message, where a second hand-on would be a doubled tap; Home Assistant's `dn/` is not one: it
    hears those back to learn what the broker kept."""
    parts = topic.split("/")
    return len(parts) > 3 and parts[0] == TOPIC_ROOT and parts[2] == "up"


def topic_id(login: codec.Connect) -> str:
    """The id a panel's topics carry: its client id, or the id its will names when the client id only adds a
    `-suffix` to it (the phone app signs in as `<id>-android`, so it never replaces a board's own session)."""
    if login.will:
        parts = login.will[0].split("/")
        if len(parts) > 3 and parts[0] == TOPIC_ROOT and login.client_id.startswith(parts[1] + "-"):
            return parts[1]
    return login.client_id


class Panel:
    """A signed-in panel: its id, its subscriptions and its will."""

    def __init__(self, link: Link, connection: Connection, login: codec.Connect, guest: str | None) -> None:
        self.link, self.connection, self.guest = link, connection, guest
        self.id = login.client_id if guest else topic_id(login)  # a guest's will is dropped: it names no other id
        self.will = None if guest else login.will  # a guest leaves nothing behind
        self.ends = asyncio.get_running_loop().time() + GUEST_FOR if guest else None
        self.keepalive = min(login.keepalive or KEEPALIVE_MAX, KEEPALIVE_MAX) * 1.5
        self.filters: list[tuple[str, int]] = []
        self.clean = False  # a DISCONNECT came, or a newer login replaced it: no will
        self.done = asyncio.Event()
        self.next_id = 0
        self.tokens, self.counted = PACKET_BURST, time.monotonic()

    def deliver(self, topic: str, payload: bytes, qos: int, retain: bool) -> None:
        granted = max(
            (min(qos, wanted) for a_filter, wanted in self.filters if codec.matches(a_filter, topic)), default=-1
        )
        if granted < 0:
            return
        if granted:
            self.next_id = self.next_id % 0xFFFF + 1
        self.connection.send(codec.publish(topic, payload, granted, retain, self.next_id))

    def _count(self) -> None:
        now = time.monotonic()
        self.tokens = min(PACKET_BURST, self.tokens + (now - self.counted) * PACKET_RATE) - 1
        self.counted = now
        if self.tokens < 0:
            raise Ended(f"over {PACKET_RATE:.0f} packets a second")

    async def run(self) -> None:
        own = f"{TOPIC_ROOT}/{self.id}/"
        handled = 0
        while True:
            within = self.keepalive
            if self.ends is not None:  # past it, the read times out at once
                within = min(within, self.ends - asyncio.get_running_loop().time())
            data = await self.connection.packet(MAX_PACKET, within)
            self._count()
            handled += 1
            if not handled % 8:
                await asyncio.sleep(0)  # packets already in the buffer never hold the loop for long
            try:
                packet = codec.read(data)
            except ValueError as err:
                raise Ended(f"bad packet: {err}") from None
            if packet.kind == codec.PUBLISH:
                if not self._may_publish(packet, own):
                    raise Misuse(f"publish outside what it may write: {packet.topic}")
                self.link.panel_published(self, packet)
                if packet.qos:
                    self.connection.send(codec.puback(packet.packet_id))
            elif packet.kind == codec.SUBSCRIBE:
                self._subscribe(packet, own)
            elif packet.kind == codec.UNSUBSCRIBE:
                gone = {a_filter for a_filter, _qos in packet.filters or []}
                self.filters = [kept for kept in self.filters if kept[0] not in gone]
                self.connection.send(codec.unsuback(packet.packet_id))
            elif packet.kind == codec.PINGREQ:
                self.connection.send(codec.PINGRESP_BYTES)
            elif packet.kind == codec.DISCONNECT:
                self.clean = True
                return
            # PUBACK: nothing is resent, so nothing waits for it

    def _may_publish(self, packet: codec.Packet, own: str) -> bool:
        if self.guest:
            return not packet.retain and packet.topic in {own + leaf for leaf in GUEST_TOPICS[self.guest][0]}
        return packet.topic.startswith(own + "up/")

    def _may_read(self, a_filter: str, own: str) -> bool:
        return a_filter == own + GUEST_TOPICS[self.guest][1] if self.guest else a_filter.startswith(own + "dn/")

    def _subscribe(self, packet: codec.Packet, own: str) -> None:
        wanted = packet.filters or []
        if len(wanted) > MAX_SUBSCRIPTIONS:  # checked before any work, so one packet cannot hold the loop
            raise Ended(f"over {MAX_SUBSCRIPTIONS} subscriptions")
        if any(not self._may_read(a_filter, own) or qos > 1 for a_filter, qos in wanted):
            raise Misuse("subscribe outside what it may read, or at QoS 2")
        merged = dict(self.filters)
        for a_filter, qos in wanted:
            merged.pop(a_filter, None)
            merged[a_filter] = qos
        if len(merged) > MAX_SUBSCRIPTIONS:
            raise Ended(f"over {MAX_SUBSCRIPTIONS} subscriptions")
        self.filters = list(merged.items())
        self.connection.send(codec.suback(packet.packet_id, [min(qos, 1) for _a_filter, qos in wanted]))
        for topic, (payload, qos) in list(self.link.retained.items()):
            if any(codec.matches(a_filter, topic) for a_filter, _qos in wanted):
                self.deliver(topic, payload, qos, True)


class Link:
    """The broker: the live panels by id, the retained messages, and Home Assistant's listeners."""

    def __init__(self, hass: HomeAssistant, secrets: Secrets) -> None:
        self.hass = hass
        self.secrets = secrets
        self.live: dict[str, Panel] = {}
        self.listeners: list[Callable[[str, bytes, bool], None]] = []
        self.back: list[Callable[[], None]] = []  # called when the broker behind the link is reachable again
        self.retained: dict[str, tuple[bytes, int]] = {}
        self.waiting: deque[Connection] = deque()
        self.bad: dict[str, list[float]] = {}  # address to the times of its recent refused or silent CONNECTs
        self.shut: dict[str, float] = {}  # address to the time it may connect again
        self.over_retained: set[str] = set()  # panels already warned of their retained limit
        self.refused: set[tuple[str, str]] = set()  # logins already warned of why they were refused
        self.now: Callable[[], float] = time.monotonic
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.wslink_retained", private=True)
        self.broker_relay: Any = None  # wslink_relay.Relay: the configured broker, when there is one
        self._tcp: asyncio.Server | None = None  # the old LAN port, only while panels are still on it
        self.tcp_port = 0
        self.moving: set[str] = set()  # the panels the old port is still kept for (HA-108)
        self.moved: Callable[[str], None] | None = None  # one of them signed in over the WebSocket

    async def async_start(self) -> None:
        for topic, text in ((await self._store.async_load()) or {}).get("dn", {}).items():
            if DN_TOPIC.fullmatch(topic):
                self.retained[topic] = (text.encode(), 1)

    async def async_start_tcp(self, addresses: list[str], port: int) -> None:
        """The old LAN port on these addresses only (never all interfaces); OSError when the port is taken."""
        self._tcp = await asyncio.start_server(self._tcp_client, host=addresses, port=port)
        self.tcp_port = port
        _LOGGER.info("local broker: the old port %s is open for %s panel(s) still on it", port, len(self.moving))

    async def async_stop_tcp(self) -> None:
        """Close the old port and end what is on it; a panel there dials the WebSocket its server announces."""
        if self._tcp is not None:
            server, self._tcp = self._tcp, None
            server.close()
            self.tcp_port = 0
            await asyncio.gather(
                *(self.async_close(panel_id) for panel_id, panel in list(self.live.items()) if panel.connection.tcp)
            )

    async def async_stop(self) -> None:
        await self.async_stop_tcp()
        await asyncio.gather(*(self.async_close(panel_id) for panel_id in list(self.live)))
        await self._store.async_save(self._dn())

    def _dn(self) -> dict[str, Any]:
        """The retained dn/ messages: all HA keeps of what it last told each panel, for the next start."""
        return {
            "dn": {t: m.decode("utf-8", "replace") for t, (m, _q) in self.retained.items() if DN_TOPIC.fullmatch(t)}
        }

    async def async_publish(self, topic: str, payload: bytes, retain: bool, qos: int) -> None:
        """HA tells a panel something; on the relay it goes out and comes back, so it is handed on exactly once."""
        if retain:
            self._remember(topic, payload, qos)
        if self._relaying():
            await self.broker_relay.async_publish(topic, payload, retain, qos)
        else:
            self.inbound(topic, payload, False, qos)

    def _relaying(self) -> bool:
        return self.broker_relay is not None and self.broker_relay.on

    def _hand_on(self, topic: str, payload: bytes, retain: bool, qos: int) -> None:
        """A panel's message, from a callback that cannot wait: out to the configured broker, or straight on."""
        if self._relaying():
            self.broker_relay.publish(topic, payload, retain, qos)
        else:
            self.inbound(topic, payload, False, qos)

    def listen_back(self, cb: Callable[[], None]) -> Callable[[], None]:
        """Call `cb` whenever the broker behind this link is reachable again; the result stops it."""
        self.back.append(cb)
        return lambda: cb in self.back and self.back.remove(cb)

    def came_back(self) -> None:
        """The relay's broker answers again: it may have lost what it held, so Home Assistant sends it afresh."""
        for cb in list(self.back):
            cb()

    def inbound(self, topic: str, payload: bytes, retain: bool, qos: int = 1) -> None:
        """Every message this broker hands on, whichever route brought it: HA's listeners and the panel it names.

        `retain` marks a replay to a new subscriber, as a broker does; a live message is never retained, so no
        listener can tell which route carried it.
        """
        if retain:
            if _panel_sent(topic) and self.retained.get(topic, (None,))[0] == payload:
                return  # the broker sent a panel's message again: every listener has had it once (HA-105)
            self._remember(topic, payload, qos)  # what the configured broker holds, so a panel reads it here too
        self.hear(topic, payload, retain)
        parts = topic.split("/")
        if len(parts) > 2 and parts[0] == TOPIC_ROOT and (panel := self.live.get(parts[1])):
            panel.deliver(topic, payload, min(qos, 1), retain)

    def _remember(self, topic: str, payload: bytes, qos: int) -> None:
        """A retained message, kept where it belongs: a panel's own up/ under its bound, HA's dn/ for the next start."""
        parts = topic.split("/")
        if len(parts) > 3 and parts[0] == TOPIC_ROOT and parts[2] == "up":
            self._retain_up(parts[1], topic, payload, qos)
            return
        if payload:
            self.retained[topic] = (payload, min(qos, 1))
        else:
            self.retained.pop(topic, None)
        self._store.async_delay_save(self._dn, SAVE_AFTER)

    def forget(self, panel_id: str) -> None:
        """A removed panel: whatever is retained for it or from it goes."""
        own = f"{TOPIC_ROOT}/{panel_id}/"
        for topic in [t for t in self.retained if t.startswith(own)]:
            del self.retained[topic]
        self.over_retained.discard(panel_id)
        self._store.async_delay_save(self._dn, 0)

    def panel_published(self, panel: Panel, packet: codec.Packet) -> None:
        if packet.retain:
            self._retain_up(panel.id, packet.topic, packet.payload, packet.qos)
        self._hand_on(packet.topic, packet.payload, packet.retain, packet.qos)

    def _retain_up(self, panel_id: str, topic: str, payload: bytes, qos: int) -> None:
        if not payload:
            self.retained.pop(topic, None)
            return
        own = [m for t, (m, _q) in self.retained.items() if t.startswith(f"{TOPIC_ROOT}/{panel_id}/up/") and t != topic]
        if len(own) >= MAX_RETAINED or sum(map(len, own)) + len(payload) > MAX_RETAINED_BYTES:
            log = _LOGGER.debug if panel_id in self.over_retained else _LOGGER.warning  # once per panel and start
            self.over_retained.add(panel_id)
            log("local broker: %s holds its limit of retained topics; %s passed on live only", panel_id, topic)
            return
        self.retained[topic] = (payload, qos)

    def hear(self, topic: str, payload: bytes, retain: bool) -> None:
        for listener in list(self.listeners):
            try:
                listener(topic, payload, retain)
            except Exception:  # one listener's fault must not keep the others from the message
                _LOGGER.exception("local broker: a listener failed on %s", topic)

    def replay(self, topic_filter: str) -> None:
        """What a broker behind this one kept of what panels sent, for a listener that just arrived.

        Only their own `up/` topics: what Home Assistant retained is in this broker already, and asking the other
        one for it would hand it on a second time.
        """
        parts = topic_filter.split("/")
        if (relay := self.broker_relay) is not None and len(parts) > 2 and parts[0] == TOPIC_ROOT:
            relay.replay(f"{TOPIC_ROOT}/{parts[1]}/up/#")

    def guest_only(self, panel_id: str) -> bool:
        """The panel is signed in as a guest, so it holds no login and its card is what shows it (SEC-36)."""
        panel = self.live.get(panel_id)
        return panel is not None and panel.guest is not None

    def kick(self, panel_id: str) -> None:
        if panel := self.live.get(panel_id):
            panel.connection.abort()

    async def async_close(self, panel_id: str) -> None:
        """End a panel's connection at once, and wait for its task to let go."""
        if panel := self.live.get(panel_id):
            panel.connection.abort()
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(5.0):
                    await panel.done.wait()

    # --- the door: everything a socket meets before it has signed in ---------------------------------------------

    def _shut(self, address: str) -> bool:
        until = self.shut.get(address)
        if until is not None and until <= self.now():
            del self.shut[address]
            until = None
        return until is not None

    def _strike(self, address: str) -> None:
        """A CONNECT refused, or none in time: BAD_LOGINS of them within BAD_WINDOW shut the address for SHUT_FOR."""
        now = self.now()
        recent = [t for t in self.bad.pop(address, []) if now - t < BAD_WINDOW] + [now]
        if len(recent) >= BAD_LOGINS:
            self.shut[address] = now + SHUT_FOR
        else:
            self.bad[address] = recent
        while len(self.bad) > MAX_ADDRESSES:  # forgetting a count only lets an address start again
            del self.bad[next(iter(self.bad))]
        if len(self.shut) > MAX_ADDRESSES:  # an address stays shut until its time is up: others cannot free it
            self.shut = {shut: until for shut, until in self.shut.items() if until > now}

    def _admit(self, login: codec.Connect) -> bool:
        """The login, its topic id, and a will that stays in the panel's own up/; a right secret refused is logged."""
        panel_id, account = topic_id(login), login.username or ""
        if not self.secrets.verify(account, login.password):
            return False  # unlogged: a stranger's guesses must not fill the log
        will_ok = login.will is None or (
            login.will[0].startswith(f"{TOPIC_ROOT}/{panel_id}/up/")
            and codec.publishable(login.will[0])
            and login.will[3] < 2
        )
        if CLIENT_ID.fullmatch(login.client_id) is None or CLIENT_ID.fullmatch(panel_id) is None:
            reason = "its client id is not one topic level"
        elif not will_ok:
            reason = f"its will is not under {TOPIC_ROOT}/<client id>/up/"
        elif not self.secrets.bind(account, panel_id):
            reason = f"this login signed in as {self.secrets.bound(account) or 'another panel'} before"
        else:
            return True
        if (account, reason) not in self.refused:  # once per login, reason and start
            self.refused.add((account, reason))
            _LOGGER.warning("local broker: %s (client id %r) refused: %s", account, login.client_id[:80], reason)
        return False

    def _still_moving(self, login: codec.Connect, guest: str | None) -> bool:
        """May this login use the old port: a panel that was on it and has not been seen over the WebSocket.

        A guest is refused there, so nothing new is ever paired over the old port (HA-108).
        """
        return not guest and topic_id(login) in self.moving

    def _admit_guest(self, login: codec.Connect) -> str | None:
        """JOIN under an id no login or configured panel holds; VERIFY under a LAN-joined panel's id; else None."""
        if CLIENT_ID.fullmatch(login.client_id) is None:
            return None
        if not self.secrets.held(login.client_id):
            return JOIN
        return VERIFY if self.secrets.pairing_key(login.client_id) else None

    def _guest_room(self, address: str) -> bool:
        guests = [panel.connection.address for panel in self.live.values() if panel.guest]
        return len(guests) < MAX_GUESTS and guests.count(address) < MAX_GUESTS_PER_ADDRESS

    async def _refuse(self, connection: Connection, code: int) -> None:
        connection.send(codec.connack(code))
        await connection.flush()

    async def _login(self, connection: Connection) -> codec.Connect | int:
        """The first packet as a login; an int is the CONNACK code to refuse with (0: close unanswered)."""
        self.waiting.append(connection)
        if len(self.waiting) > MAX_WAITING:
            pushed_out = self.waiting.popleft()  # the oldest waiter goes, so idle sockets cannot keep panels out
            pushed_out.pushed_out = True  # not its address's fault: no strike
            pushed_out.abort()
        try:
            data = await connection.packet(CONNECT_MAX, CONNECT_WITHIN)
            return codec.read_connect(data)
        except (Ended, ValueError, IndexError):
            return 0
        finally:
            with contextlib.suppress(ValueError):
                self.waiting.remove(connection)

    async def _serve(self, connection: Connection) -> None:
        """One connection, from its CONNECT to its end."""
        address = connection.address
        connection.start_sending(self.hass)
        try:
            login = await self._login(connection)
            as_guest = not isinstance(login, int) and login.username == GUEST and not login.password
            guest = self._admit_guest(login) if as_guest else None
            admitted = not isinstance(login, int) and (guest if as_guest else self._admit(login))
            if admitted and connection.tcp and not self._still_moving(login, guest):
                admitted = None  # the old port carries the panels that were on it and nothing else (HA-108)
            if not admitted:
                if not connection.pushed_out:
                    self._strike(address)
                if login != 0:
                    await self._refuse(connection, login if isinstance(login, int) else codec.NOT_AUTHORIZED)
                return
            panel_id = login.client_id if guest else topic_id(login)
            while old := self.live.get(panel_id):  # a newer login replaces it, and its will is not sent
                if guest and not (old.guest and old.connection.address == address):
                    if old.guest:  # a panel finding its server while its old session lingers is not struck
                        self._strike(address)  # a guest never pushes out a panel, nor a guest from elsewhere
                    await self._refuse(connection, codec.NOT_AUTHORIZED)
                    return
                old.clean = True
                await self.async_close(panel_id)  # logins racing for one id each wait here: loop again
                if self.live.get(panel_id) is old:
                    del self.live[panel_id]  # its task did not let go in time; it is aborted all the same
            # from here to the assignment nothing awaits: no other login can slip in between
            if len(self.live) >= MAX_LIVE or (guest and not self._guest_room(address)):
                _LOGGER.warning("local broker: no room for %s (%s connected); refused", panel_id, len(self.live))
                await self._refuse(connection, codec.SERVER_UNAVAILABLE)
                return
            panel = self.live[panel_id] = Panel(self, connection, login, guest)
            connection.send(codec.connack(codec.ACCEPTED))
            if not connection.tcp and not guest and panel_id in self.moving and self.moved is not None:
                self.moved(panel_id)  # it is here over the WebSocket: the old port is not kept for it any more
            try:
                await panel.run()
            except Ended as err:
                _LOGGER.debug("local broker: %s ended: %s", panel.id, err)
                if guest and isinstance(err, Misuse):
                    self._strike(address)
            finally:
                if panel.will and not panel.clean:
                    topic, message, retain, qos = panel.will
                    if retain:
                        self._retain_up(panel.id, topic, message, qos)
                    self._hand_on(topic, message, retain, qos)
                panel.done.set()
                if self.live.get(panel.id) is panel:
                    del self.live[panel.id]
        finally:
            await connection.flush()  # what was answered still leaves, for at most a second
            connection.abort()

    async def _tcp_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        address = str((writer.get_extra_info("peername") or ("?",))[0])
        if self._shut(address) or sum(c.address == address for c in self.waiting) >= MAX_WAITING_PER_ADDRESS:
            writer.transport.abort()
            return
        await self._serve(TcpConnection(reader, writer, address))

    async def handle(self, request: web.Request) -> web.StreamResponse:
        address = request.remote or "?"
        if self._shut(address) or sum(c.address == address for c in self.waiting) >= MAX_WAITING_PER_ADDRESS:
            return web.Response(status=HTTPStatus.TOO_MANY_REQUESTS)
        ws = web.WebSocketResponse(protocols=(SUBPROTOCOL,), max_msg_size=MAX_PACKET + 8)
        transport = request.transport
        await ws.prepare(request)
        if ws.ws_protocol != SUBPROTOCOL:
            await ws.close()
            return ws
        await self._serve(WsConnection(ws, transport, address))
        return ws


class LinkView(HomeAssistantView):
    """A panel signs in with its own id and secret in the MQTT CONNECT, not with a Home Assistant token."""

    url = PATH
    name = "api:lumilang:mqtt"
    requires_auth = False

    def __init__(self, link: Link) -> None:
        self.link = link

    async def get(self, request: web.Request) -> web.StreamResponse:
        return await self.link.handle(request)
