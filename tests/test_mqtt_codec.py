"""The panel broker's packet reader under fuzzing (HA-62): random and mutated packets, split at every byte, wrong
lengths and broken UTF-8 end in a packet, a ValueError or a clean end, never in another exception or a hang.

Runs for FUZZ_SECONDS, seeded so a failure repeats.
"""  # @req HA-62

from __future__ import annotations

import asyncio
import itertools
import random
import time

import pytest

from custom_components.lumilang import mqtt_codec as codec
from custom_components.lumilang.wslink_broker import Connection, Ended

from .wslink_wire import connect, publish, subscribe

FUZZ_SECONDS = 2.0
LIMIT = 1024
VALID = [
    connect("0123456789abcdef0123456789abcdef", "dfp_0011223344556677", "secret", will=("disp/x/up/s", b"off", 1)),
    publish("disp/x/up/status", b"online", 1, True),
    publish("disp/x/up/health", b'{"t":1}'),
    subscribe("disp/x/dn/#", 1),
    b"\xa2\x0f\x00\x02\x00\x0bdisp/x/dn/#",
    b"\x40\x02\x00\x07",
    b"\xc0\x00",
    b"\xe0\x00",
]


class Bytes(Connection):
    """A connection whose socket hands out the given chunks, then ends."""

    def __init__(self, chunks: list[bytes]) -> None:
        super().__init__("fuzz", lambda: None)
        self.chunks = list(chunks)

    async def receive(self) -> bytes | None:
        return self.chunks.pop(0) if self.chunks else None


def mutate(rng: random.Random, data: bytes) -> bytes:
    data = bytearray(data)
    for _ in range(rng.randint(1, 4)):
        choice = rng.random()
        if choice < 0.4 and data:
            data[rng.randrange(len(data))] = rng.randrange(256)
        elif choice < 0.6 and data:
            del data[rng.randrange(len(data)) :]
        elif choice < 0.8:
            data[rng.randrange(len(data) + 1) : rng.randrange(len(data) + 1)] = rng.randbytes(rng.randint(1, 8))
        else:
            data[1:2] = bytes([rng.choice((0x7F, 0xFF, 0x80, 0x00))])  # a wrong length
    return bytes(data)


async def read_every_packet(stream: bytes, split: list[int]) -> list[codec.Packet | codec.Connect | int]:
    cuts = [0, *sorted(set(split)), len(stream)]
    connection = Bytes([stream[a:b] for a, b in itertools.pairwise(cuts) if b > a])
    out: list[codec.Packet | codec.Connect | int] = []
    while True:
        try:
            data = await connection.packet(LIMIT, 1.0)
        except Ended:
            return out
        try:
            out.append(codec.read_connect(data) if data[0] >> 4 == codec.CONNECT else codec.read(data))
        except ValueError:
            return out


@pytest.mark.parametrize("packet", VALID)
async def test_a_valid_packet_reads_the_same_split_at_every_byte(packet):
    whole = await read_every_packet(packet, [])
    assert len(whole) == 1
    for cut in range(1, len(packet)):
        assert await read_every_packet(packet, [cut]) == whole


async def test_random_and_mutated_packets_end_in_a_packet_or_a_refusal():
    rng = random.Random(20261223)
    runs, deadline = 0, time.monotonic() + FUZZ_SECONDS
    while time.monotonic() < deadline:
        if rng.random() < 0.2:
            stream = rng.randbytes(rng.randint(1, 64))
        else:
            stream = b"".join(mutate(rng, rng.choice(VALID)) for _ in range(rng.randint(1, 3)))
        split = [rng.randrange(len(stream) + 1) for _ in range(rng.randint(0, 4))]
        async with asyncio.timeout(1):
            await read_every_packet(stream, split)
        runs += 1
    assert runs > 1000


def test_broken_utf8_a_nul_and_a_wrong_length_are_refused():
    good = publish("disp/x/up/a", b"x")
    for bad in (
        good.replace(b"disp", b"\xff\xfeis", 1),
        good.replace(b"disp", b"di\x00p", 1),
        good[:1] + bytes([good[1] + 1]) + good[2:],
        good[:1] + bytes([3]) + good[2:5],  # a topic longer than its packet
    ):
        with pytest.raises(ValueError):
            codec.read(bad)


def test_a_header_over_the_limit_or_not_minimal_is_refused_before_its_body():
    with pytest.raises(ValueError):
        codec.frame(b"\x30\xff\xff\x03", LIMIT)
    with pytest.raises(ValueError):
        codec.frame(b"\x30\x80\x00", LIMIT)
    with pytest.raises(ValueError):
        codec.frame(b"\x30\xff\xff\xff\xff\x01", 1 << 30)


def test_what_the_broker_writes_reads_back():
    for kind_bytes, expected in (
        (codec.publish("disp/x/dn/a", b"payload", 1, True, 9), ("disp/x/dn/a", b"payload", 1, True, 9)),
        (codec.publish("disp/x/dn/a", b"", 0, False, 0), ("disp/x/dn/a", b"", 0, False, 0)),
    ):
        packet = codec.read(kind_bytes)
        assert (packet.topic, packet.payload, packet.qos, packet.retain, packet.packet_id) == expected
    assert codec.matches("disp/x/dn/#", "disp/x/dn/a/b") and not codec.matches("disp/x/dn/+", "disp/x/dn/a/b")
