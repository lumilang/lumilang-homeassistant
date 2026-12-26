"""HA-105 and HA-108 on an installation that already exists: a broker somebody chose is kept, an accepted default is
migrated, and the port an older version listened on stays open for the panels that were on it and for nothing else.

A panel set up on Home Assistant's own MQTT reaches the integration through the relay on the same broker and the same
topics, so its entry is left exactly as it is; a panel on a fleet broker with typed credentials keeps that broker and
its own client. A panel on the old LAN port keeps it until it signs in over the WebSocket; then the port closes for
good. Today's firmware takes no new address over its connection, so nothing hurries it.
"""

from __future__ import annotations

import asyncio
import hashlib
import socket
from unittest.mock import patch

from homeassistant.helpers import issue_registry as ir
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import wslink
from custom_components.lumilang.const import (
    CONF_ANNOUNCE,
    CONF_BROKER,
    CONF_LOGIN,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    TRANSPORT_FLEET,
    TRANSPORT_HA,
)
from custom_components.lumilang.transport import FleetTransport, WsTransport
from custom_components.lumilang.wslink import OLD_PORT_OPEN

from .conftest import ANNOUNCE, fire
from .wslink_wire import CONNACK_OK, CONNACK_REFUSED, connect, dial, on_the_old_port, until

FLEET = {"host": "broker.example", "port": 8883, "username": "panels", "password": "typed", "tls": True}
ON_THE_PORT = "dfp_onport0011223344"  # the login of a panel an install link put on the old port
LAN_PANEL = "dfp_onlan00112233445"  # one that joined on the network, so it holds a pairing key and moves by itself
SECRET = "the-secret-a-0-3-0-install-link-carried"
SALT, DIGEST = b"\x01" * 16, hashlib.sha256(b"\x01" * 16 + SECRET.encode()).digest()  # as Secrets stores it


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def installed(hass, hass_storage, announce, *, port: int, moving: list[str] | None = None, tcp: bool = True) -> None:
    """A 0.3.0 installation's own storage: the listener's setting, the logins it minted and the panels' entries."""
    setting: dict = {"tcp": tcp}
    if tcp:
        setting["port"] = port
    if moving is not None:
        setting["moving"] = moving
    hass_storage[f"{DOMAIN}.local_broker"] = {"version": 1, "data": setting}
    hass_storage[f"{DOMAIN}.wslink"] = {
        "version": 1,
        "data": {
            ON_THE_PORT: [SALT.hex(), DIGEST.hex(), "panel-from-link"],
            LAN_PANEL: [SALT.hex(), DIGEST.hex(), "panel-from-lan", "a" * 64],
        },
    }
    for panel_id, login, name in (("panel-from-link", ON_THE_PORT, "Hall"), ("panel-from-lan", LAN_PANEL, "Study")):
        MockConfigEntry(
            domain=DOMAIN,
            unique_id=panel_id,
            title=name,
            data={CONF_PANEL_ID: panel_id, CONF_LOGIN: login, CONF_ANNOUNCE: {**announce, "id": panel_id}},
        ).add_to_hass(hass)


def kept(hass_storage) -> dict:
    return hass_storage[f"{DOMAIN}.local_broker"]["data"]


async def test_a_panel_on_home_assistants_own_mqtt_runs_on_the_relay_with_its_entry_untouched(hass, mqtt_mock, entry):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert isinstance(entry.runtime_data.transport, WsTransport)
    assert entry.data[CONF_TRANSPORT] == TRANSPORT_HA  # nobody's stored choice is rewritten
    fire(hass, "up/health", {"version": "0.9.1"}, panel=ANNOUNCE["id"])
    await hass.async_block_till_done()
    assert hass.states.get("sensor.kitchen_panel_firmware").state == "0.9.1"  # heard over the relay


async def test_a_fleet_broker_with_typed_credentials_is_kept_exactly(hass, announce):
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=announce["id"],
        title=announce["name"],
        data={
            CONF_PANEL_ID: announce["id"],
            CONF_TRANSPORT: TRANSPORT_FLEET,
            CONF_ANNOUNCE: announce,
            CONF_BROKER: dict(FLEET),
        },
    )
    entry.add_to_hass(hass)
    with patch.object(FleetTransport, "async_connect", return_value=None):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert isinstance(entry.runtime_data.transport, FleetTransport)
    assert entry.data[CONF_BROKER] == FLEET and entry.data[CONF_TRANSPORT] == TRANSPORT_FLEET


async def test_an_installation_that_never_had_the_port_opens_none(hass, hass_storage, serving):
    hass_storage[f"{DOMAIN}.local_broker"] = {"version": 1, "data": {"tcp": False}}
    state = await serving()
    assert state.link.tcp_port == 0 and not state.link.moving
    assert ir.async_get(hass).async_get_issue(DOMAIN, OLD_PORT_OPEN) is None


async def test_an_installation_whose_panels_have_all_moved_closes_the_port_for_good(hass, hass_storage, serving):
    port = free_port()
    hass_storage[f"{DOMAIN}.local_broker"] = {"version": 1, "data": {"tcp": True, "port": port, "moving": []}}
    state = await serving()
    assert state.link.tcp_port == 0
    assert kept(hass_storage) == {"tcp": False}  # and a restart reads that, whatever the panels do


async def test_the_old_port_carries_its_own_panels_and_turns_everyone_else_away(hass, hass_storage, announce, serving):
    port = free_port()
    installed(hass, hass_storage, announce, port=port)
    state = await serving()
    assert state.link.tcp_port == port and state.link.moving == {"panel-from-link", "panel-from-lan"}
    assert kept(hass_storage)["moving"] == ["panel-from-lan", "panel-from-link"]  # written before the port opened
    signed_in = await on_the_old_port(port, connect("panel-from-link", ON_THE_PORT, SECRET))
    assert signed_in.startswith(CONNACK_OK) and signed_in.endswith(b"<open>")  # it stays on, as it was before
    fresh = await state.secrets.async_mint("dfp_newcomer001122334")
    refused = (
        connect("newcomer", "dfp_newcomer001122334", fresh),  # a panel added after the update
        connect("a-joining-panel", "guest", None),  # and nothing may be paired there
    )
    for packet in refused:
        assert await on_the_old_port(port, packet) == CONNACK_REFUSED


async def test_a_panel_seen_over_the_websocket_gives_up_the_port_and_the_last_one_closes_it(
    hass, hass_storage, announce, serving
):
    port = free_port()
    installed(hass, hass_storage, announce, port=port, moving=["panel-from-link"])
    state = await serving()
    assert state.link.tcp_port == port
    secret = await state.secrets.async_mint(ON_THE_PORT)  # the same login, over the WebSocket now
    stream = await dial(state)
    stream.write(connect("panel-from-link", ON_THE_PORT, secret))
    assert await stream.read() == CONNACK_OK
    await until(lambda: kept(hass_storage) == {"tcp": False})
    assert state.link.tcp_port == 0 and not state.link.moving
    with pytest.raises(OSError):  # nothing listens there any more
        await asyncio.open_connection("127.0.0.1", port)


async def test_a_restart_in_the_middle_of_the_move_keeps_the_panel_that_is_left(hass, hass_storage, announce, serving):
    port = free_port()
    installed(hass, hass_storage, announce, port=port, moving=["panel-from-lan"])  # the other one moved before
    state = await serving()
    assert state.link.moving == {"panel-from-lan"}
    assert await on_the_old_port(port, connect("panel-from-link", ON_THE_PORT, SECRET)) == CONNACK_REFUSED


async def test_a_panel_removed_in_home_assistant_no_longer_holds_the_port_open(hass, hass_storage, announce, serving):
    port = free_port()
    installed(hass, hass_storage, announce, port=port, moving=["panel-from-link"])
    state = await serving()
    assert state.link.tcp_port == port
    await wslink.async_revoke(hass, "panel-from-link")
    await until(lambda: kept(hass_storage) == {"tcp": False})
    assert state.link.tcp_port == 0


async def test_only_the_panels_that_cannot_move_by_themselves_are_named(hass, hass_storage, announce, serving):
    port = free_port()
    installed(hass, hass_storage, announce, port=port)
    await serving()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, OLD_PORT_OPEN)
    assert issue is not None  # the panel that joined on the network looks for its server by itself
    assert issue.translation_placeholders == {"panels": "Hall", "port": str(port)}


async def test_a_port_another_program_holds_leaves_the_panels_recorded(hass, hass_storage, announce, serving):
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        port = taken.getsockname()[1]
        hass_storage[f"{DOMAIN}.local_broker"] = {"version": 1, "data": {"tcp": True, "port": port}}
        installed(hass, hass_storage, announce, port=port)
        state = await serving()
    assert state.link.tcp_port == 0  # it is not open, and no panel is written off for it
    assert kept(hass_storage)["moving"] == ["panel-from-lan", "panel-from-link"]
