"""HA-105: the integration adds no listening socket to the machine, so nothing new belongs in a firewall.

The second test opens one, so the first is known to be able to see one.
"""

from __future__ import annotations

import asyncio
import os
import socket
import stat

from homeassistant.setup import async_setup_component

from custom_components.lumilang.const import DOMAIN


def listening() -> set[tuple]:
    """Every socket of this process that accepts connections, by the address it answers on."""
    found = set()
    for handle in os.listdir("/proc/self/fd"):
        try:
            if not stat.S_ISSOCK(os.stat(f"/proc/self/fd/{handle}").st_mode):
                continue
            duplicate = socket.socket(fileno=os.dup(int(handle)))
        except (OSError, ValueError):
            continue
        try:
            if duplicate.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN):
                found.add(duplicate.getsockname())
        except OSError:
            pass
        finally:
            duplicate.close()
    return found


async def test_setting_the_integration_up_opens_no_listening_socket(hass, socket_enabled):
    before = listening()
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    assert listening() == before


async def test_this_check_sees_a_listening_socket(hass, socket_enabled):
    before = listening()
    server = await asyncio.start_server(lambda _reader, _writer: None, "127.0.0.1", 0)
    try:
        assert listening() - before
    finally:
        server.close()
        await server.wait_closed()
