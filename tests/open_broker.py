"""A broker with no rules, for tests: anyone in, any topic, retained kept. It stands in for a fleet broker."""

from __future__ import annotations

import asyncio
import contextlib

from custom_components.lumilang import mqtt_codec as codec


class OpenBroker:
    def __init__(self) -> None:
        self.clients: dict[asyncio.StreamWriter, list[tuple[str, int]]] = {}
        self.retained: dict[str, bytes] = {}
        self.server: asyncio.Server | None = None

    async def start(self, port: int) -> None:
        self.server = await asyncio.start_server(self._client, "127.0.0.1", port)

    async def stop(self) -> None:
        if self.server:
            self.server.close()
            for writer in list(self.clients):
                writer.transport.abort()

    def _send(self, topic: str, payload: bytes, retain: bool, only: asyncio.StreamWriter | None = None) -> None:
        for writer, filters in list(self.clients.items()):
            if (only is None or writer is only) and any(codec.matches(f, topic) for f, _q in filters):
                writer.write(codec.publish(topic, payload, 0, retain, 0))

    async def _packet(self, reader: asyncio.StreamReader) -> bytes:
        head = await reader.readexactly(2)
        while head[-1] & 0x80:
            head += await reader.readexactly(1)
        sizes = codec.frame(head + b"\x00" * 4, 1 << 28)
        assert sizes is not None
        return head + await reader.readexactly(sizes[1] - len(head))

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(Exception):
            codec.read_connect(await self._packet(reader))
            writer.write(codec.connack(codec.ACCEPTED))
            self.clients[writer] = []
            while True:
                packet = codec.read(await self._packet(reader))
                if packet.kind == codec.PUBLISH:
                    if packet.retain:
                        self.retained[packet.topic] = packet.payload
                    if packet.qos:
                        writer.write(codec.puback(packet.packet_id))
                    self._send(packet.topic, packet.payload, False)
                elif packet.kind == codec.SUBSCRIBE:
                    self.clients[writer] += packet.filters or []
                    writer.write(codec.suback(packet.packet_id, [0 for _ in packet.filters or []]))
                    for topic, payload in self.retained.items():
                        if any(codec.matches(f, topic) for f, _q in packet.filters or []):
                            writer.write(codec.publish(topic, payload, 0, True, 0))
                elif packet.kind == codec.UNSUBSCRIBE:
                    gone = {f for f, _q in packet.filters or []}
                    self.clients[writer] = [kept for kept in self.clients[writer] if kept[0] not in gone]
                    writer.write(codec.unsuback(packet.packet_id))
                elif packet.kind == codec.PINGREQ:
                    writer.write(codec.PINGRESP_BYTES)
                elif packet.kind == codec.DISCONNECT:
                    break
        self.clients.pop(writer, None)
        writer.transport.abort()
