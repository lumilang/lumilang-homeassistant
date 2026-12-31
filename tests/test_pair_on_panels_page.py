"""A panel that shows a code is on Displays → Panels, and its code there adds it (PROV-2, SEC-36)."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang import seen
from custom_components.lumilang.const import (
    CONF_ANNOUNCE,
    CONF_BROKER,
    CONF_LOGIN,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    INSTALLS_KEY,
    TRANSPORT_HA,
    TRANSPORT_WS,
)

from .conftest import ANNOUNCE, added
from .test_lan_join import NEW, Guest, _card, _joined, _try, cards, guest  # noqa: F401  (guest: the fixture)
from .wslink_wire import until


def _row(hass) -> dict | None:
    return next((row for row in hass.data[seen.SEEN].rows() if row["panel_id"] == NEW), None)


def _device(hass, entry) -> tuple:
    """The ids of the entry's device and entities."""
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    return sorted((d.id, d.area_id) for d in devices), sorted((e.id, e.entity_id) for e in entities)


async def _forgets(hass, broker, guest) -> Guest:  # noqa: F811
    """The added panel after Forget server: a guest under its own id, with a code on its glass."""
    await until(lambda: NEW not in broker.link.live)
    panel = await guest()
    assert await panel.open() == b"\x20\x02\x00\x00"
    await panel.join()
    await until(lambda: (_row(hass) or {}).get("again"))
    await hass.async_block_till_done()
    return panel


async def _add(hass, hass_ws_client, panel, code: str, guess: str | None = None, **more) -> dict:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": NEW, "code": code, **more})
    await panel.answer(guess)
    message = await client.receive_json()
    await hass.async_block_till_done()
    return message


async def test_a_panel_that_shows_a_code_is_on_the_page_until_it_stops(hass, broker, guest):  # noqa: F811
    told = []
    hass.data[seen.SEEN].async_listen(lambda: told.append(1))
    panel, _flow = await _card(hass, broker, guest)
    row = _row(hass)
    assert (row["state"], row["code"], row["heard"], row["via"]) == ("waiting", True, True, "ws")
    assert told and ir.async_get(hass).async_get_issue(DOMAIN, seen.WAITING)
    assert panel.code not in json.dumps(row) and panel.nonce not in json.dumps(row)
    told.clear()
    hass.data[seen.discovery_lan.LAN].drop(NEW)
    assert _row(hass) is None and told
    assert ir.async_get(hass).async_get_issue(DOMAIN, seen.WAITING) is None


async def test_the_code_on_the_page_adds_it(hass, broker, guest, hass_ws_client):  # noqa: F811
    panel, _flow = await _card(hass, broker, guest)
    message = await _add(hass, hass_ws_client, panel, f"{panel.code[:3]} {panel.code[3:]}", name="Hall")
    assert message["success"], message
    entry = hass.config_entries.async_get_entry(message["result"]["entry_id"])
    assert entry.title == "Hall" and entry.data[CONF_TRANSPORT] == TRANSPORT_WS and entry.data[CONF_LOGIN]
    assert _row(hass) is None and not cards(hass)


async def test_a_wrong_code_adds_nothing_and_the_panel_keeps_waiting(hass, broker, guest, hass_ws_client):  # noqa: F811
    panel, _flow = await _card(hass, broker, guest)
    wrong = f"{(int(panel.code) + 1) % 10**6:06d}"
    message = await _add(hass, hass_ws_client, panel, wrong)
    assert message["error"]["translation_key"] == "pairing_code_wrong"
    assert not added(hass) and _row(hass)
    assert (await _add(hass, hass_ws_client, panel, panel.code))["success"]


async def test_without_the_code_it_is_not_added(hass, broker, guest, hass_ws_client):  # noqa: F811
    await _card(hass, broker, guest)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": NEW, "name": "Hall"})
    assert (await client.receive_json())["error"]["translation_key"] == "pairing_code_wrong"
    assert not added(hass)


async def test_a_code_for_a_panel_that_left_says_so(hass, broker, hass_ws_client):
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": NEW, "code": "123456"})
    assert (await client.receive_json())["error"]["translation_key"] == "pairing_gone"


async def test_its_page_adds_it_after_its_card_was_ignored(hass, broker, guest, hass_ws_client):  # noqa: F811
    panel, _flow = await _card(hass, broker, guest)
    await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_IGNORE}, data={"unique_id": NEW, "title": "Hall"}
    )
    assert _row(hass)["ignored"]
    assert (await _add(hass, hass_ws_client, panel, panel.code))["success"]


async def test_a_removed_panel_pairs_again_from_the_page(hass, broker, guest, hass_ws_client):  # noqa: F811
    await _joined(hass, broker, guest)
    await hass.config_entries.async_remove(added(hass)[0].entry_id)
    await hass.async_block_till_done()
    panel, _flow = await _card(hass, broker, guest)
    assert _row(hass)["code"]
    assert (await _add(hass, hass_ws_client, panel, panel.code))["success"]


async def test_a_join_cancelled_after_the_right_code_can_start_again(hass, broker, guest, hass_ws_client):  # noqa: F811
    panel, flow_id = await _card(hass, broker, guest)
    task = hass.async_create_task(hass.config_entries.flow.async_configure(flow_id, {"code": panel.code}))
    await panel.begun()  # the login is minted and sent
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not broker.secrets.held(NEW)
    hass.config_entries.flow.async_abort(flow_id)
    await panel.close()
    await until(lambda: NEW not in broker.link.live)
    panel, _flow = await _card(hass, broker, guest)
    assert (await _add(hass, hass_ws_client, panel, panel.code))["success"]


async def test_a_card_of_another_broker_makes_way_for_the_code(hass, mqtt_mock, broker, guest, hass_ws_client):  # noqa: F811
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={"source": config_entries.SOURCE_INTEGRATION_DISCOVERY},
        data={CONF_ANNOUNCE: ANNOUNCE | {"id": NEW}, CONF_BROKER: None, seen.CONF_VIA: TRANSPORT_HA},
    )
    assert result["step_id"] != "join", result
    panel = await guest()
    await panel.open()
    await panel.join()
    await until(lambda: (_row(hass) or {}).get("code"))
    assert (await _add(hass, hass_ws_client, panel, panel.code))["success"]


async def test_its_code_is_enough_where_another_broker_would_block_it(hass, broker, guest, hass_ws_client):  # noqa: F811
    panel, _flow = await _card(hass, broker, guest)
    hass.data[seen.discovery_lan.LAN].waiting[NEW].announce.pop("remote", None)
    with patch.object(type(hass.data[INSTALLS_KEY]), "is_reserved", return_value=True):
        assert (_row(hass)["state"], _row(hass)["reason"]) == ("waiting", None)
        assert (await _add(hass, hass_ws_client, panel, panel.code))["success"]


async def test_a_second_code_does_not_end_the_first_ones_card(hass, broker, guest, hass_ws_client):  # noqa: F811
    panel, flow_id = await _card(hass, broker, guest)
    first = hass.async_create_task(hass.config_entries.flow.async_configure(flow_id, {"code": panel.code}))
    await until(lambda: hass.data[seen.discovery_lan.LAN].waiting[NEW].joining)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": NEW, "code": panel.code})
    assert (await client.receive_json())["error"]["translation_key"] == "pairing_busy"
    await panel.answer()
    assert (await first)["type"] == "create_entry"


async def test_a_code_on_the_card_does_not_end_the_pages_attempt(hass, broker, guest, hass_ws_client):  # noqa: F811
    panel, flow_id = await _card(hass, broker, guest)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": NEW, "code": panel.code})
    await until(lambda: hass.data[seen.discovery_lan.LAN].waiting[NEW].joining)
    second = await hass.config_entries.flow.async_configure(flow_id, {"code": panel.code})
    assert second["type"] == "form" and second["errors"] == {"base": "join_busy"}
    await panel.answer()
    assert (await client.receive_json())["success"]


async def test_a_panel_unplugged_while_it_shows_its_code_leaves_the_page(hass, broker, guest):  # noqa: F811
    panel, _flow = await _card(hass, broker, guest)
    told = []
    hass.data[seen.SEEN].async_listen(lambda: told.append(1))
    await panel.close()
    await until(lambda: told)
    assert _row(hass) is None and ir.async_get(hass).async_get_issue(DOMAIN, seen.WAITING) is None


async def test_a_panel_that_cannot_keep_its_login_leaves_none_behind(hass, broker, guest, hass_ws_client):  # noqa: F811
    panel, _flow = await _card(hass, broker, guest)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": NEW, "code": panel.code})
    await panel.begun()
    await panel.say({"ok": False})
    assert (await client.receive_json())["error"]["translation_key"] == "pairing_code_wrong"
    assert not broker.secrets.held(NEW) and _row(hass)["code"]


async def test_a_reconnected_panel_is_listed_once_it_announces_its_code(hass, broker, guest):  # noqa: F811
    panel, _flow = await _card(hass, broker, guest)
    await panel.close()
    await until(lambda: NEW not in broker.link.live)
    again = await guest()
    await again.open()
    await until(lambda: NEW in broker.link.live)
    assert _row(hass) is None  # the old code's nonce is not this connection's
    assert await hass.data[seen.discovery_lan.LAN].async_join(NEW, panel.code) is seen.discovery_lan.JoinEnd.GONE
    await again.join()
    await until(lambda: _row(hass))


# @req HA-295
async def test_an_added_panel_that_forgot_its_server_pairs_again_on_the_page(hass, broker, guest, hass_ws_client):  # noqa: F811
    """Its row says it shows a code, and the code gives the same entry a new login; name and room stay."""
    body = await _joined(hass, broker, guest)
    (entry,) = added(hass)
    hass.config_entries.async_update_entry(entry, title="Hall")
    await hass.async_block_till_done()
    assert _row(hass) is None  # one that has its login is no row here
    panel = await guest()
    await panel.open()
    await panel.join()
    await until(lambda: _row(hass))
    said = {key: _row(hass)[key] for key in ("state", "again", "disabled", "ignored", "code", "name")}
    assert said == {
        "state": "waiting",
        "again": True,
        "disabled": False,
        "ignored": False,
        "code": True,
        "name": "Hall",
    }
    assert ir.async_get(hass).async_get_issue(DOMAIN, seen.WAITING)
    (card,) = cards(hass)
    assert card["step_id"] == "join_again"

    wrong = f"{(int(panel.code) + 1) % 10**6:06d}"
    assert (await _add(hass, hass_ws_client, panel, wrong))["error"]["translation_key"] == "pairing_code_wrong"
    assert [flow["flow_id"] for flow in cards(hass)] == [card["flow_id"]]  # the card stays valid beside the page
    before, kept = dict(entry.data), _device(hass, entry)
    message = await _add(hass, hass_ws_client, panel, panel.code, name="Other", area_id="kitchen")
    assert message["success"] and message["result"]["entry_id"] == entry.entry_id
    assert added(hass) == [entry] and entry.title == "Hall" and _device(hass, entry) == kept and kept[1]
    assert entry.data[CONF_LOGIN] != body["login"] and not broker.secrets.verify(body["login"], body["password"])
    changed = {CONF_LOGIN, CONF_ANNOUNCE}
    assert {k: v for k, v in entry.data.items() if k not in changed} == {
        k: v for k, v in before.items() if k not in changed
    }
    assert _row(hass) is None and not cards(hass)
    assert ir.async_get(hass).async_get_issue(DOMAIN, seen.WAITING) is None


async def test_it_pairs_again_on_the_page_after_its_card_was_closed(hass, broker, guest, hass_ws_client):  # noqa: F811
    await _joined(hass, broker, guest)
    (entry,) = added(hass)
    panel = await guest()
    await panel.open()
    await panel.join()
    await until(lambda: cards(hass))
    hass.config_entries.flow.async_abort(cards(hass)[0]["flow_id"])
    assert _row(hass)["again"]
    message = await _add(hass, hass_ws_client, panel, panel.code)
    assert message["success"] and message["result"]["entry_id"] == entry.entry_id


async def test_a_disabled_panel_pairs_again_and_stays_disabled(hass, broker, guest, hass_ws_client):  # noqa: F811
    body = await _joined(hass, broker, guest)
    (entry,) = added(hass)
    await hass.config_entries.async_set_disabled_by(entry.entry_id, config_entries.ConfigEntryDisabler.USER)
    panel = await _forgets(hass, broker, guest)
    assert _row(hass)["disabled"]
    assert (await _add(hass, hass_ws_client, panel, panel.code))["result"]["entry_id"] == entry.entry_id
    assert entry.disabled_by and entry.data[CONF_LOGIN] != body["login"]


@pytest.mark.parametrize("first", [TRANSPORT_HA, TRANSPORT_WS], ids=["mqtt", "install-link"])
async def test_a_panel_first_added_another_way_pairs_by_its_code(
    hass,
    mqtt_mock,
    broker,
    guest,  # noqa: F811
    hass_ws_client,
    first,
):
    """One from the person's own MQTT server, and one whose install link gave it its login: that login ends."""
    old, data = "dfp_00112233445566aa", {CONF_PANEL_ID: NEW, CONF_TRANSPORT: first, CONF_ANNOUNCE: {"id": NEW, "v": 1}}
    if first == TRANSPORT_WS:
        secret = await broker.secrets.async_mint(old)
        data[CONF_LOGIN] = old
    entry = MockConfigEntry(domain=DOMAIN, unique_id=NEW, title="Hall", data=data)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    if first == TRANSPORT_WS:
        assert broker.secrets.bind(old, NEW) and broker.secrets.verify(old, secret)
    panel = await _forgets(hass, broker, guest)
    assert (await _add(hass, hass_ws_client, panel, panel.code))["result"]["entry_id"] == entry.entry_id
    assert entry.data[CONF_TRANSPORT] == TRANSPORT_WS and entry.data[CONF_LOGIN] != old
    assert broker.secrets.bound(entry.data[CONF_LOGIN]) == NEW and broker.secrets.bound(old) is None
    assert first == TRANSPORT_HA or not broker.secrets.verify(old, secret)


async def test_after_three_wrong_codes_the_new_one_pairs_it_again(hass, broker, guest, hass_ws_client):  # noqa: F811
    body = await _joined(hass, broker, guest)
    (entry,) = added(hass)
    panel = await _forgets(hass, broker, guest)
    first, nonce = panel.code, panel.nonce
    for _ in range(3):
        wrong = f"{(int(first) + 1) % 10**6:06d}"
        message = await _add(hass, hass_ws_client, panel, wrong)
        assert message["error"]["translation_key"] == "pairing_code_wrong"
        assert entry.data[CONF_LOGIN] == body["login"] and broker.secrets.verify(body["login"], body["password"])
    lan = hass.data[seen.discovery_lan.LAN]
    await until(lambda: lan.waiting[NEW].nonce == panel.nonce != nonce)
    assert (await _add(hass, hass_ws_client, panel, panel.code))["result"]["entry_id"] == entry.entry_id


async def test_after_its_code_ran_out_the_next_one_pairs_it_again(hass, broker, guest, hass_ws_client):  # noqa: F811
    await _joined(hass, broker, guest)
    (entry,) = added(hass)
    with patch.object(seen.discovery_lan, "WINDOW", 1.0):
        panel = await _forgets(hass, broker, guest)
        await until(lambda: _row(hass) is None)
        await panel.close()
        panel = await _forgets(hass, broker, guest)
        assert (await _add(hass, hass_ws_client, panel, panel.code))["result"]["entry_id"] == entry.entry_id


@pytest.mark.parametrize("where", ["page", "card"])
async def test_a_panel_removed_while_it_shows_a_code_is_added_as_a_new_one(hass, broker, guest, hass_ws_client, where):  # noqa: F811
    """Its entry is gone, so its card asks again, as for a new panel, and mints nothing before that."""
    await _joined(hass, broker, guest)
    (entry,) = added(hass)
    panel = await _forgets(hass, broker, guest)
    (card,) = cards(hass)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    if NEW not in broker.link.live:  # its session may end with the entry: it comes back by itself
        await panel.open()
        await panel.join()
    await until(lambda: (_row(hass) or {}).get("again") is False)
    if where == "page":
        assert (await _add(hass, hass_ws_client, panel, panel.code, name="Porch"))["success"]
    else:
        asked = await hass.config_entries.flow.async_configure(card["flow_id"], {"code": panel.code})
        assert (asked["type"], asked["step_id"]) == ("form", "join") and not broker.secrets.held(NEW)
        result, _body = await _try(hass, card["flow_id"], panel.code, panel)
        assert result["type"] == "create_entry"
    assert len(added(hass)) == 1 and added(hass)[0].entry_id != entry.entry_id


async def test_after_a_restart_of_home_assistant_it_still_pairs_again(hass, broker, guest, hass_ws_client):  # noqa: F811
    """What a restart leaves: the entry and the logins, and neither the card nor the code it was for."""
    await _joined(hass, broker, guest)
    (entry,) = added(hass)
    panel = await _forgets(hass, broker, guest)
    await panel.close()
    await until(lambda: NEW not in broker.link.live)
    hass.data[seen.discovery_lan.LAN].drop(NEW)
    await hass.config_entries.async_reload(entry.entry_id)
    assert not cards(hass) and _row(hass) is None
    panel = await _forgets(hass, broker, guest)
    assert [card["step_id"] for card in cards(hass)] == ["join_again"]
    assert (await _add(hass, hass_ws_client, panel, panel.code))["result"]["entry_id"] == entry.entry_id
