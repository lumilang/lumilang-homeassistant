"""The broker inside Home Assistant on its real http server, with one panel's login: fixtures shared through
conftest.py. The endpoint is a WebSocket on that server, which is the only way a panel reaches it (HA-109)."""

from __future__ import annotations

from contextlib import ExitStack
import socket
from unittest.mock import patch

from homeassistant.components.http import HomeAssistantHTTP
from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang import wslink
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.wslink import WSLINK

ACCOUNT = "dfp_00112233445566aa"
#: Taken before the plugin's own fixture replaces them for every test, which is the only chance to keep them.
BINDS_AND_SERVES = {
    name: real for name in ("async_bind", "start") if callable(real := getattr(HomeAssistantHTTP, name, None))
}


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def lan():
    """The machine's home-network address, as HA's network settings would give it."""
    with patch.object(wslink, "async_lan_addresses", return_value=["127.0.0.1"]):
        yield


async def _serving_for_real(hass) -> None:
    """Bind the socket and serve on it, whatever another fixture left behind.

    Home Assistant starts its server itself once started, and this one has not; a Home Assistant that binds in one
    step and serves in another (2026.9) may also have been set up while the plugin's patch was on, with no socket
    bound at all, and `start()` asserts there is one.
    """
    http = hass.http
    bind = getattr(http, "async_bind", None)
    if bind is not None and getattr(http, "_server", None) is None:
        await bind()
    if http.runner is None:
        await http.start()


@pytest.fixture
def serve_for_real():
    """The plugin keeps HA's http from binding in every test; a panel's dial needs a bound socket, in this one."""
    with ExitStack() as undo:
        for name, real in BINDS_AND_SERVES.items():
            undo.enter_context(patch.object(HomeAssistantHTTP, name, real))
        yield


@pytest.fixture
async def serving(hass, socket_enabled, lan, serve_for_real):
    """Starts the http server and the integration when the test asks, which a test seeding a store first needs."""
    started: list = []

    async def start():
        port = _free_port()
        conf = {"server_host": "127.0.0.1", "server_port": port, "ip_ban_enabled": True}
        assert await async_setup_component(hass, "http", {"http": conf})
        await hass.async_block_till_done()
        await _serving_for_real(hass)
        assert await async_setup_component(hass, DOMAIN, {})
        state = hass.data[WSLINK]
        assert state.on, state.reason
        state.port = hass.config.api.port  # another fixture may have set http up already, on a port of its own
        state.secret = await state.secrets.async_mint(ACCOUNT)
        state.heard = []
        state.streams = []  # every connection a test dialled, closed below
        state.link.listeners.append(lambda topic, data, retain: state.heard.append((topic, data, retain)))
        state.guests = []  # what guests said, which the join alone hears
        joins = state.link.guest_listener
        state.link.guest_listener = lambda topic, data: (state.guests.append((topic, data)), joins(topic, data))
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
