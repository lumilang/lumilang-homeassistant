"""A panel and an integration of different ages: one notice with the update that solves it, and a panel that shares no
number is sent nothing but that request. @req HA-314 @req PRO-1
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from homeassistant.components.repairs import DOMAIN as REPAIRS
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang import compatible
from custom_components.lumilang.config_flow import parse_announce
from custom_components.lumilang.const import DOMAIN

from .conftest import fire, published

VECTORS = Path(__file__).parents[1] / "lumilang-interfaces" / "vectors" / "announce.json"


def notices(hass) -> list[str]:
    found = [i.partition(".")[0] for d, i in ir.async_get(hass).issues if d == DOMAIN]
    return [one for one in found if one in compatible.NOTICES]


def asked(mqtt_mock) -> list[str]:
    return [payload for payload, retain in published(mqtt_mock, "dn/update") if not retain]


async def settle() -> None:
    for _ in range(20):
        await asyncio.sleep(0)


@pytest.mark.skipif(not VECTORS.exists(), reason="the pinned lumilang-interfaces has no announce vectors yet")
def test_every_panel_of_the_vectors_is_offered_and_its_numbers_read():
    for case in json.loads(VECTORS.read_text())["cases"]:
        said = case["say"]
        assert parse_announce(f"disp/{said['id']}/up/announce", json.dumps(said)) is not None, case["name"]
        assert list(compatible.spoken(said)) == case["home"], case["name"]


@pytest.mark.parametrize("said", [None, "1", [], [1], [0, 1], [2, 1], [True, True], [1, 2, 3], {"1": 1}])
def test_a_range_that_is_none_reads_as_the_first_number(said):
    assert compatible.spoken({"home": said}) == (1, 1)


async def test_a_released_panel_and_one_that_adds_a_number_have_no_notice(hass, mqtt_mock, panel_entry, announce):
    for more in ({}, {"home": [1, 1]}, {"home": [1, 3], "not_known_yet": {"a": 1}}):
        fire(hass, "up/announce", {**announce, **more})
        await hass.async_block_till_done()
        assert notices(hass) == [] and asked(mqtt_mock) == []


async def test_a_home_too_old_says_so_keeps_the_last_screen_and_ends_with_the_update(
    hass, mqtt_mock, panel_entry, announce
):
    panel = panel_entry.runtime_data
    fire(hass, "up/status", "online")
    fire(hass, "up/announce", {**announce, "home": [2, 3]})
    await hass.async_block_till_done()
    assert notices(hass) == ["integration_outdated"] and asked(mqtt_mock) == []
    sent = len(published(mqtt_mock, "dn/lumilang/doc"))
    hass.states.async_set("light.kitchen", "on")
    await panel.async_show_spec({"tiles": ["light.kitchen"]})
    assert len(published(mqtt_mock, "dn/lumilang/doc")) == sent, "a screen it would not read was sent"

    fire(hass, "up/announce", {**announce, "home": [1, 3]})
    fire(hass, "up/status", "online")
    await hass.async_block_till_done()
    assert notices(hass) == []
    assert len(published(mqtt_mock, "dn/lumilang/doc")) > sent, "the held screen never went out"


async def test_a_panel_that_announces_itself_before_it_is_online_is_asked_too(
    hass, mqtt_mock, panel_entry, announce, monkeypatch
):
    monkeypatch.setattr(compatible, "SPEAKS", (2, 2))
    fire(hass, "up/announce", announce)
    await settle()
    assert notices(hass) == ["panel_outdated"] and asked(mqtt_mock) == []
    fire(hass, "up/status", "online")
    await settle()
    fire(hass, "up/update", "0 updates are off on this panel")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert asked(mqtt_mock) == [compatible.UPDATE_PAGE]


async def test_a_panel_too_old_is_asked_once_for_each_firmware(hass, mqtt_mock, panel_entry, announce, monkeypatch):
    monkeypatch.setattr(compatible, "SPEAKS", (2, 2))
    fire(hass, "up/status", "online")
    for fw in ("0.1.3+aa.1", "0.1.3+aa.1", "0.1.3+bb.2"):
        fire(hass, "up/announce", {**announce, "fw": fw})
        await settle()
        fire(hass, "up/update", "0 updates are off on this panel")
        await hass.async_block_till_done(wait_background_tasks=True)
    assert notices(hass) == ["panel_outdated"]
    assert asked(mqtt_mock) == [compatible.UPDATE_PAGE] * 2


async def test_a_screen_drawn_in_part_offers_the_update_and_a_whole_one_ends_it(hass, mqtt_mock, panel_entry):
    fire(hass, "up/lumilang/report", {"t": "built", "id": "x", "nodes": 4, "unknown_types": 1, "ignored_props": 0})
    await hass.async_block_till_done()
    assert notices(hass) == ["screen_drawn_partly"] and asked(mqtt_mock) == []
    fire(hass, "up/lumilang/report", {"t": "built", "id": "x", "nodes": 5, "unknown_types": 0, "ignored_props": 2})
    await hass.async_block_till_done()
    assert notices(hass) == []


@pytest.mark.parametrize(
    ("steps", "reason"),
    [
        (["0 checking", "0 updating", "5 downloading"], "updating"),
        (["0 checking", "100 already up to date"], "newest"),
        (["0 updates are off on this panel"], "off"),
        (["0 checking", "0 could not reach the update page"], "offline"),
        (["0 checking", "0 image rejected"], "failed"),
        ([], "no_answer"),
    ],
)
async def test_one_press_asks_the_panel_and_says_what_came_of_it(
    hass, mqtt_mock, panel_entry, hass_client, monkeypatch, announce, steps, reason
):
    fire(hass, "up/announce", {**announce, "fw": "0.1.3+aa.1"})
    monkeypatch.setattr(compatible, "ANSWER_SECONDS", 0.5)
    fire(hass, "up/lumilang/report", {"t": "built", "id": "x", "unknown_types": 1})
    await hass.async_block_till_done()
    assert await async_setup_component(hass, REPAIRS, {})
    client = await hass_client()
    issue = f"screen_drawn_partly.{panel_entry.entry_id}"
    flow = await (await client.post("/api/repairs/issues/fix", json={"handler": DOMAIN, "issue_id": issue})).json()
    assert flow["step_id"] == "update"
    press = asyncio.create_task(client.post(f"/api/repairs/issues/fix/{flow['flow_id']}", json={}))
    for _ in range(100):
        if asked(mqtt_mock):
            break
        await asyncio.sleep(0.01)
    assert asked(mqtt_mock) == [compatible.UPDATE_PAGE]
    for step in steps:
        fire(hass, "up/update", step)
    done = await (await press).json()
    assert (done["type"], done["reason"]) == ("abort", reason)
    left = "screen_unknown_part" if reason == "newest" else "screen_drawn_partly"  # no update helps: change the design
    assert notices(hass) == [left], "the repair goes when it is solved, not when it is asked"


async def test_a_panel_silent_while_it_installs_has_answered_when_it_is_back_with_other_firmware(
    hass, mqtt_mock, panel_entry, announce
):
    panel = panel_entry.runtime_data
    fire(hass, "up/announce", {**announce, "fw": "0.1.3+aa.1"})
    fire(hass, "up/status", "online")
    await settle()
    asking = hass.async_create_task(compatible.async_ask(panel))
    await settle()
    assert not asking.done()
    fire(hass, "up/announce", {**announce, "fw": "0.1.3+bb.2"})
    assert await asking == compatible.UPDATING and panel.update_steps is None


async def test_with_no_newer_firmware_the_notice_says_to_change_the_design_until_either_changes(
    hass, mqtt_mock, panel_entry, announce
):
    panel = panel_entry.runtime_data
    partly = {"t": "built", "id": "x", "unknown_types": 1}
    fire(hass, "up/announce", {**announce, "fw": "0.1.3+aa.1"})
    fire(hass, "up/lumilang/report", partly)
    asking = hass.async_create_task(compatible.async_ask(panel))
    await settle()
    fire(hass, "up/update", "100 already up to date")
    assert await asking == compatible.NEWEST
    assert notices(hass) == ["screen_unknown_part"]
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"screen_unknown_part.{panel_entry.entry_id}")
    assert not issue.is_fixable, "a button that cannot help"
    fire(hass, "up/lumilang/report", {**partly, "unknown_types": 0})
    await hass.async_block_till_done()
    assert notices(hass) == []

    fire(hass, "up/lumilang/report", partly)
    fire(hass, "up/announce", {**announce, "fw": "0.1.3+bb.2"})
    await hass.async_block_till_done()
    assert notices(hass) == ["screen_drawn_partly"], "other firmware: an update may help again"


async def test_a_sleeping_panel_too_old_is_sent_no_screen_until_it_speaks_the_number(
    hass, mqtt_mock, panel_entry, announce, monkeypatch
):
    panel = panel_entry.runtime_data
    hass.states.async_set("light.kitchen", "on")
    fire(hass, "up/announce", {**announce, "home": [1, 1]})
    fire(hass, "up/status", "sleeping", retain=True)
    await hass.async_block_till_done()
    await panel.async_show_spec({"tiles": ["light.kitchen"]})  # held for its next wake
    mqtt_mock.async_publish.reset_mock()
    monkeypatch.setattr(compatible, "SPEAKS", (2, 2))
    await panel.async_show_spec({"tiles": ["light.kitchen"], "title": "Kitchen"})
    await panel._async_release()
    panel._wake()
    await settle()
    for leaf in ("doc", "state", "rev"):
        assert published(mqtt_mock, f"dn/lumilang/{leaf}") == [], f"a sleeping panel too old was sent its {leaf}"

    fire(hass, "up/announce", {**announce, "fw": "0.1.3+bb.2", "home": [1, 2]})
    await settle()
    panel._wake()
    await hass.async_block_till_done()
    sent = [json.loads(doc) for doc, _retain in published(mqtt_mock, "dn/lumilang/doc") if doc]
    assert sent and sent[-1]["id"] == "ha_kitchen", "the newest kept screen never went out"


async def test_no_preview_and_no_question_go_to_a_panel_that_shares_no_number(
    hass, mqtt_mock, panel_entry, announce, hass_ws_client
):
    fire(hass, "up/announce", {**announce, "home": [2, 3]})
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    design = {"name": "D", "tiles": []}
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/designs/preview", "panel_id": panel_entry.runtime_data.panel_id, "design": design}
    )
    answer = await client.receive_json()
    assert answer["error"]["code"] == "outdated" and "newer LumiLang" in answer["error"]["message"]
    asks = panel_entry.runtime_data.asks
    assert await asks._async_put(None) is False, "a question nobody could read was asked"
    assert published(mqtt_mock, "dn/lumilang/doc") == []
