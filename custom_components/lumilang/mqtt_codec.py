"""MQTT 3.1.1 packets a panel sends, read strictly, and those the broker answers with (HA-62).

Pure functions over bytes: no I/O, no state, so the fuzz test can drive them alone. Anything a panel may not send
(QoS 2, a server's packet, a reserved flag, a length that disagrees with the body) is a ValueError, never a guess.
"""  # @req HA-62

from dataclasses import dataclass

CONNECT, CONNACK, PUBLISH, PUBACK = 1, 2, 3, 4
SUBSCRIBE, SUBACK, UNSUBSCRIBE, UNSUBACK = 8, 9, 10, 11
PINGREQ, PINGRESP, DISCONNECT = 12, 13, 14
LEVEL_3_1_1 = 4
ACCEPTED, UNACCEPTABLE_PROTOCOL, SERVER_UNAVAILABLE, NOT_AUTHORIZED = 0, 1, 3, 5
SUBACK_FAILURE = 0x80
MAX_FILTERS = 16  # of one SUBSCRIBE or UNSUBSCRIBE; the rest is not read, for a long list costs the loop its time
REQUIRED_FLAGS = {PUBACK: 0, SUBSCRIBE: 2, UNSUBSCRIBE: 2, PINGREQ: 0, DISCONNECT: 0}


@dataclass
class Connect:
    client_id: str
    username: str | None
    password: str | None
    keepalive: int
    will: tuple[str, bytes, bool, int] | None  # topic, message, retain, qos


@dataclass
class Packet:
    kind: int
    packet_id: int = 0
    topic: str = ""
    payload: bytes = b""
    qos: int = 0
    retain: bool = False
    filters: list[tuple[str, int]] | None = None  # SUBSCRIBE: (filter, qos); UNSUBSCRIBE: (filter, 0)


def frame(buffer: bytes | bytearray, limit: int) -> tuple[int, int] | None:
    """(header bytes, packet bytes) of the packet starting the buffer; None until its header is whole.

    ValueError for a remaining length over four bytes, a non-minimal one, or a packet over `limit` bytes.
    """
    length = 0
    for index in range(1, 5):
        if len(buffer) <= index:
            return None
        byte = buffer[index]
        length += (byte & 0x7F) << (7 * (index - 1))
        if not byte & 0x80:
            if byte == 0 and index > 1:
                raise ValueError("remaining length not minimal")
            if index + 1 + length > limit:
                raise ValueError("packet over the limit")
            return index + 1, index + 1 + length
    raise ValueError("remaining length over four bytes")


def _header(packet: bytes) -> int:
    """The fixed header's length, once the packet is exactly as long as it says."""
    sizes = frame(packet, len(packet))
    if sizes is None or sizes[1] != len(packet):
        raise ValueError("length disagrees with the bytes")
    return sizes[0]


class _Body:
    """A packet's body read front to back; every read past its end is a ValueError."""

    def __init__(self, data: bytes) -> None:
        self.data, self.at = data, 0

    def take(self, count: int) -> bytes:
        if self.at + count > len(self.data):
            raise ValueError("body ends early")
        out = self.data[self.at : self.at + count]
        self.at += count
        return out

    def short(self) -> int:
        return int.from_bytes(self.take(2), "big")

    def text(self) -> str:
        value = self.take(self.short()).decode("utf-8")  # UnicodeDecodeError is a ValueError
        if "\x00" in value:
            raise ValueError("NUL in a string")
        return value

    def rest(self) -> bytes:
        out, self.at = self.data[self.at :], len(self.data)
        return out

    def end(self) -> None:
        if self.at != len(self.data):
            raise ValueError("bytes after the packet's end")


def read_connect(packet: bytes) -> Connect | int:
    """A whole CONNECT; an int is the CONNACK code to refuse an unsupported protocol with."""
    if packet[0] != CONNECT << 4:
        raise ValueError("not a CONNECT")
    body = _Body(packet[_header(packet) :])
    name, level = body.text(), body.take(1)[0]
    if name not in ("MQTT", "MQIsdp"):
        raise ValueError("not MQTT")
    if level != LEVEL_3_1_1:
        return UNACCEPTABLE_PROTOCOL
    flags = body.take(1)[0]
    if flags & 0x01 or (not flags & 0x04 and flags & 0x38) or (flags & 0x18) == 0x18 or (flags & 0xC0) == 0x40:
        raise ValueError("reserved or inconsistent connect flags")
    keepalive = body.short()
    client_id = body.text()
    will = None
    if flags & 0x04:
        will = (body.text(), body.take(body.short()), bool(flags & 0x20), (flags >> 3) & 0x03)
    username = body.text() if flags & 0x80 else None
    password = body.take(body.short()).decode("utf-8") if flags & 0x40 else None
    body.end()
    return Connect(client_id, username, password, keepalive, will)


def publishable(topic: str) -> bool:
    """A topic a client may publish to: no wildcard, no control character, and none of the broker's own `$` topics."""
    return topic.isprintable() and bool(topic) and "+" not in topic and "#" not in topic and not topic.startswith("$")


def read(packet: bytes) -> Packet:
    """One whole packet after CONNECT, as `frame` cut it."""
    kind, flags = packet[0] >> 4, packet[0] & 0x0F
    body = _Body(packet[_header(packet) :])
    if kind == PUBLISH:
        qos = (flags >> 1) & 0x03
        if qos > 1:
            raise ValueError("QoS 2 is not served")
        topic = body.text()
        if not publishable(topic):
            raise ValueError("not a topic to publish to")
        packet_id = body.short() if qos else 0
        if qos and not packet_id:
            raise ValueError("packet id 0")
        return Packet(PUBLISH, packet_id, topic, body.rest(), qos, bool(flags & 0x01))
    if REQUIRED_FLAGS.get(kind, -1) != flags:
        raise ValueError(f"packet type {kind} with flags {flags} is not one a panel sends")
    if kind in (PINGREQ, DISCONNECT):
        body.end()
        return Packet(kind)
    packet_id = body.short()
    if not packet_id:
        raise ValueError("packet id 0")
    if kind == PUBACK:
        body.end()
        return Packet(PUBACK, packet_id)
    filters = []
    while body.at < len(body.data):
        if len(filters) == MAX_FILTERS:
            raise ValueError("too many filters")
        topic = body.text()
        qos = body.take(1)[0] if kind == SUBSCRIBE else 0
        if not topic or qos > 2:
            raise ValueError("empty filter or reserved QoS bits")
        filters.append((topic, qos))
    if not filters:
        raise ValueError("no filter")
    return Packet(kind, packet_id, filters=filters)


def _length(count: int) -> bytes:
    out = bytearray()
    while True:
        byte, count = count & 0x7F, count >> 7
        out.append(byte | (0x80 if count else 0))
        if not count:
            return bytes(out)


def _string(text: str) -> bytes:
    data = text.encode()
    return len(data).to_bytes(2, "big") + data


def connack(code: int) -> bytes:
    return bytes((CONNACK << 4, 2, 0, code))


def publish(topic: str, payload: bytes, qos: int, retain: bool, packet_id: int) -> bytes:
    body = _string(topic) + (packet_id.to_bytes(2, "big") if qos else b"") + payload
    return bytes(((PUBLISH << 4) | (qos << 1) | int(retain),)) + _length(len(body)) + body


def puback(packet_id: int) -> bytes:
    return bytes((PUBACK << 4, 2)) + packet_id.to_bytes(2, "big")


def suback(packet_id: int, codes: list[int]) -> bytes:
    return bytes((SUBACK << 4,)) + _length(2 + len(codes)) + packet_id.to_bytes(2, "big") + bytes(codes)


def unsuback(packet_id: int) -> bytes:
    return bytes((UNSUBACK << 4, 2)) + packet_id.to_bytes(2, "big")


PINGRESP_BYTES = bytes((PINGRESP << 4, 0))


def matches(a_filter: str, topic: str) -> bool:
    """Whether a topic matches a subscription filter: `+` is one level, a final `#` this level and all below."""
    levels, wanted = topic.split("/"), a_filter.split("/")
    for index, part in enumerate(wanted):
        if part == "#":
            return index == len(wanted) - 1
        if index >= len(levels) or (part != "+" and part != levels[index]):
            return False
    return len(levels) == len(wanted)
