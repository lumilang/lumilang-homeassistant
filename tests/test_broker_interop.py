"""Home Assistant's panel broker with a client that is not ours: Mosquitto's own mosquitto_sub and mosquitto_pub.

Marked `interop`: CI's runners have no Mosquitto clients, so it runs in a lab (`pytest -m interop`), where a missing
client fails it.
"""  # @req HA-62

from __future__ import annotations

import asyncio
import shutil

import pytest

from .local_broker_fixtures import ACCOUNT
from .test_local_broker import IDENT
from .wslink_wire import until

pytestmark = pytest.mark.interop


async def run(*argv: str) -> tuple[int, bytes]:
    tool = shutil.which(argv[0])
    assert tool, f"{argv[0]} is not installed"
    process = await asyncio.create_subprocess_exec(tool, *argv[1:], stdout=asyncio.subprocess.PIPE)
    out, _ = await asyncio.wait_for(process.communicate(), 10)
    return process.returncode or 0, out


def login(broker) -> list[str]:
    return [
        "-h",
        "127.0.0.1",
        "-p",
        str(broker.port),
        "-V",
        "mqttv311",
        "-i",
        IDENT,
        "-u",
        ACCOUNT,
        "-P",
        broker.secret,
    ]


async def test_mosquitto_sub_reads_its_retained_screen_and_mosquitto_pub_reaches_home_assistant(hass, broker):
    await broker.link.async_publish(f"disp/{IDENT}/dn/lumilang/doc", b'{"doc":1}', True, 1)
    code, out = await run("mosquitto_sub", *login(broker), "-t", f"disp/{IDENT}/dn/#", "-q", "1", "-C", "1", "-v")
    assert code == 0 and out == f'disp/{IDENT}/dn/lumilang/doc {{"doc":1}}\n'.encode()
    broker.heard.clear()
    code, _ = await run(
        "mosquitto_pub", *login(broker), "-t", f"disp/{IDENT}/up/status", "-m", "online", "-q", "1", "-r"
    )
    assert code == 0
    await until(lambda: broker.heard)
    assert broker.heard == [(f"disp/{IDENT}/up/status", b"online", True)]


async def test_mosquitto_clients_are_refused_outside_their_own_topics_and_with_a_wrong_secret(hass, broker):
    code, out = await run("mosquitto_sub", *login(broker), "-t", "disp/#", "-C", "1", "-W", "2")
    assert out == b"" and code != 0
    wrong = [*login(broker)[:-1], "wrong"]
    code, _ = await run("mosquitto_pub", *wrong, "-t", f"disp/{IDENT}/up/status", "-m", "x")
    assert code != 0
