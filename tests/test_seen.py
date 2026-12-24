"""Displays → Panels: every panel the broker shows, why one can't be added, Add, Forget, and the waiting repair."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.helpers import area_registry as ar, device_registry as dr, issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.lumilang.const import DOMAIN, TRANSPORT_HA
from custom_components.lumilang.seen import ANNOUNCE_GRACE, SEEN, WAITING

from .conftest import ANNOUNCE, fire, published

BARE = {k: v for k, v in ANNOUNCE.items() if k != "name"} | {"id": "disp-a1"}  # what firmware sends: no name


async def _client(hass, mqtt_mock, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()
    return await hass_ws_client(hass)


async def _found(client) -> dict:
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/list"})
    msg = await client.receive_json()
    assert msg["success"], msg
    return msg["result"]


async def _rows(client) -> dict[str, dict]:
    return {r["panel_id"]: r for r in (await _found(client))["found"]}


def _waiting(hass):
    return ir.async_get(hass).async_get_issue(DOMAIN, WAITING)


async def test_every_panel_with_why_it_cannot_be_added(hass, mqtt_mock, hass_ws_client):
    client = await _client(hass, mqtt_mock, hass_ws_client)
    fire(hass, "up/announce", BARE, retain=True, panel="disp-a1")
    fire(hass, "up/announce", BARE | {"id": "old", "remote": False}, retain=True, panel="old")
    fire(hass, "up/announce", {"v": 2, "id": "next"}, retain=True, panel="next")
    fire(hass, "up/announce", "{", retain=True, panel="junk")
    fire(hass, "up/health", {"up_ms": 5}, panel="mute")
    await hass.async_block_till_done()
    rows = await _rows(client)
    assert {k: (r["state"], r["reason"]) for k, r in rows.items()} == {
        "disp-a1": ("waiting", None),
        "old": ("blocked", "no_remote"),
        "next": ("blocked", "version"),
        "junk": ("blocked", "unreadable"),
        "mute": ("connecting", None),  # heard, its announce may still be on the way
    }
    assert rows["disp-a1"]["board"] == "dlc35010r" and rows["disp-a1"]["fw"] == "0.9.1"
    # Retained messages say nothing about now: only a live one counts as heard.
    assert not rows["disp-a1"]["heard"] and rows["mute"]["heard"] and rows["mute"]["last_seen"]
    assert _waiting(hass) is None

    fire(hass, "up/health", {"up_ms": 60000}, panel="disp-a1")
    await hass.async_block_till_done()
    assert (await _rows(client))["disp-a1"]["heard"]
    assert _waiting(hass).translation_placeholders == {"count": "1"}


async def test_a_panel_heard_before_its_announce_reads_connecting_until_the_grace_ends(
    hass, mqtt_mock, hass_ws_client, freezer
):
    client = await _client(hass, mqtt_mock, hass_ws_client)
    told = []
    hass.data[SEEN].async_listen(lambda: told.append(1))
    fire(hass, "up/status", "online", panel="late")
    fire(hass, "up/health", {"up_ms": 5}, panel="mute")
    await hass.async_block_till_done()
    rows = await _rows(client)
    assert {k: (r["state"], r["reason"]) for k, r in rows.items()} == {
        "late": ("connecting", None),
        "mute": ("connecting", None),
    }
    assert _waiting(hass) is None  # nothing to add yet, so no repair

    fire(hass, "up/announce", BARE | {"id": "late"}, panel="late")
    await hass.async_block_till_done()
    assert (await _rows(client))["late"]["state"] == "waiting"
    sightings = hass.data[SEEN]._seen
    assert sightings["late"].grace_timer is None and sightings["mute"].grace_timer is not None  # cancelled on announce
    told.clear()

    freezer.tick(ANNOUNCE_GRACE + 2)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert told  # the page is told without another message from the panel
    rows = await _rows(client)
    assert (rows["mute"]["state"], rows["mute"]["reason"]) == ("blocked", "no_announce")
    assert rows["late"]["state"] == "waiting"
    assert sightings["mute"].grace_timer is None


async def test_no_grace_timer_outlives_home_assistant_stopping(hass, mqtt_mock, hass_ws_client, freezer):
    await _client(hass, mqtt_mock, hass_ws_client)
    told = []
    hass.data[SEEN].async_listen(lambda: told.append(1))
    fire(hass, "up/health", {"up_ms": 5}, panel="mute")
    await hass.async_block_till_done()
    assert hass.data[SEEN]._seen["mute"].grace_timer is not None
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert hass.data[SEEN]._seen["mute"].grace_timer is None
    told.clear()
    freezer.tick(ANNOUNCE_GRACE + 2)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert not told


async def test_add_names_it_after_its_room_and_ends_the_repair(hass, mqtt_mock, hass_ws_client):
    client = await _client(hass, mqtt_mock, hass_ws_client)
    kitchen = ar.async_get(hass).async_create("Kitchen").id
    fire(hass, "up/announce", BARE, panel="disp-a1")
    await hass.async_block_till_done()
    assert _waiting(hass) is not None

    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": "disp-a1", "area_id": kitchen})
    msg = await client.receive_json()
    assert msg["success"], msg
    await hass.async_block_till_done()
    entry = hass.config_entries.async_get_entry(msg["result"]["entry_id"])
    assert entry.title == "Kitchen panel"  # not the raw id (display-fleet #1237)
    device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0]
    assert device.name == "Kitchen panel" and device.area_id == kitchen
    assert "disp-a1" not in await _rows(client)
    assert not hass.config_entries.flow.async_progress_by_handler(DOMAIN)  # its Discovered card went with it
    assert _waiting(hass) is None
    fire(hass, "up/health", {"up_ms": 5}, panel="disp-a1")
    await hass.async_block_till_done()
    panels = (await _found(client))["panels"]
    assert panels[0]["panel_id"] == "disp-a1" and panels[0]["last_seen"] and panels[0]["status"] == "online"


async def test_add_takes_a_name_and_undoes_an_ignore(hass, mqtt_mock, hass_ws_client):
    client = await _client(hass, mqtt_mock, hass_ws_client)
    MockConfigEntry(domain=DOMAIN, unique_id="disp-a1", source=config_entries.SOURCE_IGNORE).add_to_hass(hass)
    fire(hass, "up/announce", BARE, panel="disp-a1")
    await hass.async_block_till_done()
    assert (await _rows(client))["disp-a1"]["ignored"]
    assert _waiting(hass) is None  # an ignored panel doesn't nag

    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": "disp-a1", "name": "Hall"})
    msg = await client.receive_json()
    assert msg["success"], msg
    entry = hass.config_entries.async_get_entry(msg["result"]["entry_id"])
    assert entry.title == "Hall" and entry.data["transport"] == TRANSPORT_HA


async def test_a_blocked_panel_is_refused_with_the_reason(hass, mqtt_mock, hass_ws_client):
    client = await _client(hass, mqtt_mock, hass_ws_client)
    fire(hass, "up/announce", BARE | {"remote": False}, panel="disp-a1")
    await hass.async_block_till_done()
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": "disp-a1"})
    msg = await client.receive_json()
    assert msg["error"]["code"] == "not_added" and "no_remote" in msg["error"]["message"]
    assert not hass.config_entries.async_entries(DOMAIN)


async def test_forget_clears_a_gone_panel_and_refuses_a_live_one(hass, mqtt_mock, hass_ws_client):
    client = await _client(hass, mqtt_mock, hass_ws_client)
    fire(hass, "up/announce", BARE | {"id": "gone"}, retain=True, panel="gone")
    fire(hass, "up/announce", BARE, panel="disp-a1")
    await hass.async_block_till_done()

    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/forget", "panel_ids": ["gone"]})
    msg = await client.receive_json()
    assert msg["result"] == {"forgotten": ["gone"]}
    for leaf in ("up/announce", "up/status", "up/health"):
        assert published(mqtt_mock, leaf, panel="gone") == [("", True)]
    assert set(await _rows(client)) == {"disp-a1"}

    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/forget", "panel_ids": ["disp-a1"]})
    msg = await client.receive_json()
    assert msg["error"]["code"] == "not_forgotten"
    assert published(mqtt_mock, "up/announce", panel="disp-a1") == []


async def test_subscribers_hear_a_new_panel(hass, mqtt_mock, hass_ws_client):
    client = await _client(hass, mqtt_mock, hass_ws_client)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/subscribe"})
    assert (await client.receive_json())["success"]
    first = await client.receive_json()
    assert first["event"]["found"] == [] and first["event"]["listening_since"]
    fire(hass, "up/announce", BARE, panel="disp-a1")
    await hass.async_block_till_done()
    event = (await client.receive_json())["event"]
    assert [r["panel_id"] for r in event["found"]] == ["disp-a1"]


async def test_added_panels_are_not_listed_as_found(hass, mqtt_mock, panel_entry, hass_ws_client):
    client = await hass_ws_client(hass)
    await hass.async_block_till_done()
    fire(hass, "up/announce", ANNOUNCE)
    await hass.async_block_till_done()
    assert await _rows(client) == {}


async def test_panels_sharing_an_account_are_told_apart_by_their_ident(hass, mqtt_mock, hass_ws_client):
    client = await _client(hass, mqtt_mock, hass_ws_client)
    ident = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"
    fire(hass, "up/announce", BARE | {"id": ident, "account": "admin", "ident": ident}, retain=True, panel=ident)
    fire(hass, "up/announce", BARE | {"id": "admin", "account": "admin"}, retain=True, panel="admin")
    await hass.async_block_till_done()
    assert set(await _rows(client)) == {ident, "admin"}

    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": ident})
    msg = await client.receive_json()
    assert msg["success"], msg
    await hass.async_block_till_done()
    entry = hass.config_entries.async_get_entry(msg["result"]["entry_id"])
    device = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0]
    assert device.identifiers == {(DOMAIN, ident)}
