"""HA-62 against Home Assistant's real http server with its middleware in front (forwarded headers, bans, security
filter, auth), the route registered after the server started: what the stub read and never ran."""

from __future__ import annotations

from ipaddress import ip_address
import socket

from aiohttp import ClientSession, WSServerHandshakeError
from homeassistant.components.http.ban import KEY_BAN_MANAGER
from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang import wslink_broker
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.wslink import PATH, WSLINK

from .wslink_wire import PID, Panel, closed, connect, publish, until

PROXY = {"use_x_forwarded_for": True, "trusted_proxies": ["127.0.0.1"]}


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture(autouse=True)
def disable_http_server():
    """The plugin's fixture of this name keeps HA's http from binding; these tests want the real server."""
    return


@pytest.fixture
async def server(hass, socket_enabled):
    """HA's http listening for real, started BEFORE the integration: its route is added to a running app."""

    async def start(**http):
        port = _free_port()
        conf = {"server_host": "127.0.0.1", "server_port": port, "ip_ban_enabled": True, **http}
        assert await async_setup_component(hass, "http", {"http": conf})
        await hass.async_block_till_done()
        if hass.http.runner is None:  # Home Assistant starts it itself once started; this one has not
            await hass.http.start()
        assert await async_setup_component(hass, DOMAIN, {})
        state = hass.data[WSLINK]
        assert state.on, state.reason
        state.secret = await state.secrets.async_mint(PID)
        state.port = port
        state.heard = []
        state.link.listeners.append(lambda topic, data, retain: state.heard.append((topic, data, retain)))
        return state

    yield start
    await hass.http.stop()


async def dial(state, headers=None):
    session = ClientSession()
    sock = await session.ws_connect(f"http://127.0.0.1:{state.port}{PATH}", protocols=("mqtt",), headers=headers)
    sock._session = session
    return sock


async def shut(sock):
    await sock.close()
    await sock._session.close()


async def test_a_route_added_after_the_server_started_serves_a_stock_paho_panel(hass, server):
    state = await server()
    panel = await Panel("127.0.0.1", state.port, PID, state.secret).start(hass)
    assert panel.refused is None
    panel.client.publish(f"disp/{PID}/up/status", b"online", qos=1)
    await until(lambda: state.heard)
    assert state.heard == [(f"disp/{PID}/up/status", b"online", False)]
    await panel.stop(hass)


async def test_a_bearer_token_that_is_not_one_is_ignored_and_the_subprotocol_is_negotiated(hass, server):
    state = await server()
    sock = await dial(state, {"Authorization": "Bearer nonsense"})
    assert sock.protocol == "mqtt"
    await sock.send_bytes(connect(PID, PID, state.secret))
    assert (await sock.receive()).data[3] == 0
    await sock.send_bytes(publish(f"disp/{PID}/up/status", b"x"))
    await until(lambda: state.heard)
    await shut(sock)


async def test_refused_logins_are_counted_against_the_forwarded_address_not_the_proxy(hass, server):
    state = await server(**PROXY)
    for _ in range(5):
        sock = await dial(state, {"X-Forwarded-For": "203.0.113.7"})
        await sock.send_bytes(connect(PID, PID, "nope"))
        assert (await sock.receive()).data == b"\x20\x02\x00\x05"
        await shut(sock)
    with pytest.raises(WSServerHandshakeError) as err:
        await dial(state, {"X-Forwarded-For": "203.0.113.7"})
    assert err.value.status == 429
    other = await dial(state, {"X-Forwarded-For": "203.0.113.8"})  # another address behind the same proxy is not shut
    await other.send_bytes(connect(PID, PID, state.secret))
    assert (await other.receive()).data[3] == 0
    await shut(other)
    assert not hass.http.app[
        KEY_BAN_MANAGER
    ].ip_bans_lookup  # a refusal here is not an HTTP 401: HA's ban stays out of it


async def test_an_address_home_assistant_banned_never_reaches_the_link(hass, server):
    state = await server(**PROXY)
    await hass.http.app[KEY_BAN_MANAGER].async_add_ban(ip_address("203.0.113.9"))
    with pytest.raises(WSServerHandshakeError) as err:
        await dial(state, {"X-Forwarded-For": "203.0.113.9"})
    assert err.value.status == 403
    assert len(state.link.waiting) == 0 and not state.link.live


async def test_a_forwarded_header_from_a_proxy_that_is_not_trusted_is_refused_by_home_assistant(hass, server):
    state = await server(use_x_forwarded_for=True, trusted_proxies=["10.9.9.9"])
    with pytest.raises(WSServerHandshakeError) as err:
        await dial(state, {"X-Forwarded-For": "203.0.113.7"})
    assert err.value.status == 400
    assert len(state.link.waiting) == 0


async def test_a_plain_get_is_a_bad_request_not_a_crash(hass, server, monkeypatch):
    monkeypatch.setattr(wslink_broker, "CONNECT_WITHIN", 0.3)
    state = await server()
    async with ClientSession() as session, session.get(f"http://127.0.0.1:{state.port}{PATH}") as resp:
        assert resp.status == 400
    sock = await dial(state)
    await sock.send_bytes(b"\x10")
    await closed(sock)
    await shut(sock)
