"""A panel announcing on Home Assistant's broker is proposed with a readable name, however discovery went before."""

from __future__ import annotations

import json
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.lumilang.config_flow import _async_label, collect_announces
from custom_components.lumilang.const import CONF_ANNOUNCE, CONF_PANEL_ID, CONF_TRANSPORT, DOMAIN, TRANSPORT_HA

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


def announce_soon(hass, payload=TRMNL, topic=f"disp/{IDENT}/up/announce", delay=0.1) -> None:
    hass.loop.call_later(delay, lambda: async_fire_mqtt_message(hass, topic, json.dumps(payload), retain=True))


def suggested(result, key: str):
    """The value a form fills into its field."""
    return next(k.description["suggested_value"] for k in result["data_schema"].schema if k == key)


async def start_user(hass):
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})


async def test_the_add_dialog_lists_waiting_panels_without_the_menu(hass, mqtt_mock):
    """@req HA-90"""
    announce_soon(hass)
    result = await start_user(hass)
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "pick"
    options = result["data_schema"].schema["panel_id"].config["options"]
    assert [o["value"] for o in options] == [IDENT, "other"]
    assert result["data_schema"]({}) == {"panel_id": IDENT}, "the panel waiting is chosen already"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"panel_id": IDENT})
    assert result["step_id"] == "confirm"
    assert suggested(result, "name") == 'ESP32S3 7.5"', "the name is filled in, not the id"
    with patch("custom_components.lumilang.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["title"] == 'ESP32S3 7.5"'


async def test_the_other_ways_to_add_stay_one_choice_away(hass, mqtt_mock):
    announce_soon(hass)
    result = await start_user(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"panel_id": "other"})
    assert result["type"] is FlowResultType.MENU and result["menu_options"] == ["virtual", "esp", "fleet", "link"]


async def test_nothing_waiting_is_the_menu(hass, mqtt_mock):
    result = await start_user(hass)
    assert result["type"] is FlowResultType.MENU and result["menu_options"] == ["virtual", "esp", "fleet", "link"]


async def test_a_panel_already_added_is_not_listed(hass, mqtt_mock):
    MockConfigEntry(
        domain=DOMAIN,
        unique_id=IDENT,
        data={CONF_PANEL_ID: IDENT, CONF_TRANSPORT: TRANSPORT_HA, CONF_ANNOUNCE: TRMNL},
    ).add_to_hass(hass)
    announce_soon(hass)
    result = await start_user(hass)
    assert result["type"] is FlowResultType.MENU


async def test_without_mqtt_the_add_dialog_is_the_menu(hass):
    result = await start_user(hass)
    assert result["type"] is FlowResultType.MENU


class Announces:
    """A transport that delivers what it is given, as a broker replays its retained messages."""

    def __init__(self, *messages: tuple[str, str]) -> None:
        self.messages = messages

    async def async_subscribe(self, _topic, callback):
        for topic, payload in self.messages:
            callback(topic, payload, True)
        return lambda: None


async def test_an_announce_that_cannot_be_read_is_never_proposed():
    good = json.dumps(TRMNL)
    found = await collect_announces(
        Announces(
            (f"disp/{IDENT}/up/announce", good),
            ("disp/a/up/announce", "{"),
            ("disp/b/up/announce", json.dumps({**TRMNL, "id": "other"})),
            ("disp/c/up/announce", json.dumps({**TRMNL, "id": "c", "v": 2})),
            ("disp/d/up/health", good),
            ("disp/e/up/announce", ""),
        ),
        seconds=0,
    )
    assert list(found) == [IDENT]


async def test_a_panel_added_by_hand_and_removed_is_offered_again(hass, mqtt_mock):
    """@req HA-90 Home Assistant keeps each topic's last payload; a discovery key makes it offer the panel again."""
    async_fire_mqtt_message(hass, f"disp/{IDENT}/up/announce", json.dumps(TRMNL), retain=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    (card,) = hass.config_entries.flow.async_progress()
    announce_soon(hass)
    with (
        patch("custom_components.lumilang.async_setup_entry", return_value=True),
        patch("custom_components.lumilang.async_unload_entry", return_value=True),
    ):
        result = await start_user(hass)
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"panel_id": IDENT})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        assert result["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done(wait_background_tasks=True)
        assert not hass.config_entries.flow.async_progress(), f"the card {card['flow_id']} ends with the entry"
        await hass.config_entries.async_remove(result["result"].entry_id)
        await hass.async_block_till_done(wait_background_tasks=True)
    (again,) = hass.config_entries.flow.async_progress()
    assert again["context"]["unique_id"] == IDENT and again["step_id"] == "confirm"


async def test_a_panel_is_called_by_what_it_announces(hass):
    """@req HA-90 The name, else the board's catalogue name, else model and size; never the id."""
    label = lambda **changes: _async_label(hass, {**TRMNL, **changes})  # noqa: E731
    assert await label(name="Hall") == "Hall"
    assert await label(board="dlc35010r") == 'CrowPanel ESP32 Terminal 3.5"'
    assert await label() == 'ESP32S3 7.5"', "a board outside the catalogue: model and size, 800x480 at 124 dpi"
    assert await label(board=None, display=None) == "ESP32S3"
    assert await label(board=None, model=None, display=None) == "LumiLang panel"


async def test_an_ignored_panel_picked_by_hand_is_added(hass, mqtt_mock):
    MockConfigEntry(domain=DOMAIN, unique_id=IDENT, source=config_entries.SOURCE_IGNORE, data={}).add_to_hass(hass)
    announce_soon(hass)
    result = await start_user(hass)
    assert result["step_id"] == "pick"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"panel_id": IDENT})
    assert result["step_id"] == "confirm"
    with patch("custom_components.lumilang.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_an_ignored_panel_is_not_proposed_by_discovery(hass, mqtt_mock):
    MockConfigEntry(domain=DOMAIN, unique_id=IDENT, source=config_entries.SOURCE_IGNORE, data={}).add_to_hass(hass)
    async_fire_mqtt_message(hass, f"disp/{IDENT}/up/announce", json.dumps(TRMNL), retain=True)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert not hass.config_entries.flow.async_progress()
