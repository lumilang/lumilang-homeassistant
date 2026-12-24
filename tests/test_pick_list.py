"""The manual panel list: what each line says, who comes first, and who is not listed (HA-92)."""

from __future__ import annotations

from datetime import UTC, datetime
import json
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import seen
from custom_components.lumilang.const import CONF_ANNOUNCE, CONF_PANEL_ID, CONF_TRANSPORT, DOMAIN, TRANSPORT_HA

GLASS = {"w": 800, "h": 480, "dpi": 124, "color": "bw", "touch": False}


def panel(panel_id: str, **changes) -> dict:
    return {"v": 1, "id": panel_id, "model": "esp32s3", "remote": True, "display": GLASS, **changes}


EARLY, LATE, NEVER, ADDED = (panel(f"{name}{'0' * 26}abcd") for name in ("aaaaaa", "bbbbbb", "cccccc", "dddddd"))
ALL = {announce["id"]: announce for announce in (EARLY, LATE, NEVER, ADDED)}


async def open_list(hass, found):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "esp"})
    with patch("custom_components.lumilang.config_flow.collect_announces", return_value=found):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "ha_mqtt"})
    assert result["step_id"] == "pick"
    return result["data_schema"].schema["panel_id"].config["options"]


async def test_the_latest_heard_comes_first_and_the_unheard_last(hass, mqtt_mock):
    """@req HA-92"""
    assert await async_setup_component(hass, DOMAIN, {})  # as the ESP board step does on a first install
    sightings = hass.data[seen.SEEN]
    for announce, hour in ((EARLY, 8), (LATE, 9)):
        with patch.object(seen.dt_util, "utcnow", return_value=datetime(2026, 10, 17, hour, tzinfo=UTC)):
            sightings._on_message(f"disp/{announce['id']}/up/announce", json.dumps(announce), False, "ha_mqtt", None)
    options = await open_list(hass, {announce["id"]: announce for announce in (EARLY, NEVER, LATE)})
    assert [o["value"] for o in options] == [LATE["id"], EARLY["id"], NEVER["id"]]


async def test_a_line_says_the_name_the_size_and_the_end_of_the_id(hass, mqtt_mock):
    """@req HA-92"""
    options = await open_list(
        hass, {EARLY["id"]: panel(EARLY["id"], name="Hall"), NEVER["id"]: {**NEVER, "display": None}}
    )
    assert [o["label"] for o in options] == [
        'Hall, 7.5" (id ending 00abcd)',
        "ESP32S3 (id ending 00abcd)",
    ]


async def test_a_line_named_by_model_and_size_says_the_size_once(hass, mqtt_mock):
    """@req HA-92"""
    options = await open_list(hass, {LATE["id"]: LATE})
    assert [o["label"] for o in options] == ['ESP32S3 7.5" (id ending 00abcd)']


async def test_a_panel_with_an_entry_is_not_listed(hass, mqtt_mock):
    """@req HA-92"""
    MockConfigEntry(
        domain=DOMAIN,
        unique_id=ADDED["id"],
        data={CONF_PANEL_ID: ADDED["id"], CONF_TRANSPORT: TRANSPORT_HA, CONF_ANNOUNCE: ADDED},
    ).add_to_hass(hass)
    options = await open_list(hass, ALL)
    assert ADDED["id"] not in [o["value"] for o in options]
    assert len(options) == 3


async def test_a_panel_display_fleet_drives_is_not_listed(hass, mqtt_mock):
    """@req HA-92 Picking it would let two integrations drive one screen."""
    MockConfigEntry(domain="display_fleet", unique_id=ADDED["id"], data={}).add_to_hass(hass)
    ignored = MockConfigEntry(domain="display_fleet", unique_id=EARLY["id"], source=config_entries.SOURCE_IGNORE)
    ignored.add_to_hass(hass)
    options = await open_list(hass, ALL)
    assert ADDED["id"] not in [o["value"] for o in options]
    assert EARLY["id"] in [o["value"] for o in options], "one display-fleet ignores is not driven there"
    assert len(options) == 3
