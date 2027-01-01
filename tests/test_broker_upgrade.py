"""HA-109 on an installation that already exists: a broker somebody chose is kept, and its entry is left as it is."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang.const import (
    CONF_ANNOUNCE,
    CONF_BROKER,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    TRANSPORT_FLEET,
    TRANSPORT_HA,
)
from custom_components.lumilang.transport import FleetTransport, HaMqttTransport

from .conftest import ANNOUNCE, fire
from .test_no_listening_port import listening

FLEET = {"host": "broker.example", "port": 8883, "username": "panels", "password": "typed", "tls": True}


async def test_a_panel_on_home_assistants_own_mqtt_stays_there_with_its_entry_untouched(hass, mqtt_mock, entry):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert isinstance(entry.runtime_data.transport, HaMqttTransport)
    assert entry.data[CONF_TRANSPORT] == TRANSPORT_HA  # nobody's stored choice is rewritten
    fire(hass, "up/health", {"version": "0.9.1"}, panel=ANNOUNCE["id"])
    await hass.async_block_till_done()
    assert hass.states.get("sensor.kitchen_panel_firmware").state == "0.9.1"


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


async def test_a_stored_setting_of_an_older_version_opens_no_port(hass, hass_storage, socket_enabled):
    hass_storage[f"{DOMAIN}.local_broker"] = {"version": 1, "data": {"tcp": True, "port": 1883, "moving": ["hall"]}}
    before = listening()
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    assert listening() == before
