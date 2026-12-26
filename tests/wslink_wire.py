"""MQTT 3.1.1 packets by hand and a paho panel, for the WebSocket link's tests (HA-62)."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

from aiohttp import ClientSession
import paho.mqtt.client as paho

from custom_components.lumilang.wslink import PATH

PID = "dfp_0123456789abcdef"  # the panel the `link` fixture (conftest.py) gives a secret


def _s(text: str) -> bytes:
    raw = text.encode()
    return len(raw).to_bytes(2, "big") + raw


def _packet(first: int, body: bytes) -> bytes:
    n, length = len(body), bytearray()
    while True:
        length.append(n & 0x7F | (0x80 if n > 0x7F else 0))
        n >>= 7
        if not n:
            return bytes([first]) + bytes(length) + body


def connect(
    client_id: str,
    user: str | None,
    secret: str | None,
    level: int = 4,
    keepalive: int = 30,
    clean: bool = True,
    will: tuple[str, bytes, int] | None = None,
) -> bytes:
    """A CONNECT; level 5 adds the empty properties an MQTT 5 client sends, and a will is (topic, payload, qos)."""
    flags = (0x02 if clean else 0) | (0x80 if user is not None else 0) | (0x40 if secret is not None else 0)
    if will:
        flags |= 0x04 | will[2] << 3
    body = _s("MQTT") + bytes([level, flags]) + keepalive.to_bytes(2, "big") + (b"\x00" if level == 5 else b"")
    body += _s(client_id)
    if will:
        body += _s(will[0]) + len(will[1]).to_bytes(2, "big") + will[1]
    body += (_s(user) if user is not None else b"") + (_s(secret) if secret is not None else b"")
    return _packet(0x10, body)


def subscribe(topic: str, qos: int = 0, pid: int = 1) -> bytes:
    return _packet(0x82, pid.to_bytes(2, "big") + _s(topic) + bytes([qos]))


def publish(topic: str, payload: bytes = b"", qos: int = 0, retain: bool = False, pid: int = 1) -> bytes:
    body = _s(topic) + (pid.to_bytes(2, "big") if qos else b"") + payload
    return _packet(0x30 | qos << 1 | int(retain), body)


DISCONNECT = b"\xe0\x00"
CONNACK_REFUSED = b"\x20\x02\x00\x05"
CONNACK_OK = b"\x20\x02\x00\x00"


async def until(check: Any, within: float = 5.0) -> None:
    """Wait for check() to be true; the failure says so."""
    async with asyncio.timeout(within):
        while not check():  # noqa: ASYNC110
            await asyncio.sleep(0.02)


class Panel:
    """A stock paho client over a WebSocket, as the firmware's esp-mqtt is to the endpoint.

    `account` is the login name when it is not the panel's own id (a minted account), `topics` the id its will is
    named by when that is not its client id either.
    """

    def __init__(
        self,
        host: str,
        port: int,
        panel_id: str,
        secret: str,
        will: str | None = None,
        account: str | None = None,
        topics: str = "",
    ) -> None:
        self.host, self.port = host, port
        self.connected = threading.Event()
        self.refused: Any = None
        self.messages: list[tuple[str, bytes, bool]] = []
        self.dropped = threading.Event()
        c = self.client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=panel_id, transport="websockets")
        c.ws_set_options(path=PATH)
        c.username_pw_set(account or panel_id, secret)
        if topics:
            will = f"disp/{topics}/up/status"
        if will:
            c.will_set(will, b"offline", qos=1, retain=True)
        c.on_connect = self._on_connect
        c.on_message = lambda _c, _u, m: self.messages.append((m.topic, bytes(m.payload), bool(m.retain)))
        c.on_disconnect = lambda *_a: self.dropped.set()

    def _on_connect(self, _c: Any, _u: Any, _f: Any, reason: Any, _p: Any = None) -> None:
        if reason.is_failure:
            self.refused = reason
        else:
            self.connected.set()

    async def start(self, hass: Any) -> Panel:
        self.client.connect_async(self.host, self.port, keepalive=30)
        self.client.loop_start()
        await until(lambda: self.connected.is_set() or self.refused is not None)
        return self

    async def stop(self, hass: Any, clean: bool = True) -> None:
        if clean:
            self.client.disconnect()
        else:  # no DISCONNECT: the socket just goes
            self.client._sock.close()
        await hass.async_add_executor_job(self.client.loop_stop)


async def ws(link, **kw):
    return await link.client.ws_connect(PATH, protocols=("mqtt",), **kw)


async def login(link, panel_id=PID, secret=None, clean=True):
    sock = await ws(link)
    await sock.send_bytes(connect(panel_id, panel_id, link.secret if secret is None else secret, clean=clean))
    return sock, (await sock.receive()).data


async def closed(sock, within=3.0):
    """Read until the socket is closed by the other side; the failure says it was not."""
    async with asyncio.timeout(within):
        while (await sock.receive()).type.name not in ("CLOSE", "CLOSED"):
            pass


class WireStream:
    """A panel's byte stream over the WebSocket: packets in, packets out, as a socket would carry them.

    The broker frames the bytes itself, so a frame boundary is no packet boundary here either. `write` is the
    stream's, not a coroutine: what it is given goes out in order, in the background.
    """

    def __init__(self, sock: Any, session: Any = None) -> None:
        self.sock, self.session = sock, session
        self._read = bytearray()
        self._outbox: asyncio.Queue[bytes] = asyncio.Queue()
        self._sender = asyncio.ensure_future(self._send())
        self.closed_by_broker = False

    async def _send(self) -> None:
        while True:
            data = await self._outbox.get()
            try:
                await self.sock.send_bytes(data)
            except (ConnectionError, RuntimeError):  # the broker closed it; a test reads that from the other side
                pass
            finally:
                self._outbox.task_done()

    def write(self, data: bytes) -> None:
        self._outbox.put_nowait(bytes(data))

    async def drain(self) -> None:
        await self._outbox.join()

    async def _fill(self) -> bool:
        """One more frame into the buffer; False once the broker closed the connection."""
        message = await self.sock.receive()
        if message.type.name in ("CLOSE", "CLOSED", "CLOSING", "ERROR"):
            self.closed_by_broker = True
            return False
        self._read += message.data if isinstance(message.data, bytes) else bytes(message.data, "utf-8")
        return True

    async def read(self, count: int = 4096) -> bytes:
        await self.drain()
        while not self._read:
            if not await self._fill():
                return b""
        taken, self._read = bytes(self._read[:count]), self._read[count:]
        return taken

    async def readexactly(self, count: int) -> bytes:
        await self.drain()
        while len(self._read) < count:
            if not await self._fill():
                raise asyncio.IncompleteReadError(bytes(self._read), count)
        taken, self._read = bytes(self._read[:count]), self._read[count:]
        return taken

    def transport(self) -> Any:
        """The socket under the WebSocket, for a test that stalls or kills it; None once it is gone."""
        connection = getattr(self.sock._response, "connection", None)
        return connection.transport if connection is not None else None

    async def abort(self) -> None:
        """The connection just goes, with no close frame: what a panel losing power looks like."""
        self._sender.cancel()
        if (transport := self.transport()) is not None:
            transport.abort()
        if self.session is not None:
            await self.session.close()

    async def close(self) -> None:
        self._sender.cancel()
        await self.sock.close()
        if self.session is not None:
            await self.session.close()


async def on_the_old_port(port: int, data: bytes, within: float = 3.0) -> bytes:
    """Send bytes to the port an older version listened on; what came back before it closed (or `within` passed)."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(data)
    await writer.drain()
    out = b""
    try:
        async with asyncio.timeout(within):
            while chunk := await reader.read(4096):
                out += chunk
    except TimeoutError:
        out += b"<open>"
    writer.close()
    return out


async def dial(state: Any, **kw: Any) -> WireStream:
    """A panel's connection to the broker on Home Assistant's own http server; the fixture closes it."""
    session = ClientSession(**kw)
    try:
        sock = await session.ws_connect(f"http://127.0.0.1:{state.port}{PATH}", protocols=("mqtt",))
    except BaseException:  # a refused dial leaves no session behind to warn about later
        await session.close()
        raise
    stream = WireStream(sock, session)
    state.streams.append(stream)
    return stream


async def once(state: Any, data: bytes, within: float = 3.0) -> bytes:
    """Send bytes on a fresh connection; what came back before the broker closed it (or `within` passed)."""
    stream = await dial(state)
    stream.write(data)
    out = b""
    try:
        async with asyncio.timeout(within):
            while chunk := await stream.read():
                out += chunk
    except TimeoutError:
        pass
    finally:
        await stream.close()
    return out
