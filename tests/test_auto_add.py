"""A new panel announcing on Home Assistant's own broker is added without a dialog, and what limits that."""

from __future__ import annotations

import json
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.lumilang.ai import SETTINGS, Settings
from custom_components.lumilang.config_flow import AUTO_ADDED
from custom_components.lumilang.const import (
    AUTO_ADD_PER_HOUR,
    CONF_ANNOUNCE,
    CONF_ASK_BEFORE_ADDING,
    CONF_BROKER,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    INSTALLS_KEY,
    TRANSPORT_HA,
)

IDENT = "0123456789abcdef0123456789abcdef"
TRMNL = {
    "v": 1,
    "id": IDENT,
    "account": "admin",
    "ident": IDENT,
    "model": "esp32s3",
    "board": "trmnl_og_75",
    "fw": "0.9.1",
    "lumilang": 1,
    "remote": True,
    "display": {"w": 800, "h": 480, "dpi": 124, "color": "bw", "touch": False},
}


@pytest.fixture(autouse=True)
def ask_first():
    """The shipped default: the conftest's switch-off does not apply here."""


NOTIFY = "homeassistant.components.persistent_notification.async_create"


def info(announce, topic=None, retain=False) -> MqttServiceInfo:
    return MqttServiceInfo(
        topic=topic or f"disp/{announce['id']}/up/announce",
        payload=announce if isinstance(announce, str) else json.dumps(announce),
        qos=1,
        retain=retain,
        subscribed_topic="disp/+/up/announce",
        timestamp=0,
    )


async def discover(hass, announce, source=config_entries.SOURCE_MQTT, data=None):
    with patch("custom_components.lumilang.async_setup_entry", return_value=True):
        return await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": source}, data=data if data is not None else info(announce)
        )


async def test_a_new_panel_is_added_named_and_announced(hass, mqtt_mock):
    """@req HA-91"""
    with patch(NOTIFY) as notify:
        result = await discover(hass, TRMNL)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == 'ESP32S3 7.5"', "named from its model and size, not its id"
    assert result["data"]["panel_id"] == IDENT and result["data"]["transport"] == TRANSPORT_HA
    message = notify.call_args.args[1]
    assert 'ESP32S3 7.5" was added' in message and "pencil" in message, "says what, and how to rename it"


async def test_three_panels_of_one_model_are_numbered_apart(hass, mqtt_mock):
    with patch(NOTIFY):
        first = await discover(hass, TRMNL)
        second = await discover(hass, {**TRMNL, "id": "fedcba9876543210fedcba98765432ff", "ident": "x"})
        third = await discover(hass, {**TRMNL, "id": "0123456789abcdef0123456789abcd32", "ident": "y"})
    assert [first["title"], second["title"], third["title"]] == ['ESP32S3 7.5"', 'ESP32S3 7.5" 2', 'ESP32S3 7.5" 3']


async def test_it_works_through_home_assistants_own_discovery(hass, mqtt_mock):
    with patch("custom_components.lumilang.async_setup_entry", return_value=True), patch(NOTIFY):
        async_fire_mqtt_message(hass, f"disp/{IDENT}/up/announce", json.dumps(TRMNL), retain=False)
        await hass.async_block_till_done(wait_background_tasks=True)
    (entry,) = hass.config_entries.async_entries(DOMAIN)
    assert entry.unique_id == IDENT and not hass.config_entries.flow.async_progress()


async def test_an_announce_replayed_from_the_broker_waits_for_its_card(hass, mqtt_mock):
    """@req HA-91 A retained announce may be stale or left by anyone."""
    result = await discover(hass, TRMNL, data=info(TRMNL, retain=True))
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "confirm"
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_switched_off_the_panel_waits_for_its_card(hass, mqtt_mock):
    hass.data[SETTINGS] = settings = Settings(hass)
    await settings.async_set(**{CONF_ASK_BEFORE_ADDING: True})
    with patch(NOTIFY) as notify:
        result = await discover(hass, TRMNL)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "confirm"
    assert not hass.config_entries.async_entries(DOMAIN) and not notify.called


async def test_the_setting_counts_before_the_integration_is_set_up(hass, hass_storage, mqtt_mock):
    """@req HA-91 A person who turned it off and removed every panel is still asked."""
    hass_storage["lumilang.settings"] = {
        "version": 1,
        "minor_version": 1,
        "key": "lumilang.settings",
        "data": {CONF_ASK_BEFORE_ADDING: True},
    }
    result = await discover(hass, TRMNL)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "confirm"


async def test_a_panel_already_added_is_not_added_again(hass, mqtt_mock):
    MockConfigEntry(
        domain=DOMAIN,
        unique_id=IDENT,
        data={CONF_PANEL_ID: IDENT, CONF_TRANSPORT: TRANSPORT_HA, CONF_ANNOUNCE: TRMNL},
    ).add_to_hass(hass)
    with patch(NOTIFY) as notify:
        result = await discover(hass, TRMNL)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"
    assert len(hass.config_entries.async_entries(DOMAIN)) == 1 and not notify.called


async def test_an_ignored_panel_stays_ignored(hass, mqtt_mock):
    MockConfigEntry(domain=DOMAIN, unique_id=IDENT, source=config_entries.SOURCE_IGNORE, data={}).add_to_hass(hass)
    result = await discover(hass, TRMNL)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "already_configured"


async def test_a_malformed_announce_adds_nothing(hass, mqtt_mock):
    with patch(NOTIFY) as notify:
        for bad in ("", "{", json.dumps({**TRMNL, "v": 2}), json.dumps({**TRMNL, "id": "other"}), "[]"):
            result = await discover(hass, bad, data=info(bad, topic=f"disp/{IDENT}/up/announce"))
            assert result["type"] is FlowResultType.ABORT and result["reason"] == "invalid_discovery_info"
        wrong_topic = await discover(hass, TRMNL, data=info(TRMNL, topic=f"disp/{IDENT}/up/health"))
    assert wrong_topic["reason"] == "invalid_discovery_info"
    assert not hass.config_entries.async_entries(DOMAIN) and not notify.called


async def test_a_panel_that_cannot_be_driven_waits_for_its_card(hass, mqtt_mock):
    for announce in ({**TRMNL, "remote": False}, {k: v for k, v in TRMNL.items() if k != "remote"}):
        result = await discover(hass, announce)
        assert result["type"] is FlowResultType.FORM and result["step_id"] == "confirm"
        hass.config_entries.flow.async_abort(result["flow_id"])
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_a_panel_waiting_for_its_install_link_is_left_to_the_link(hass, mqtt_mock):
    class Installs:
        def is_reserved(self, panel_id: str) -> bool:
            return True

    hass.data[INSTALLS_KEY] = Installs()
    result = await discover(hass, TRMNL)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "awaiting_claim"
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_a_panel_on_a_fleet_broker_is_never_added_unasked(hass, mqtt_mock):
    broker = {"host": "fleet.example", "port": 1883, "username": "", "password": "", "tls": False}
    result = await discover(
        hass,
        TRMNL,
        source=config_entries.SOURCE_INTEGRATION_DISCOVERY,
        data={CONF_ANNOUNCE: TRMNL, CONF_BROKER: broker},
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "confirm"
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_a_flood_of_announces_stops_at_the_hourly_limit(hass, mqtt_mock):
    results = []
    with patch(NOTIFY):
        for number in range(AUTO_ADD_PER_HOUR + 2):
            panel_id = f"{number:032x}"
            results.append(await discover(hass, {**TRMNL, "id": panel_id, "ident": panel_id}))
    kinds = [result["type"] for result in results]
    assert kinds[:AUTO_ADD_PER_HOUR] == [FlowResultType.CREATE_ENTRY] * AUTO_ADD_PER_HOUR
    assert kinds[AUTO_ADD_PER_HOUR:] == [FlowResultType.FORM] * 2, "the rest wait as cards"
    hass.data[AUTO_ADDED] = [moment - 3601 for moment in hass.data[AUTO_ADDED]]
    with patch(NOTIFY):
        again = await discover(hass, {**TRMNL, "id": "f" * 32, "ident": "f" * 32})
    assert again["type"] is FlowResultType.CREATE_ENTRY, "an hour later it adds again"


async def test_the_option_is_on_by_default_and_can_be_turned_off(hass, mqtt_mock):
    hass.data[SETTINGS] = Settings(hass)
    entry = MockConfigEntry(domain=DOMAIN, unique_id="p", data={CONF_PANEL_ID: "p", CONF_TRANSPORT: TRANSPORT_HA})
    entry.add_to_hass(hass)
    menu = await hass.config_entries.options.async_init(entry.entry_id)
    assert "adding" in menu["menu_options"]
    form = await hass.config_entries.options.async_configure(menu["flow_id"], {"next_step_id": "adding"})
    (field,) = form["data_schema"].schema
    assert field.description["suggested_value"] is True, "on by default"
    await hass.config_entries.options.async_configure(form["flow_id"], {"automatic": False})
    assert hass.data[SETTINGS].data[CONF_ASK_BEFORE_ADDING] is True
    menu = await hass.config_entries.options.async_init(entry.entry_id)
    form = await hass.config_entries.options.async_configure(menu["flow_id"], {"next_step_id": "adding"})
    assert next(iter(form["data_schema"].schema)).description["suggested_value"] is False
    await hass.config_entries.options.async_configure(form["flow_id"], {"automatic": True})
    assert CONF_ASK_BEFORE_ADDING not in hass.data[SETTINGS].data, "on again: the stored word is gone"


async def test_a_panel_display_fleet_drives_is_neither_added_nor_offered(hass, mqtt_mock):
    """@req HA-91 Both integrations hear disp/+/up/announce on one broker; only one may drive a screen."""
    MockConfigEntry(domain="display_fleet", unique_id=IDENT, data={}).add_to_hass(hass)
    with patch(NOTIFY) as notify:
        result = await discover(hass, TRMNL)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "held_by_predecessor"
    assert not hass.config_entries.async_entries(DOMAIN) and not notify.called
