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
    hass, mqtt_mock, panel_entry, hass_client, monkeypatch, steps, reason
):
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
    assert notices(hass) == ["screen_drawn_partly"], "the repair goes when it is solved, not when it is asked"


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
