"""HA-142: two waiting panels of one model without names have cards that tell them apart."""

from __future__ import annotations

import json

from homeassistant import config_entries
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo

from custom_components.lumilang.config_flow import _card_title
from custom_components.lumilang.const import DOMAIN

from .conftest import ANNOUNCE


def unnamed(panel_id: str) -> dict:
    return {k: v for k, v in ANNOUNCE.items() if k != "name"} | {"id": panel_id}


async def test_two_unnamed_panels_of_one_model_have_cards_with_their_own_mark(hass, mqtt_mock):
    titles = []
    for panel_id in ("disp-aaaa1111", "disp-bbbb2222"):
        info = MqttServiceInfo(
            topic=f"disp/{panel_id}/up/announce",
            payload=json.dumps(unnamed(panel_id)),
            qos=1,
            retain=True,
            subscribed_topic="disp/+/up/announce",
            timestamp=0,
        )
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_MQTT}, data=info
        )
        titles.append(hass.config_entries.flow.async_get(result["flow_id"])["context"]["title_placeholders"]["name"])
    assert titles[0] != titles[1]
    assert titles[0].endswith("(1111)") and titles[1].endswith("(2222)")


def test_a_named_panel_keeps_its_name():
    assert _card_title("Kitchen panel", ANNOUNCE) == "Kitchen panel"


async def test_a_panel_found_on_the_lan_has_a_card_with_its_own_mark(hass, mqtt_mock):
    titles = []
    for panel_id in ("disp-aaaa1111", "disp-bbbb2222"):
        result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_INTEGRATION_DISCOVERY},
            data={"lan": unnamed(panel_id)},
        )
        titles.append(hass.config_entries.flow.async_get(result["flow_id"])["context"]["title_placeholders"]["name"])
    assert titles[0].endswith("(1111)") and titles[1].endswith("(2222)")
