"""A panel that shows a code is on Displays → Panels, and its code there adds it (PROV-2, SEC-36)."""

from __future__ import annotations

import asyncio
import json

from homeassistant import config_entries
from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.lumilang import seen
from custom_components.lumilang.const import CONF_LOGIN, CONF_TRANSPORT, DOMAIN, TRANSPORT_WS

from .test_lan_join import NEW, _card, _joined, cards, guest, mac  # noqa: F401  (guest: the fixture)
from .wslink_wire import publish, until


def _row(hass) -> dict | None:
    return next((row for row in hass.data[seen.SEEN].rows() if row["panel_id"] == NEW), None)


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
    assert not hass.config_entries.async_entries(DOMAIN) and _row(hass)
    assert (await _add(hass, hass_ws_client, panel, panel.code))["success"]


async def test_without_the_code_it_is_not_added(hass, broker, guest, hass_ws_client):  # noqa: F811
    await _card(hass, broker, guest)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": NEW, "name": "Hall"})
    assert (await client.receive_json())["error"]["translation_key"] == "pairing_code_wrong"
    assert not hass.config_entries.async_entries(DOMAIN)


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
    await hass.config_entries.async_remove(hass.config_entries.async_entries(DOMAIN)[0].entry_id)
    await hass.async_block_till_done()
    panel, _flow = await _card(hass, broker, guest)
    assert _row(hass)["code"]
    assert (await _add(hass, hass_ws_client, panel, panel.code))["success"]


async def test_a_join_cancelled_after_the_right_code_can_start_again(hass, broker, guest, hass_ws_client):  # noqa: F811
    panel, flow_id = await _card(hass, broker, guest)
    task = hass.async_create_task(hass.config_entries.flow.async_configure(flow_id, {"code": panel.code}))
    challenge = await panel.adopt_message()
    made = mac(panel.code, f"proof.{panel.nonce}.{challenge[2:]}")
    await panel.send(publish(f"disp/{NEW}/up/adopt", json.dumps({"proof": made}).encode()))
    await panel.adopt_message()  # the login is minted and sent
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert not broker.secrets.held(NEW)
    hass.config_entries.flow.async_abort(flow_id)
    panel.close()
    await until(lambda: NEW not in broker.link.live)
    panel, _flow = await _card(hass, broker, guest)
    assert (await _add(hass, hass_ws_client, panel, panel.code))["success"]


async def test_a_card_of_another_broker_does_not_get_the_code(hass, broker, guest, hass_ws_client):  # noqa: F811
    _panel, flow_id = await _card(hass, broker, guest)
    hass.config_entries.flow._progress[flow_id].cur_step["step_id"] = "confirm"
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": NEW, "code": "123456"})
    message = await client.receive_json()
    assert message["error"]["code"] == "not_added" and not hass.config_entries.async_entries(DOMAIN)
