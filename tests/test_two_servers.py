"""Panels on the server inside Home Assistant and on Home Assistant's own MQTT server, side by side (HA-109, PROV-5).

Home Assistant reads and writes each server itself. Nothing is passed on from one to the other: a panel, a guest or a
stranger on one can do nothing on the other.
"""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.lumilang import mqtt_codec as codec, seen, wslink
from custom_components.lumilang.config_flow import parse_announce
from custom_components.lumilang.const import (
    CONF_ANNOUNCE,
    CONF_LOGIN,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    TRANSPORT_HA,
    TRANSPORT_WS,
)
from custom_components.lumilang.transport import HaMqttTransport, WsTransport

from .conftest import ANNOUNCE, added, fire
from .wslink_wire import PID, login, publish, until

BROKER_FILES = {"wslink.py", "wslink_broker.py"}


def on_the_built_in_server(hass) -> MockConfigEntry:
    data = {CONF_PANEL_ID: PID, CONF_TRANSPORT: TRANSPORT_WS, CONF_LOGIN: PID, CONF_ANNOUNCE: {**ANNOUNCE, "id": PID}}
    entry = MockConfigEntry(domain=DOMAIN, unique_id=PID, title="Hall panel", data=data)
    entry.add_to_hass(hass)
    return entry


async def test_each_panel_is_driven_over_the_server_it_is_on(hass, mqtt_mock, panel_entry, link):
    ours = on_the_built_in_server(hass)
    assert await hass.config_entries.async_setup(ours.entry_id)
    await hass.async_block_till_done()
    assert isinstance(panel_entry.runtime_data.transport, HaMqttTransport)
    assert isinstance(ours.runtime_data.transport, WsTransport)


async def test_nothing_a_panel_sends_reaches_the_other_server(hass, mqtt_mock, panel_entry, link):
    ours = on_the_built_in_server(hass)
    assert await hass.config_entries.async_setup(ours.entry_id)
    await hass.async_block_till_done()
    link.heard.clear()
    mqtt_mock.async_publish.reset_mock()
    sock, _ack = await login(link)
    for leaf, body in (
        ("status", b"online"),
        ("announce", json.dumps({**ANNOUNCE, "id": PID, "remote": True}).encode()),
    ):
        await sock.send_bytes(publish(f"disp/{PID}/up/{leaf}", body, qos=1))
    await until(lambda: len([1 for topic, _p, _r in link.heard if "/up/" in topic]) == 2)
    fire(hass, "up/status", "online")  # the panel on Home Assistant's own server
    fire(hass, "up/health", {"version": "0.9.1"})
    async_fire_mqtt_message(hass, f"disp/{PID}/up/status", "offline")  # and somebody there who names ours
    await hass.async_block_till_done()
    await sock.close()
    assert not [call for call in mqtt_mock.async_publish.call_args_list if PID in call.args[0]]
    assert not [topic for topic, _p, _r in link.heard if not topic.startswith(f"disp/{PID}/")]
    assert (f"disp/{PID}/up/status", b"offline", False) not in link.heard
    assert ours.runtime_data.data.online


async def test_nothing_home_assistant_sends_one_panel_reaches_the_other_server(hass, mqtt_mock, panel_entry, link):
    ours = on_the_built_in_server(hass)
    assert await hass.config_entries.async_setup(ours.entry_id)
    await hass.async_block_till_done()
    link.heard.clear()
    mqtt_mock.async_publish.reset_mock()
    await panel_entry.runtime_data.transport.async_publish("disp/disp-b2/dn/ctrl/x", "theirs")
    assert not [topic for topic, _p, _r in link.heard if "disp-b2" in topic]
    mqtt_mock.async_publish.reset_mock()
    await ours.runtime_data.transport.async_publish(f"disp/{PID}/dn/ctrl/x", "ours")
    assert not mqtt_mock.async_publish.called and (f"disp/{PID}/dn/ctrl/x", b"ours", False) in link.heard


async def test_a_panel_on_home_assistants_own_server_waits_for_the_persons_add(hass, mqtt_mock):
    """PROV-5: it shows up by itself and is added by a press, whatever it says about itself."""
    assert await async_setup_component(hass, DOMAIN, {})
    fire(hass, "up/announce", {**ANNOUNCE, "remote": True, "claim": "x"})
    await hass.async_block_till_done()
    assert not added(hass)
    (flow,) = [one for one in hass.config_entries.flow.async_progress() if one["handler"] == DOMAIN]
    assert flow["step_id"] == "confirm" and flow["context"]["source"] == config_entries.SOURCE_MQTT
    result = await hass.config_entries.flow.async_configure(flow["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["data"][CONF_TRANSPORT] == TRANSPORT_HA


def test_home_assistants_mqtt_finds_these_panels():
    manifest = json.loads((Path(wslink.__file__).parent / "manifest.json").read_text())
    assert manifest["mqtt"] == ["disp/+/up/announce"]


# --- what a panel names never ends a connection ---------------------------------------------------------------------

BAD_TOPICS = (
    "dn/out/a\x01b",
    "dn/out/a\x00",
    "dn/out/+",
    "dn/out/#",
    "dn/out/\ud800",
    "dn/out/a\x7f",
    "dn/out//",
    "x" * 70,
)


@pytest.mark.parametrize("leaf", BAD_TOPICS, ids=ascii)
async def test_a_topic_a_server_would_hang_up_over_is_never_sent(hass, mqtt_mock, leaf):
    """The audit's finding: one name with a control character in it ended the connection of every MQTT device."""
    with pytest.raises(HomeAssistantError) as refused:
        await HaMqttTransport(hass).async_publish(f"disp/disp-b2/{leaf}", "x")
    assert refused.value.translation_key == "topic_refused" and not mqtt_mock.async_publish.called


@pytest.mark.parametrize("panel_id", ["a\x01b", "a\x00", "a b", "+", "é", "x" * 65, ""], ids=ascii)
def test_an_announce_under_an_id_that_makes_no_topic_is_no_panel(panel_id):
    assert parse_announce(f"disp/{panel_id}/up/announce", json.dumps({**ANNOUNCE, "id": panel_id})) is None


async def test_a_panel_under_such_an_id_is_in_no_list(hass, mqtt_mock, broker):
    """Added from there, Home Assistant would subscribe under it on the person's server."""
    sightings = hass.data[seen.SEEN]
    for panel_id in ("a\x01b", "a b", "x" * 65, "+"):
        said = json.dumps({**ANNOUNCE, "id": panel_id, "remote": True})
        sightings._on_message(f"disp/{panel_id}/up/announce", said, False, TRANSPORT_HA, None)
    assert not sightings._seen


def test_the_built_in_server_passes_on_no_control_character():
    assert codec.publishable("disp/a/up/status")
    for topic in ("disp/a/up/\x01", "disp/a/up/\x7f", "disp/a/up/\u0085", "", "$SYS/x", "disp/+/up"):
        assert not codec.publishable(topic)


async def test_an_output_a_panel_names_with_a_control_character_is_left_out(hass, mqtt_mock, panel_entry):
    fire(hass, "up/out", {"v": 1, "out": {"relay1": {"k": "relay", "on": 0}, "re\x01lay": {"k": "relay", "on": 0}}})
    await hass.async_block_till_done()
    assert list(panel_entry.runtime_data.data.outputs) == ["relay1"]


# --- one place each -------------------------------------------------------------------------------------------------


def test_nothing_can_turn_a_listening_port_on_again():
    """The old port opens for the panels an update found on it and for nothing else: no setting, no verb, no page."""
    integration = Path(wslink.__file__).parent
    source = "".join((integration / name).read_text(encoding="utf-8") for name in sorted(BROKER_FILES))
    for forbidden in ("async_enable_tcp", "async_disable_tcp", "create_server", "socket("):
        assert forbidden not in source, forbidden
    for path in integration.glob("*.py"):  # only the broker's own files know the old port at all
        text = path.read_text(encoding="utf-8")
        assert path.name in BROKER_FILES or ("async_start_tcp" not in text and "tcp_port" not in text), path.name


async def test_no_repair_asks_for_mqtt_when_no_panel_is_on_it(hass, link):
    ours = on_the_built_in_server(hass)
    assert await hass.config_entries.async_setup(ours.entry_id)
    assert ir.async_get(hass).async_get_issue(DOMAIN, "mqtt_missing") is None
