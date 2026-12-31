"""Virtual panels: a websocket client is a panel on the in-process bus (display-fleet WEB-17)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import json

from homeassistant.components import automation
from homeassistant.components.websocket_api.auth import TYPE_AUTH_REQUIRED
from homeassistant.components.websocket_api.const import URL
from homeassistant.config_entries import SOURCE_MQTT
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.service_info.mqtt import MqttServiceInfo
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_mqtt_message,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.lumilang.const import (
    CONF_ANNOUNCE,
    CONF_ASK_SIZE,
    CONF_DISPLAY,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    TRANSPORT_VIRTUAL,
    WS_CONNECT,
    WS_MIRROR,
    WS_PUBLISH,
)
from custom_components.lumilang.virtual import BUS, MIRROR_GRACE

from .conftest import ANNOUNCE, published

ID = "v40127395"
VIRTUAL = {**ANNOUNCE, "id": ID, "name": "Browser", "virtual": True, "plugins": []}
TILES = {"tiles": ["light.kitchen"]}


@pytest.fixture
async def ws(hass, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    return hass_ws_client


def issued() -> MockConfigEntry:
    """The entry "Add a panel" -> Virtual panel makes for ID."""
    return MockConfigEntry(
        domain=DOMAIN,
        unique_id=ID,
        title="Browser",
        data={CONF_PANEL_ID: ID, CONF_TRANSPORT: TRANSPORT_VIRTUAL, CONF_ANNOUNCE: VIRTUAL},
    )


@pytest.fixture
async def virtual_entry(hass, ws):
    entry = issued()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def receive(client) -> dict:
    """The next message but the theme every panel is sent on connect (test_theme.py)."""
    while (msg := await client.receive_json()).get("event", {}).get("leaf") == "dn/lumilang/theme":
        pass
    return msg


async def call(client, **msg) -> dict:
    await client.send_json_auto_id(msg)
    return await receive(client)


async def connect(client, panel_id: str = ID) -> dict:
    reply = await call(client, type=WS_CONNECT, panel_id=panel_id)
    assert reply["success"], reply
    return reply


async def publish(client, leaf: str, payload, retain: bool = False, panel_id: str = ID) -> dict:
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return await call(client, type=WS_PUBLISH, panel_id=panel_id, leaf=leaf, payload=text, retain=retain)


async def events(client, n: int) -> list[dict]:
    return [(await receive(client))["event"] for _ in range(n)]


async def test_retained_dn_is_replayed_on_connect(hass, virtual_entry, ws):
    hass.states.async_set("light.kitchen", "on")
    await virtual_entry.runtime_data.async_show_spec(TILES)
    client = await ws()
    await connect(client)
    got = {e["leaf"]: e for e in [(await client.receive_json())["event"] for _ in range(3)]}
    assert set(got) == {"dn/lumilang/doc", "dn/lumilang/state", "dn/lumilang/theme"} and all(
        e["retain"] for e in got.values()
    )
    assert json.loads(got["dn/lumilang/doc"]["payload"])["lumilang"] == 1


async def test_a_dn_publish_outlives_a_restart(hass, hass_storage, hass_ws_client):
    key = f"{DOMAIN}.virtual"
    hass_storage[key] = {"version": 1, "key": key, "data": {f"disp/{ID}/dn/x": "1"}}
    issued().add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    client = await hass_ws_client()
    await connect(client)
    assert await events(client, 1) == [{"leaf": "dn/x", "payload": "1", "retain": True}]


async def test_an_id_ha_did_not_issue_is_refused(hass, virtual_entry, ws):
    client = await ws()
    reply = await call(client, type=WS_CONNECT, panel_id="v00000000")
    assert reply["error"]["code"] == "unauthorized" and "not issued" in reply["error"]["message"]
    await connect(client)  # the issued one, on the same connection
    await hass.config_entries.async_remove(virtual_entry.entry_id)
    assert (await receive(client))["event"] == {"end": "removed"}  # the browser is told it is gone
    assert (await publish(client, "up/status", "online"))["error"]["code"] == "unauthorized"


@pytest.mark.parametrize(
    ("leaf", "payload", "panel_id", "code"),
    [
        ("dn/lumilang/doc", "{}", ID, "invalid_format"),
        ("up/+", "x", ID, "invalid_format"),
        ("up/anything", "x", ID, "invalid_format"),
        ("up/status", "online", "someone-else", "unauthorized"),
        ("up/announce", {**VIRTUAL, "virtual": False}, ID, "invalid_format"),
        ("up/announce", {**VIRTUAL, "id": "someone-else"}, ID, "invalid_format"),
    ],
)
async def test_a_publish_outside_its_own_up_is_refused(hass, virtual_entry, ws, leaf, payload, panel_id, code):
    client = await ws()
    await connect(client)
    reply = await publish(client, leaf, payload, panel_id=panel_id)
    assert not reply["success"] and reply["error"]["code"] == code


@pytest.mark.parametrize("panel_id", ["40127395", "V40127395", "v4012739", "v401273950", "disp-b2"])
async def test_an_id_outside_the_virtual_namespace_is_refused(hass, ws, panel_id):
    client = await ws()
    reply = await call(client, type=WS_CONNECT, panel_id=panel_id)
    assert reply["error"]["code"] == "unauthorized"


async def test_an_id_a_board_announced_is_refused(hass, mqtt_mock, virtual_entry, ws):
    client = await ws()
    await connect(client)
    await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": SOURCE_MQTT},
        data=MqttServiceInfo(
            topic=f"disp/{ID}/up/announce",
            payload=json.dumps({**ANNOUNCE, "id": ID}),
            qos=1,
            retain=True,
            subscribed_topic="disp/+/up/announce",
            timestamp=0,
        ),
    )
    assert (await publish(client, "up/status", "online"))["error"]["code"] == "unauthorized"
    assert (await call(client, type=WS_CONNECT, panel_id=ID))["error"]["code"] == "unauthorized"


async def test_unauthenticated_is_refused(hass, ws, hass_client_no_auth):
    assert await async_setup_component(hass, "websocket_api", {})
    session = await hass_client_no_auth()
    sock = await session.ws_connect(URL)
    assert (await sock.receive_json())["type"] == TYPE_AUTH_REQUIRED
    await sock.send_json({"id": 1, "type": WS_CONNECT, "panel_id": ID})
    assert (await sock.receive_json())["type"] == "auth_invalid"
    await sock.close()


async def test_a_kiosk_user_can_be_a_panel(hass, virtual_entry, ws, hass_read_only_access_token):
    client = await ws(access_token=hass_read_only_access_token)
    await connect(client)
    assert (await publish(client, "up/status", "online"))["success"]


async def test_a_second_connect_ends_the_first(hass, virtual_entry, ws):
    first, second = await ws(), await ws()
    await connect(first)
    await connect(second)
    assert await events(first, 1) == [{"end": "replaced"}]
    assert (await publish(first, "up/status", "online"))["error"]["code"] == "unauthorized"
    assert (await publish(second, "up/status", "online", retain=True))["success"]
    await hass.async_block_till_done()
    assert virtual_entry.runtime_data.data.online is True


async def test_a_disconnect_is_offline_within_1_s(hass, virtual_entry, ws):
    client = await ws()
    await connect(client)
    await publish(client, "up/status", "online", retain=True)
    panel = virtual_entry.runtime_data
    assert panel.data.online is True
    offline = asyncio.Event()
    unsub = panel.async_add_listener(lambda: panel.data.online is False and offline.set())
    await client.close()
    async with asyncio.timeout(1):
        await offline.wait()
    unsub()


async def test_an_emit_fires_a_device_trigger(hass, virtual_entry, ws):
    panel = virtual_entry.runtime_data
    hass.states.async_set("light.kitchen", "off")
    async_mock_service(hass, "light", "turn_on")
    ran = asyncio.Event()
    hass.services.async_register("test", "automation", callback(lambda _call: ran.set()))
    trigger = {"trigger": "device", "domain": DOMAIN, "device_id": panel.device_id}
    await panel.async_show_spec(TILES)
    assert await async_setup_component(
        hass,
        automation.DOMAIN,
        {
            automation.DOMAIN: {
                "triggers": [{**trigger, "type": "tile_used", "subtype": "light.kitchen"}],
                "actions": {"action": "test.automation"},
            }
        },
    )
    client = await ws()
    await connect(client)
    await publish(client, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.tap", "value": 1})
    async with asyncio.timeout(1):
        await ran.wait()


async def test_a_mirror_receives_and_cannot_publish(hass, mqtt_mock, panel_entry, ws):
    client = await ws()
    assert (await call(client, type=WS_MIRROR, panel_id="disp-b2"))["success"]
    async_fire_mqtt_message(hass, "disp/disp-b2/dn/lumilang/state", '{"a":1}')
    assert await events(client, 2) == [
        {"status": {"online": None, "since": None, "screen": False, "source": "broker", "app": None, "theme": None}},
        {"leaf": "dn/lumilang/state", "payload": '{"a":1}', "retain": False},
    ]
    reply = await publish(client, "up/lumilang/emit", {"v": "x"}, panel_id="disp-b2")
    assert reply["error"]["code"] == "unauthorized"
    assert (await call(client, type=WS_CONNECT, panel_id="disp-b2"))["error"]["code"] == "unauthorized"
    assert (await call(client, type=WS_MIRROR, panel_id="nobody"))["error"]["code"] == "not_added"


async def test_a_mirror_the_broker_serves_nothing_shows_what_ha_sent(hass, mqtt_mock, panel_entry, ws):
    """An ACL granting HA write but not read on dn/ (the live cluster's, 2026-10): the view says so and still draws."""
    hass.states.async_set("light.kitchen", "on")
    panel = panel_entry.runtime_data
    await panel.async_show_spec(TILES)
    client = await ws()
    assert (await call(client, type=WS_MIRROR, panel_id="disp-b2"))["success"]
    assert (await events(client, 1))[0]["status"]["screen"] is True
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=MIRROR_GRACE + 1))
    # The theme went already: the view's own ask for it is echoed by this mock broker; it is not sent twice.
    got = [(await client.receive_json())["event"] for _ in range(3)]
    assert got[0]["status"]["source"] == "integration"
    assert {e["leaf"] for e in got[1:]} == {"dn/lumilang/doc", "dn/lumilang/state"}
    await panel.async_patch({"x": 1})
    assert (await client.receive_json())["event"]["leaf"] in ("dn/lumilang/patch", "dn/lumilang/state")


async def test_a_mirror_the_broker_serves_stays_on_the_broker(hass, mqtt_mock, panel_entry, ws):
    client = await ws()
    await panel_entry.runtime_data.async_show_spec(TILES)
    assert (await call(client, type=WS_MIRROR, panel_id="disp-b2"))["success"]
    await events(client, 1)
    async_fire_mqtt_message(hass, "disp/disp-b2/dn/lumilang/doc", "{}", retain=True)
    assert (await events(client, 1))[0]["retain"] is True
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=MIRROR_GRACE + 1))
    await hass.async_block_till_done()
    with pytest.raises(TimeoutError):  # no fallback: the broker answered
        await asyncio.wait_for(client.receive_json(), 0.2)


async def test_a_mirror_of_a_panel_not_set_up_says_why(hass, mqtt_mock, ws, entry):
    entry.add_to_hass(hass)  # not set up
    client = await ws()
    reply = await call(client, type=WS_MIRROR, panel_id="disp-b2")
    assert reply["error"]["code"] == "not_loaded" and "not set up" in reply["error"]["message"]


async def test_resend_sends_the_screen_again_or_the_rooms(hass, mqtt_mock, panel_entry, ws):
    client = await ws()
    assert (await call(client, type="lumilang/panels/resend", panel_id="disp-b2"))["success"]
    assert panel_entry.runtime_data.screen["spec"] == {"area": "this"}
    mqtt_mock.async_publish.reset_mock()
    assert (await call(client, type="lumilang/panels/resend", panel_id="disp-b2"))["success"]
    assert [p[1] for p in published(mqtt_mock, "dn/lumilang/doc")] == [True]


async def test_resend_is_for_admins(hass, mqtt_mock, panel_entry, ws, hass_read_only_access_token):
    client = await ws(hass, hass_read_only_access_token)
    reply = await call(client, type="lumilang/panels/resend", panel_id="disp-b2")
    assert reply["error"]["code"] == "unauthorized"


# --- removing a panel -----------------------------------------------------------------------------


def _device_of(hass, panel_id: str, entry_id: str):
    """The panel's device, found the same on every supported HA (async_get_device is deprecated, the by-identifier
    lookup is new)."""
    return next(
        (
            d
            for d in dr.async_entries_for_config_entry(dr.async_get(hass), entry_id)
            if (DOMAIN, panel_id) in d.identifiers
        ),
        None,
    )


async def _delete_from_device_page(hass, hass_ws_client, entry) -> dict:
    """HA's device page Delete: config/device_registry/remove_config_entry."""
    device = _device_of(hass, entry.data[CONF_PANEL_ID], entry.entry_id)
    assert await async_setup_component(hass, "config", {})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {
            "type": "config/device_registry/remove_config_entry",
            "config_entry_id": entry.entry_id,
            "device_id": device.id,
        }
    )
    return await client.receive_json()


async def test_a_virtual_panel_can_be_deleted_from_its_device_page(hass, virtual_entry, ws):
    client = await ws()
    await connect(client)
    await publish(client, "up/status", "online", retain=True)
    hass.data[BUS].publish(f"disp/{ID}/dn/lumilang/doc", "{}", retain=True)
    assert (await _delete_from_device_page(hass, ws, virtual_entry))["success"]
    await hass.async_block_till_done()
    assert hass.config_entries.async_get_entry(virtual_entry.entry_id) is None
    assert _device_of(hass, ID, virtual_entry.entry_id) is None
    bus = hass.data[BUS]
    assert not [t for t in bus._retained if f"/{ID}/" in t]  # nothing stale: the retained state and the holder go
    assert ID not in bus.holders
    # the browser that held it is told, so it can leave panel mode
    while (event := (await receive(client))["event"]).get("leaf"):
        pass
    assert event == {"end": "removed"}


async def test_removing_through_the_websocket_does_what_the_device_page_does(hass, virtual_entry, ws):
    client = await ws()
    reply = await call(client, type=f"{DOMAIN}/panels/remove", panel_id=ID)
    assert reply["result"] == {"removed": ID}
    assert hass.config_entries.async_get_entry(virtual_entry.entry_id) is None
    reply = await call(client, type=f"{DOMAIN}/panels/remove", panel_id=ID)
    assert reply["error"]["code"] == "not_removed"


async def test_a_panel_that_is_online_is_not_removed(hass, mqtt_mock, panel_entry, ws, caplog):
    panel = panel_entry.runtime_data
    panel.data.online = True
    client = await ws()
    reply = await call(client, type=f"{DOMAIN}/panels/remove", panel_id=panel.panel_id)
    assert reply["error"]["code"] == "not_removed" and "is online" in reply["error"]["message"]
    assert not (await _delete_from_device_page(hass, ws, panel_entry))["success"]
    assert "not removed: " in caplog.text and "is online" in caplog.text
    assert hass.config_entries.async_get_entry(panel_entry.entry_id) is not None


async def test_an_offline_panel_is_removed_with_its_login_and_claim(hass, mqtt_mock, panel_entry, ws):
    panel_entry.runtime_data.data.online = False
    assert (await _delete_from_device_page(hass, ws, panel_entry))["success"]
    await hass.async_block_till_done()
    assert hass.config_entries.async_get_entry(panel_entry.entry_id) is None


async def test_removing_is_for_admins(hass, virtual_entry, ws, hass_read_only_access_token):
    client = await ws(access_token=hass_read_only_access_token)
    reply = await call(client, type=f"{DOMAIN}/panels/remove", panel_id=ID)
    assert reply["error"]["code"] == "unauthorized"
    assert hass.config_entries.async_get_entry(virtual_entry.entry_id) is not None


# --- who may (#247) -------------------------------------------------------------------------------------------------

OPEN_COMMANDS = {WS_CONNECT, WS_PUBLISH, WS_MIRROR, "lumilang/virtual/bundle", "lumilang/virtual/size"}
# A dashboard card is any signed-in user's: what it shows and does is checked by that user's own rights (HA-110).
CARD_COMMANDS = {"lumilang/card/renderer", "lumilang/card/open", "lumilang/card/press"}


def _admin_only(handler) -> bool:
    """Whether `require_admin` wraps the handler anywhere (functools.wraps keeps the code object's own name)."""
    while handler is not None:
        if handler.__code__.co_name == "with_admin":
            return True
        handler = getattr(handler, "__wrapped__", None)
    return False


async def test_only_the_virtual_panel_commands_are_open_to_a_user_who_is_not_an_admin(hass, ws):
    handlers = hass.data["websocket_api"]
    ours = {t for t in handlers if t.startswith(f"{DOMAIN}/")}
    assert len(ours) > 20  # every command is registered at setup
    assert {t for t in ours if not _admin_only(handlers[t][0])} == OPEN_COMMANDS | CARD_COMMANDS | {"lumilang/about"}


async def _user_token(hass, name: str) -> str:
    """An access token of a further user who is not an admin (a second wall tablet)."""
    from pytest_homeassistant_custom_component.common import CLIENT_ID

    user = await hass.auth.async_create_user(name, group_ids=["system-read-only"])
    return hass.auth.async_create_access_token(await hass.auth.async_create_refresh_token(user, CLIENT_ID))


async def test_a_user_who_is_not_an_admin_reaches_only_their_own_virtual_panel(
    hass, mqtt_mock, panel_entry, virtual_entry, ws, hass_read_only_access_token
):
    other_id = "v40127396"
    other = MockConfigEntry(
        domain=DOMAIN,
        unique_id=other_id,
        title="Hall",
        data={CONF_PANEL_ID: other_id, CONF_TRANSPORT: TRANSPORT_VIRTUAL, CONF_ANNOUNCE: {**VIRTUAL, "id": other_id}},
    )
    other.add_to_hass(hass)
    assert await hass.config_entries.async_setup(other.entry_id)
    anna, ben, admin = (
        await ws(access_token=hass_read_only_access_token),
        await ws(access_token=await _user_token(hass, "Ben")),
        await ws(),
    )
    await connect(anna)  # the first such user to be ID makes it theirs
    assert (await publish(anna, "up/status", "online"))["success"]
    view = await ws(access_token=hass_read_only_access_token)
    assert (await call(view, type=WS_MIRROR, panel_id=ID))["success"]  # their own, read-only

    refused = [
        await call(anna, type=WS_MIRROR, panel_id="disp-b2"),  # a glass panel
        await call(anna, type=WS_MIRROR, panel_id=other_id),  # nobody's virtual panel is not theirs to watch
        await call(anna, type="lumilang/virtual/bundle", panel_id="disp-b2"),
        await call(anna, type=WS_CONNECT, panel_id="disp-b2"),
        await publish(anna, "up/status", "online", panel_id="disp-b2"),
        await publish(anna, "up/status", "online", panel_id=other_id),
        await call(anna, type="lumilang/panels/resend", panel_id=ID),
        await call(ben, type=WS_CONNECT, panel_id=ID),  # Anna's
        await call(ben, type="lumilang/virtual/bundle", panel_id=ID),
        await call(ben, type=WS_MIRROR, panel_id=ID),
    ]
    assert [r["error"]["code"] for r in refused] == ["unauthorized"] * len(refused)
    assert "another Home Assistant user" in refused[7]["error"]["message"]
    assert refused[0]["error"]["translation_key"] == "virtual_admin_only"

    await connect(ben, other_id)  # a virtual panel nobody had is Ben's now
    assert (await call(anna, type=WS_CONNECT, panel_id=other_id))["error"]["code"] == "unauthorized"
    await connect(admin)  # an admin may be any of them, and takes nothing from Anna
    assert (await call(admin, type=WS_MIRROR, panel_id="disp-b2"))["success"]
    users = hass.data["lumilang_virtual"].users
    assert set(users) == {ID, other_id} and users[ID] != users[other_id]
    await hass.config_entries.async_remove(virtual_entry.entry_id)
    assert ID not in hass.data["lumilang_virtual"].users  # a removed panel belongs to nobody


async def test_whose_virtual_panel_it_is_outlives_a_restart(
    hass, hass_storage, virtual_entry, ws, hass_read_only_access_token
):
    await connect(await ws(access_token=hass_read_only_access_token))
    await hass.async_block_till_done()
    kept = hass_storage[f"{DOMAIN}.virtual_users"]["data"]
    assert list(kept) == [ID]
    from custom_components.lumilang.virtual import VirtualBus

    bus = VirtualBus(hass)
    await bus.async_load()
    assert bus.users == kept


async def test_a_mirror_follows_a_page_the_panel_turned_itself(hass, mqtt_mock, panel_entry, ws):  # @req #125
    """HA sends nothing back for a local page turn, so the live view gets the page from the panel's own emit."""
    client = await ws()
    assert (await call(client, type=WS_MIRROR, panel_id="disp-b2"))["success"]
    await events(client, 1)
    emit = {"doc": "ha_pages", "v": "page.show", "from": "page", "value": 2, "o": "p", "n": 7}
    async_fire_mqtt_message(hass, "disp/disp-b2/up/lumilang/emit", json.dumps(emit))
    async_fire_mqtt_message(hass, "disp/disp-b2/up/lumilang/emit", json.dumps({"v": "t0.tap", "value": 1}))
    (got,) = await events(client, 1)
    assert got["leaf"] == "dn/lumilang/patch" and got["retain"] is False
    assert json.loads(got["payload"]) == {"page": 2, "~o": "p", "~n": 7}
    with pytest.raises(TimeoutError):  # a tap is not a page
        await asyncio.wait_for(client.receive_json(), 0.2)


def _announced(w: int, h: int) -> dict:
    return {**VIRTUAL, "display": {"w": w, "h": h, "dpi": 96, "shape": "rect"}}


async def test_a_browser_panel_keeps_its_stored_size_whatever_its_window(hass, virtual_entry, ws):  # @req HA-155
    """The stored size is the glass; a device's own screen held upright is that screen turned; None follows again."""
    client = await ws()
    await connect(client)
    panel = virtual_entry.runtime_data
    await publish(client, "up/announce", _announced(1004, 690), retain=True)
    assert (panel.display.w, panel.display.h) == (1004, 690)
    size = {"w": 1280, "h": 800, "turns": True}
    assert (await call(client, type="lumilang/virtual/size", panel_id=ID, size=size))["success"]
    assert virtual_entry.options[CONF_DISPLAY] == {**size, "dpi": 96, "shape": "rect"}
    assert (panel.display.w, panel.display.h) == (1280, 800)  # the window says 1004 x 690: it only scales
    await publish(client, "up/announce", _announced(800, 1280), retain=True)
    assert (panel.display.w, panel.display.h) == (800, 1280)  # turned, not another size
    assert (await call(client, type="lumilang/virtual/size", panel_id=ID, size={"w": 1280, "h": 800}))["success"]
    assert (panel.display.w, panel.display.h) == (1280, 800)  # a size of one's own does not turn
    assert (await call(client, type="lumilang/virtual/size", panel_id=ID, size=None))["success"]
    assert CONF_DISPLAY not in virtual_entry.options
    assert (panel.display.w, panel.display.h) == (800, 1280)
    refused = await call(client, type="lumilang/virtual/size", panel_id=ID, size={"w": 1, "h": 800})
    assert refused["error"]["code"] == "invalid_format"


async def test_a_browser_panel_names_how_much_a_page_may_hold(hass, virtual_entry, ws):  # @req HA-306
    """Its own figure counts, with its window's size and with a stored one: it was taken for the smallest board."""
    client = await ws()
    await connect(client)
    panel = virtual_entry.runtime_data
    said = _announced(1280, 800)
    await publish(client, "up/announce", {**said, "display": {**said["display"], "nodes": 200}}, retain=True)
    assert panel.display.nodes == 200
    size = {"w": 1280, "h": 800, "turns": True}
    assert (await call(client, type="lumilang/virtual/size", panel_id=ID, size=size))["success"]
    assert panel.display.nodes == 200
    copied = {**size, "nodes": 120}  # a real panel's size is that panel's in everything
    assert (await call(client, type="lumilang/virtual/size", panel_id=ID, size=copied))["success"]
    assert panel.display.nodes == 120


async def test_a_new_browser_panel_is_asked_its_size_once_and_an_old_one_never(hass, virtual_entry, ws):  # @req HA-155
    client = await ws()
    made = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "virtual"})
    await hass.async_block_till_done()
    new = made["result"]
    assert new.data[CONF_ASK_SIZE] is True and CONF_ASK_SIZE not in virtual_entry.data
    asked = await call(client, type="lumilang/virtual/bundle", panel_id=new.unique_id)
    assert asked["result"]["ask_size"] is True and asked["result"]["size"] is None
    await call(client, type="lumilang/virtual/size", panel_id=new.unique_id, size=None)
    asked = await call(client, type="lumilang/virtual/bundle", panel_id=new.unique_id)
    assert asked["result"]["ask_size"] is False
    old = await call(client, type="lumilang/virtual/bundle", panel_id=ID)
    assert old["result"]["ask_size"] is False and old["result"]["size"] is None  # as before the update
