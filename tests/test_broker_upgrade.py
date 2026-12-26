"""HA-105 on an installation that already exists: a broker somebody chose is kept, an accepted default is migrated.

A panel set up on Home Assistant's own MQTT reaches the integration through the relay on the same broker and the same
topics, so its entry is left exactly as it is; a panel on a fleet broker with typed credentials keeps that broker and
its own client. A panel that was given a LAN port by an install link cannot find Home Assistant again, and is named.
"""

from __future__ import annotations

import hashlib
from unittest.mock import patch

from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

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
from custom_components.lumilang.wslink import PORT_GONE

from .conftest import ANNOUNCE, fire

FLEET = {"host": "broker.example", "port": 8883, "username": "panels", "password": "typed", "tls": True}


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


async def test_the_panels_that_were_told_a_port_are_named_and_the_setting_is_gone(hass, hass_storage, announce):
    salt, digest = b"\x01" * 16, hashlib.sha256(b"x").digest()
    hass_storage[f"{DOMAIN}.local_broker"] = {"version": 1, "data": {"tcp": True, "port": 1883}}
    hass_storage[f"{DOMAIN}.wslink"] = {
        "version": 1,
        "data": {
            "dfp_link": [salt.hex(), digest.hex(), "panel-from-link"],
            "dfp_lan": [salt.hex(), digest.hex(), "panel-from-lan", "a" * 64],
        },
    }
    for panel_id, login, name in (("panel-from-link", "dfp_link", "Hall"), ("panel-from-lan", "dfp_lan", "Study")):
        MockConfigEntry(
            domain=DOMAIN,
            unique_id=panel_id,
            title=name,
            data={CONF_PANEL_ID: panel_id, CONF_LOGIN: login, CONF_ANNOUNCE: {**announce, "id": panel_id}},
        ).add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, PORT_GONE)
    assert issue is not None and issue.translation_placeholders == {"panels": "Hall"}
    assert f"{DOMAIN}.local_broker" not in hass_storage  # nothing is left that could switch a listener on again


async def test_an_installation_that_never_had_the_port_is_told_nothing(hass, hass_storage, announce):
    hass_storage[f"{DOMAIN}.local_broker"] = {"version": 1, "data": {"tcp": False}}
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, PORT_GONE) is None
