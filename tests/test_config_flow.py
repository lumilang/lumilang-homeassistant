"""Discovery with zero typing, and the by-hand paths: a virtual panel, or a board on a broker."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo

from custom_components.lumilang.config_flow import VIRTUAL_ID
from custom_components.lumilang.const import (
    DOMAIN,
    TRANSPORT_FLEET,
    TRANSPORT_HA,
    TRANSPORT_VIRTUAL,
    WS_CONNECT,
    WS_PUBLISH,
)

from .conftest import ANNOUNCE, added


def info(payload, topic="disp/disp-b2/up/announce") -> MqttServiceInfo:
    return MqttServiceInfo(
        topic=topic,
        payload=json.dumps(payload) if not isinstance(payload, str) else payload,
        qos=1,
        retain=True,
        subscribed_topic="disp/+/up/announce",
        timestamp=0,
    )


async def test_mqtt_discovery_zero_typing(hass, mqtt_mock):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_MQTT}, data=info(ANNOUNCE)
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Kitchen panel"
    assert result["data"]["panel_id"] == "disp-b2" and result["data"]["transport"] == TRANSPORT_HA
    await hass.async_block_till_done()

    again = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_MQTT}, data=info(ANNOUNCE)
    )
    assert again["type"] is FlowResultType.ABORT and again["reason"] == "already_configured"


async def test_mqtt_discovery_refuses_junk(hass, mqtt_mock):
    for bad in (
        info(""),
        info("{"),
        info({"v": 2, "id": "disp-b2"}),
        info({"v": 1, "id": "other"}),
        info(ANNOUNCE, topic="disp/disp-b2/up/health"),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_MQTT}, data=bad
        )
        assert result["type"] is FlowResultType.ABORT and result["reason"] == "invalid_discovery_info"


async def add_a_panel(hass: HomeAssistant) -> str:
    """The flow id of "Add a panel", whose menu asks about no broker: the panels all arrive on the one link."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    assert result["type"] is FlowResultType.MENU and result["menu_options"] == ["virtual", "esp", "fleet", "link"]
    return result["flow_id"]


async def esp_board(hass: HomeAssistant, found: dict | None = None):
    """ "Add a panel": the panels that announced themselves, through *ESP board* when the dialog opens on the menu."""
    with patch("custom_components.lumilang.config_flow.collect_announces", return_value=found or {}):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        if result["type"] is not FlowResultType.MENU:
            return result
        assert result["menu_options"] == ["virtual", "esp", "fleet", "link"]
        return await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "esp"})


async def _add_virtual(hass) -> config_entries.ConfigFlowResult:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    return await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "virtual"})


async def test_a_second_virtual_panel_is_numbered_apart_and_named_in_the_house_language(hass):
    first = await _add_virtual(hass)
    second = await _add_virtual(hass)
    assert first["title"] == "Virtual panel"
    assert second["title"] == "Virtual panel 2"
    hass.config.language = "de"
    third = await _add_virtual(hass)
    assert third["title"] == "Virtuelles Panel"


async def test_a_virtual_panel_nothing_typed(hass, hass_ws_client):
    hass.config.internal_url = "http://ha.local:8123"
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "virtual"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    panel_id = result["result"].unique_id
    assert VIRTUAL_ID.fullmatch(panel_id) and result["data"]["transport"] == TRANSPORT_VIRTUAL
    assert result["title"] == "Virtual panel"  # never a nameless entry and device, and never its raw id
    # The whole link: an id, and no secret.
    assert result["description_placeholders"] == {"link": f"http://ha.local:8123/lumilang?panel={panel_id}"}
    await hass.async_block_till_done()
    client = await hass_ws_client()
    await client.send_json_auto_id({"type": WS_CONNECT, "panel_id": panel_id})
    assert (await client.receive_json())["success"]
    # The renderer announces itself.
    announce = {**ANNOUNCE, "id": panel_id, "virtual": True}
    await client.send_json_auto_id(
        {"type": WS_PUBLISH, "panel_id": panel_id, "leaf": "up/announce", "payload": json.dumps(announce)}
    )
    events = []
    while not any(e["leaf"] == "dn/lumilang/doc" for e in events):
        message = await client.receive_json()
        if "event" in message:
            events.append(message["event"])
    doc = next(e for e in events if e["leaf"] == "dn/lumilang/doc")
    assert json.loads(doc["payload"])["id"].startswith("ha_")


async def test_a_virtual_id_is_never_a_boards(hass, mqtt_mock):
    await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_MQTT},
        data=info({**ANNOUNCE, "id": "v00000001"}, topic="disp/v00000001/up/announce"),
    )
    with (
        patch("custom_components.lumilang.config_flow.secrets.randbelow", side_effect=[1, 2]),
        patch("custom_components.lumilang.async_setup_entry", return_value=True),
    ):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "virtual"})
    assert result["result"].unique_id == "v00000002"


async def test_an_esp_board_is_added_without_a_word_about_a_broker(hass, mqtt_mock):
    """@req HA-109"""
    # A discovery flow for the same panel may already be waiting; picking it by hand still wins.
    await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_MQTT}, data=info(ANNOUNCE)
    )
    result = await esp_board(hass, {"disp-b2": ANNOUNCE})
    assert result["step_id"] == "pick"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"panel_id": "disp-b2"})
    assert result["step_id"] == "confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["data"]["transport"] == TRANSPORT_HA


async def test_a_first_install_with_no_panel_yet_still_gets_displays(hass, mqtt_mock):
    # Nothing sets LumiLang up before its first entry: no Displays page and no install links.
    result = await esp_board(hass)
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "no_panels"
    assert DOMAIN in hass.config.components


async def test_user_fleet_broker(hass, mqtt_mock):
    base = "custom_components.lumilang.config_flow"
    with (
        patch(f"{base}.FleetTransport.async_connect", side_effect=ConnectionError("no")),
        patch(f"{base}.FleetTransport.async_close"),
    ):
        result = await hass.config_entries.flow.async_configure(await add_a_panel(hass), {"next_step_id": "fleet"})
        assert result["step_id"] == "fleet"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "broker", "port": 1883, "username": "server", "password": "pw", "tls": False}
        )
        assert result["errors"] == {"base": "cannot_connect"}
    with (
        patch(f"{base}.FleetTransport.async_connect"),
        patch(f"{base}.FleetTransport.async_close"),
        patch(f"{base}.collect_announces", return_value={"disp-b2": ANNOUNCE}),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": "broker", "port": 1883, "username": "server", "password": "pw", "tls": False}
        )
    assert result["step_id"] == "pick"
    with patch("custom_components.lumilang.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"panel_id": "disp-b2"})
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["transport"] == TRANSPORT_FLEET and result["data"]["broker"]["host"] == "broker"


async def test_integration_discovery_from_a_fleet_broker(hass):
    broker = {"host": "broker", "port": 1883, "username": "server", "password": "pw", "tls": False}
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_INTEGRATION_DISCOVERY},
        data={"announce": ANNOUNCE, "broker": broker},
    )
    assert result["step_id"] == "confirm"
    with patch("custom_components.lumilang.async_setup_entry", return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["data"]["broker"] == broker


async def test_options_screen(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.bed", "on", {"brightness": 128, "friendly_name": "Bed"})
    hass.states.async_set("sensor.t", "21.46", {"friendly_name": "Temp", "unit_of_measurement": "°C"})
    result = await hass.config_entries.options.async_init(panel_entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "screen"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"template": "entities"})
    assert result["step_id"] == "entities"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"entities": ["light.bed", "sensor.t"], "title": "Bedroom"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert panel_entry.options == {"template": "entities", "entities": ["light.bed", "sensor.t"], "title": "Bedroom"}
    docs = [c.args[1] for c in mqtt_mock.async_publish.call_args_list if c.args[0] == "disp/disp-b2/dn/lumilang/doc"]
    doc = json.loads(docs[-1])
    # A title typed in the dialog is the header (HA-50's `title`), and names the document.
    head = doc["root"]["children"][0]["children"][0]
    assert doc["id"] == "ha_bedroom" and head["text"] == "Bedroom"
    states = [
        c.args[1] for c in mqtt_mock.async_publish.call_args_list if c.args[0] == "disp/disp-b2/dn/lumilang/state"
    ]
    assert json.loads(states[-1]) == {
        "t0.busy": 0, "t0.on": 1, "t0.tone": 1, "t0.lvl": 128, "t0.word": "On", "t1.num": "21.46", "t1.unit": "°C",
        "page": 0, "last": 0,
    }  # fmt: skip


async def test_the_panel_page_sets_its_model_and_look(hass, mqtt_mock, panel_entry, panel_ws):
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"tiles": ["light.bed"]})
    look = {"panel_id": "disp-b2", "look": "standard", "seed": None, "optimise": True}
    assert (await panel_ws("panels/look", panel_id="disp-b2"))["result"]["glass"]["w"] == 480
    glass = {"w": 800, "h": 480, "dpi": 133, "shape": "rect", "nodes": 150}
    assert (await panel_ws("panels/set_look", **look, model="custom", theme="panel", glass=glass))["success"]
    await hass.async_block_till_done()
    assert panel.display.w == 800 and panel_entry.options["theme"] == "panel"
    doc = json.loads(
        [c.args[1] for c in mqtt_mock.async_publish.call_args_list if c.args[0].endswith("dn/lumilang/doc")][-1]
    )
    assert doc["classes"]["tile"]["background-color"] == "surface-1"  # recompiled in the panel's look
    assert (await panel_ws("panels/set_look", **look, model="auto", theme="ha_dark"))["success"]
    await hass.async_block_till_done()
    assert panel_entry.options["display"] is None and panel.display.w == 480


def test_translations_match_strings():
    """translations/en.json is strings.json with HA's common keys filled in."""
    base = Path(__file__).parent.parent / "custom_components" / "lumilang"
    strings = json.loads((base / "strings.json").read_text())
    english = json.loads((base / "translations" / "en.json").read_text())

    def same(a, b, path=""):
        if isinstance(a, dict):
            assert isinstance(b, dict) and set(a) == set(b), path
            for k in a:
                same(a[k], b[k], f"{path}.{k}")
        elif not a.startswith("[%key:"):
            assert a == b, path

    same(strings, english)


IDENT_A, IDENT_B = "a" * 32, "b" * 32


def device_keyed(hass, entry_id: str, panel_id: str):
    """The entry's device keyed `panel_id`, found the same on every supported HA (async_get_device is deprecated)."""
    from homeassistant.helpers import device_registry as dr

    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry_id)
    return next((d for d in devices if (DOMAIN, panel_id) in d.identifiers), None)


def moved_announce(ident: str) -> dict:
    """display-fleet DEV-35: a board answering under its ident id names its broker account."""
    return {**ANNOUNCE, "id": ident, "account": "disp-b2", "ident": ident}


async def test_a_board_that_moves_to_its_ident_id_takes_its_entry_along(hass, panel_entry):
    from homeassistant.helpers import entity_registry as er

    from .conftest import fire

    fire(hass, "up/announce", {**ANNOUNCE, "account": "disp-b2", "ident": IDENT_A}, retain=True)
    await hass.async_block_till_done()
    assert panel_entry.data["idents"] == [IDENT_A]
    device = device_keyed(hass, panel_entry.entry_id, "disp-b2")
    entities = er.async_entries_for_config_entry(er.async_get(hass), panel_entry.entry_id)
    assert device and entities

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_MQTT},
        data=info(moved_announce(IDENT_A), topic=f"disp/{IDENT_A}/up/announce"),
    )
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.ABORT and result["reason"] == "moved"
    assert panel_entry.unique_id == IDENT_A and panel_entry.data["panel_id"] == IDENT_A
    assert len(added(hass)) == 1
    moved = device_keyed(hass, panel_entry.entry_id, IDENT_A)
    assert moved and moved.id == device.id, "the same device, re-keyed"
    after = er.async_entries_for_config_entry(er.async_get(hass), panel_entry.entry_id)
    assert {e.entity_id for e in after} == {e.entity_id for e in entities}
    assert all(e.unique_id.startswith(f"{IDENT_A}_") for e in after)


async def test_a_namespace_two_boards_announced_on_moves_nothing(hass, panel_entry):
    from .conftest import fire

    for ident in (IDENT_A, IDENT_B):
        fire(hass, "up/announce", {**ANNOUNCE, "account": "disp-b2", "ident": ident})  # live, as on a reconnect
        await hass.async_block_till_done()
    assert panel_entry.data["idents"] == [IDENT_A, IDENT_B]

    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_MQTT},
        data=info(moved_announce(IDENT_A), topic=f"disp/{IDENT_A}/up/announce"),
    )
    assert result["type"] is FlowResultType.FORM and result["step_id"] == "confirm", "a new panel, the user decides"
    assert panel_entry.unique_id == "disp-b2"


async def test_without_the_page_the_setup_gives_no_link_to_it(hass, panel_entry):
    """A copy taken from git has no Designs page: the links to it in the setup would answer 404."""
    from custom_components.lumilang.const import PAGE_BUILT

    hass.data[PAGE_BUILT] = False
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"next_step_id": "virtual"})
    assert result["type"] is FlowResultType.CREATE_ENTRY and result["description"] == "virtual_no_page"
    assert set(result["description_placeholders"]) == {"panel_id"}
    menu = await hass.config_entries.options.async_init(panel_entry.entry_id)
    assert menu["type"] is FlowResultType.MENU and menu["step_id"] == "init_no_page"
    assert set(menu["description_placeholders"]) == {"device", "panel", "settings"}  # the text names only {device}
