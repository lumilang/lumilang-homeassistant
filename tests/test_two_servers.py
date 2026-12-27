"""Panels on the server inside Home Assistant and on Home Assistant's own MQTT server, side by side (HA-109, PROV-5).

Home Assistant reads and writes each server itself. Nothing is passed on from one to the other: a panel, a guest or a
stranger on one can do nothing on the other.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.lumilang import config_flow, discovery_lan, mqtt_codec as codec, seen, wslink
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
from .test_lan_join import NEW, _try, cards, guest  # noqa: F401  (guest: the fixture)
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


# --- a panel that leaves the person's own server for the code on its glass (PROV-5, SEC-36) ---------------------------


async def _on_the_persons_server(hass) -> str:
    """Its card from Home Assistant's own MQTT."""
    async_fire_mqtt_message(hass, f"disp/{NEW}/up/announce", json.dumps({**ANNOUNCE, "id": NEW, "remote": True}))
    await hass.async_block_till_done()
    (flow,) = cards(hass)
    assert (flow["step_id"], flow["context"]["source"]) == ("confirm", config_entries.SOURCE_MQTT)
    return flow["flow_id"]


async def _shows_a_code(hass, guest) -> Any:  # noqa: F811
    panel = await guest()
    await panel.open()
    await panel.join()
    await until(lambda: hass.data[discovery_lan.LAN].showing())
    await hass.async_block_till_done()
    return panel


async def test_its_code_card_takes_the_place_of_the_servers(hass, mqtt_mock, broker, guest):  # noqa: F811
    await _on_the_persons_server(hass)
    panel = await _shows_a_code(hass, guest)
    (flow,) = cards(hass)
    assert flow["step_id"] == "join"
    result, _body = await _try(hass, flow["flow_id"], panel.code, panel)
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["data"][CONF_TRANSPORT] == TRANSPORT_WS
    assert result["data"][CONF_LOGIN] and not cards(hass)


async def test_back_on_its_server_it_is_offered_again(hass, mqtt_mock, broker, guest):  # noqa: F811
    """Home Assistant's MQTT opens no second card for an announce it has read before."""
    await _on_the_persons_server(hass)
    panel = await _shows_a_code(hass, guest)
    await panel.close()
    async_fire_mqtt_message(hass, f"disp/{NEW}/up/status", "offline")  # its will: it left that server
    hass.data[discovery_lan.LAN].drop(NEW)
    await hass.async_block_till_done()
    assert not cards(hass)
    async_fire_mqtt_message(hass, f"disp/{NEW}/up/announce", json.dumps({**ANNOUNCE, "id": NEW, "remote": True}))
    await hass.async_block_till_done()
    assert [flow["step_id"] for flow in cards(hass)] == ["confirm"]


@pytest.mark.parametrize("ends", ["drop", "_lapse"])
async def test_back_on_its_server_before_its_code_is_over_it_is_offered_again(hass, mqtt_mock, broker, guest, ends):  # noqa: F811
    """A power cut: it is announced there while its code's card still stands, and that card ends later."""
    await _on_the_persons_server(hass)
    panel = await _shows_a_code(hass, guest)
    await panel.close()
    async_fire_mqtt_message(hass, f"disp/{NEW}/up/announce", json.dumps({**ANNOUNCE, "id": NEW, "remote": True}))
    await hass.async_block_till_done()
    assert [flow["step_id"] for flow in cards(hass)] == ["join"]
    lan = hass.data[discovery_lan.LAN]
    if ends == "_lapse":  # its code ran out: the card outlives it by a window
        lan._lapse(NEW)
        lan._forget_lapsed(NEW)
    else:
        lan.drop(NEW)
    await hass.async_block_till_done()
    assert [flow["step_id"] for flow in cards(hass)] == ["confirm"]


async def test_a_guest_under_its_id_does_not_take_its_card_away(hass, mqtt_mock, broker, guest):  # noqa: F811
    """The panel never left its server and sends nothing more; it is offered again unless that server says it is off."""
    await _on_the_persons_server(hass)
    for status, left in (("online", ["confirm"]), ("offline", [])):
        async_fire_mqtt_message(hass, f"disp/{NEW}/up/status", status)
        stranger = await _shows_a_code(hass, guest)
        assert [flow["step_id"] for flow in cards(hass)] == ["join"]
        await stranger.close()
        hass.data[discovery_lan.LAN].drop(NEW)
        await hass.async_block_till_done()
        assert [flow["step_id"] for flow in cards(hass)] == left


async def test_a_card_a_person_has_opened_is_not_closed(hass, mqtt_mock, broker, guest):  # noqa: F811
    flow_id = await _on_the_persons_server(hass)
    await hass.config_entries.flow.async_configure(flow_id)  # what opening it does
    panel = await _shows_a_code(hass, guest)
    result = await hass.config_entries.flow.async_configure(flow_id, {"name": "Hall"})
    assert result["step_id"] == "join" and not added(hass)
    result, _body = await _try(hass, flow_id, panel.code, panel)
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["data"][CONF_TRANSPORT] == TRANSPORT_WS


async def test_its_card_outlasts_a_dialog_beside_it(hass, mqtt_mock, broker, guest):  # noqa: F811
    """The open dialog keeps the code's card out, so the older card must still be there once it is cancelled."""
    flow_id = await _on_the_persons_server(hass)
    announce = {**ANNOUNCE, "id": NEW, "remote": True}
    with patch.object(config_flow.LumiLangConfigFlow, "_async_on_mqtt", return_value={NEW: announce}):
        dialog = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    await hass.config_entries.flow.async_configure(dialog["flow_id"], {CONF_PANEL_ID: NEW})
    await _shows_a_code(hass, guest)
    hass.config_entries.flow.async_abort(dialog["flow_id"])
    assert [flow["flow_id"] for flow in cards(hass)] == [flow_id]
    assert (await hass.config_entries.flow.async_configure(flow_id))["step_id"] == "join"


async def test_a_watch_that_failed_is_tried_again(hass, mqtt_mock, broker):
    sightings = hass.data[seen.SEEN]
    sightings._transports.pop(TRANSPORT_HA, None)
    with patch.object(HaMqttTransport, "async_subscribe", side_effect=HomeAssistantError("down")):
        await seen.async_watch_ha(hass, HaMqttTransport(hass))
    assert TRANSPORT_HA not in sightings._transports
    await seen.async_watch_ha(hass, HaMqttTransport(hass))
    async_fire_mqtt_message(hass, f"disp/{NEW}/up/status", "online")
    await hass.async_block_till_done()
    assert NEW in sightings._seen


async def test_a_servers_late_announce_asks_for_the_code_too(hass, mqtt_mock, broker, guest):  # noqa: F811
    """A retained announce read after the code is up: whichever card is first, it has the code's field, and it goes with
    the code."""
    panel = await _shows_a_code(hass, guest)
    hass.config_entries.flow.async_abort(cards(hass)[0]["flow_id"])
    async_fire_mqtt_message(hass, f"disp/{NEW}/up/announce", json.dumps({**ANNOUNCE, "id": NEW, "remote": True}))
    await hass.async_block_till_done()
    (flow,) = cards(hass)
    assert (flow["step_id"], flow["context"]["source"]) == ("join", config_entries.SOURCE_MQTT)
    await panel.close()
    async_fire_mqtt_message(hass, f"disp/{NEW}/up/status", "offline")  # its will: it left that server
    hass.data[discovery_lan.LAN].drop(NEW)
    await hass.async_block_till_done()
    assert not cards(hass)


async def test_a_dialog_opened_before_the_code_asks_for_it(hass, mqtt_mock, broker, guest):  # noqa: F811
    """The person's own dialog is not closed under them; its Submit asks for the code and adds nothing without it."""
    announce = {**ANNOUNCE, "id": NEW, "remote": True}
    with patch.object(config_flow.LumiLangConfigFlow, "_async_on_mqtt", return_value={NEW: announce}):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_PANEL_ID: NEW})
    assert result["step_id"] == "confirm"
    panel = await _shows_a_code(hass, guest)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "join" and not added(hass)
    result, _body = await _try(hass, result["flow_id"], panel.code, panel)
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["data"][CONF_TRANSPORT] == TRANSPORT_WS


async def test_one_added_after_it_left_its_server_pairs_under_its_entry(hass, mqtt_mock, broker, guest):  # noqa: F811
    result = await hass.config_entries.flow.async_configure(await _on_the_persons_server(hass), {"name": "Hall"})
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["data"][CONF_TRANSPORT] == TRANSPORT_HA
    panel = await _shows_a_code(hass, guest)
    (flow,) = cards(hass)
    assert flow["step_id"] == "join_again"
    result, _body = await _try(hass, flow["flow_id"], panel.code, panel)
    assert result["reason"] == "join_renewed"
    (entry,) = added(hass)
    assert (entry.title, entry.data[CONF_TRANSPORT]) == ("Hall", TRANSPORT_WS) and entry.data[CONF_LOGIN]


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
