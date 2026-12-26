"""A panel that shows a code is on Displays → Panels, and its code there adds it (PROV-2, SEC-36)."""

from __future__ import annotations

import asyncio
import json
from unittest.mock import patch

from homeassistant import config_entries
from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.lumilang import seen
from custom_components.lumilang.const import (
    CONF_ANNOUNCE,
    CONF_BROKER,
    CONF_LOGIN,
    CONF_TRANSPORT,
    DOMAIN,
    INSTALLS_KEY,
    TRANSPORT_HA,
    TRANSPORT_WS,
)

from .conftest import ANNOUNCE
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
    assert message["error"]["translation_key"] == "pairing_code_renewed"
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
    panel.close()
    await until(lambda: told)
    assert _row(hass) is None and ir.async_get(hass).async_get_issue(DOMAIN, seen.WAITING) is None


async def test_a_panel_that_cannot_keep_its_login_says_so(hass, broker, guest, hass_ws_client):  # noqa: F811
    panel, _flow = await _card(hass, broker, guest)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/add", "panel_id": NEW, "code": panel.code})
    challenge = (await panel.adopt_message())[2:]
    made = mac(panel.code, f"proof.{panel.nonce}.{challenge}")
    await panel.send(publish(f"disp/{NEW}/up/adopt", json.dumps({"proof": made}).encode()))
    await panel.adopt_message()
    await panel.send(publish(f"disp/{NEW}/up/adopt", b'{"ok":false}'))
    assert (await client.receive_json())["error"]["translation_key"] == "pairing_declined"
    assert not broker.secrets.held(NEW) and _row(hass) is None


async def test_a_reconnected_panel_is_listed_once_it_announces_its_code(hass, broker, guest):  # noqa: F811
    panel, _flow = await _card(hass, broker, guest)
    panel.close()
    await until(lambda: NEW not in broker.link.live)
    again = await guest()
    await again.open()
    await until(lambda: NEW in broker.link.live)
    assert _row(hass) is None  # the old code's nonce is not this connection's
    assert await hass.data[seen.discovery_lan.LAN].async_join(NEW, panel.code) is seen.discovery_lan.JoinEnd.GONE
    await again.join()
    await until(lambda: _row(hass))
