"""MQTT 3.1.1 packets by hand and a paho panel, for the WebSocket link's tests (HA-62)."""

from __future__ import annotations

import asyncio
import threading
from typing import Any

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
    """A stock paho client over a WebSocket, as the firmware's esp-mqtt is to the endpoint."""

    def __init__(self, host: str, port: int, panel_id: str, secret: str, will: str | None = None) -> None:
        self.host, self.port = host, port
        self.connected = threading.Event()
        self.refused: Any = None
        self.messages: list[tuple[str, bytes, bool]] = []
        self.dropped = threading.Event()
        c = self.client = paho.Client(paho.CallbackAPIVersion.VERSION2, client_id=panel_id, transport="websockets")
        c.ws_set_options(path=PATH)
        c.username_pw_set(panel_id, secret)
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
