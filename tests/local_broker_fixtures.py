"""The local broker listening over TCP with one panel's login: fixtures shared through conftest.py."""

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


@pytest.fixture
async def broker(hass, socket_enabled, lan):
    """The integration with its local broker listening over TCP, and one panel's login."""
    assert await async_setup_component(hass, DOMAIN, {})
    state = hass.data[WSLINK]
    port = _free_port()
    assert await wslink.async_enable_tcp(hass, port) == ""
    state.port = port
    state.secret = await state.secrets.async_mint(ACCOUNT)
    state.heard = []
    state.link.listeners.append(lambda topic, data, retain: state.heard.append((topic, data, retain)))
    yield state
    await state.link.async_stop()
