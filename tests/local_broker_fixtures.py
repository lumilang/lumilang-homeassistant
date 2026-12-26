"""The broker inside Home Assistant on its real http server, with one panel's login: fixtures shared through
conftest.py. The endpoint is a WebSocket on that server, which is the only way a panel reaches it (HA-105)."""

from __future__ import annotations

import socket
from unittest.mock import patch

from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang import wslink
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.wslink import WSLINK

ACCOUNT = "dfp_00112233445566aa"


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def lan():
    """The machine's home-network address, as HA's network settings would give it."""
    with patch.object(wslink, "async_lan_addresses", return_value=["127.0.0.1"]):
        yield


@pytest.fixture(name="disable_http_server")
def serve_for_real():
    """The plugin's fixture of this name keeps HA's http from binding; a panel needs the real server."""
    return


@pytest.fixture
async def serving(hass, socket_enabled, lan, disable_http_server):
    """Starts the http server and the integration when the test asks, which a test seeding a store first needs."""
    started: list = []

    async def start():
        port = _free_port()
        conf = {"server_host": "127.0.0.1", "server_port": port, "ip_ban_enabled": True}
        assert await async_setup_component(hass, "http", {"http": conf})
        await hass.async_block_till_done()
        if hass.http.runner is None:  # Home Assistant starts it itself once started; this one has not
            await hass.http.start()
        assert await async_setup_component(hass, DOMAIN, {})
        state = hass.data[WSLINK]
        assert state.on, state.reason
        state.port = hass.config.api.port  # another fixture may have set http up already, on a port of its own
        state.secret = await state.secrets.async_mint(ACCOUNT)
        state.heard = []
        state.streams = []  # every connection a test dialled, closed below
        state.link.listeners.append(lambda topic, data, retain: state.heard.append((topic, data, retain)))
        started.append(state)
        return state

    yield start
    for state in started:
        for stream in state.streams:
            await stream.close()
        await state.link.async_stop()
    if started:
        await hass.http.stop()


@pytest.fixture
async def broker(serving):
    """The integration on a listening http server, and one panel's login."""
    return await serving()
