"""HA-105: a relay that cannot deliver says so in Repairs, in words a person can act on, and panels keep working.

Silence here would look like a panel fault: screens would stop changing with nothing on the screen or in the
interface to say why.
"""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.wslink_relay import REFUSED, UNREACHABLE

from .conftest import wired
from .wslink_wire import PID, login, publish, until

WAIT = "homeassistant.components.mqtt.async_wait_for_mqtt_client"


def english(key: str) -> dict:
    catalogue = json.loads((Path(__file__).parents[1] / "custom_components/lumilang/strings.json").read_text())
    return catalogue["issues"][key]


@pytest.fixture
async def unreachable(hass, mock_hass_config, mqtt_mock_entry, hass_client_no_auth):
    """Home Assistant's MQTT is set up, and the broker behind it answers nothing when the integration starts."""
    await mqtt_mock_entry()
    with patch(WAIT, return_value=False):
        assert await async_setup_component(hass, DOMAIN, {})
        await hass.async_block_till_done()
    return await wired(hass, hass_client_no_auth)


async def test_a_broker_the_relay_cannot_reach_is_a_repair_and_the_panels_stay_served(hass, unreachable):
    link = unreachable
    sock, _ack = await login(link)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, UNREACHABLE)
    assert issue is not None and issue.severity is ir.IssueSeverity.ERROR
    assert "did not answer" in issue.translation_placeholders["reason"]
    assert "MQTT" in english(UNREACHABLE)["title"] and "MQTT" in english(UNREACHABLE)["description"]

    link.heard.clear()
    await sock.send_bytes(publish(f"disp/{PID}/up/status", b"online", qos=1))
    await until(lambda: link.heard)  # Home Assistant still serves its panels itself
    assert link.heard == [(f"disp/{PID}/up/status", b"online", False)] and not link.broker_relay.on
    await sock.close()


async def test_the_relay_takes_the_route_by_itself_once_the_broker_is_there(hass, unreachable):
    """Nobody has to press anything: the MQTT entry loading again is the retry."""
    link = unreachable
    assert not link.broker_relay.on
    entry = hass.config_entries.async_entries("mqtt")[0]
    assert await hass.config_entries.async_reload(entry.entry_id)  # the broker answers, and the entry reloads
    await hass.async_block_till_done()
    assert link.broker_relay.on and link.broker_relay.reason == ""
    assert ir.async_get(hass).async_get_issue(DOMAIN, UNREACHABLE) is None


async def test_a_broker_that_refuses_a_message_is_a_repair_that_names_why(
    hass, mock_hass_config, mqtt_mock_entry, link
):
    await mqtt_mock_entry()
    await hass.async_block_till_done()
    assert link.broker_relay.on
    refused = HomeAssistantError("not authorised to publish on disp/#")
    with patch("homeassistant.components.mqtt.async_publish", side_effect=refused):
        await link.link.async_publish(f"disp/{PID}/dn/lumilang/patch", b"{}", False, 1)
        await until(lambda: ir.async_get(hass).async_get_issue(DOMAIN, REFUSED) is not None)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, REFUSED)
    assert "not authorised to publish" in issue.translation_placeholders["reason"]
    assert "MQTT" in english(REFUSED)["title"] and english(REFUSED)["description"]

    await link.link.async_publish(f"disp/{PID}/dn/lumilang/patch", b"{}", False, 1)
    await until(lambda: ir.async_get(hass).async_get_issue(DOMAIN, REFUSED) is None)  # cleared when it works again
