"""Rotation and Rotation method (HA-87): the panel's report, the turn on trial, and a turn that did not hold."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang import rotation
from custom_components.lumilang.const import DOMAIN

from .conftest import fire, published

DEGREES = "select.kitchen_panel_rotation"
METHOD = "select.kitchen_panel_rotation_method"
MODES = "auto,controller,cpu"


def _device(degrees: int = 0, chosen: str = "auto", modes: str | None = MODES) -> dict:
    display = {"bus": "rgb", "rotation": degrees, "rotate_by": "cpu", "rotate_set": chosen}
    if modes is not None:
        display["rotate_modes"] = modes
    return {"v": 1, "display": display}


async def _online(hass, device: dict | None = None) -> None:
    fire(hass, "up/status", "online", retain=True)
    if device is not None:
        fire(hass, "up/device", device, retain=True)
    await hass.async_block_till_done()


async def _choose(hass, mqtt_mock, entity: str, option: str, *replies: str) -> tuple[asyncio.Task, list[str]]:
    """Pick `option`; the panel answers the tagged line with `replies` (`{tag}` filled). The task is not awaited."""
    sent_before = len(published(mqtt_mock, "dn/ctrl"))
    task = hass.async_create_task(
        hass.services.async_call("select", "select_option", {"entity_id": entity, "option": option}, blocking=True)
    )
    for _ in range(20):
        await asyncio.sleep(0)
        if len(sent := published(mqtt_mock, "dn/ctrl")) > sent_before:
            break
    line, retain = sent[-1]
    tag, verb, *words = line.split(" ")
    assert tag.startswith("#") and verb == "ROTATE" and retain is False
    for reply in replies:
        fire(hass, "up/ctrl", reply.replace("{tag}", tag[1:]))
    return task, words


def _ok(degrees: int = 90) -> tuple[str, ...]:
    answer = f'@@ROTATE {{"rotation":{degrees},"by":"cpu","result":"ESP_OK","refused":0,"line":"x"}}'
    return "@@BEGIN {tag}", answer, "@@DONE {tag}"


def _issue(hass, entry):
    return ir.async_get(hass).async_get_issue(DOMAIN, f"rotation_reverted.{entry.entry_id}")


async def _turned(hass, mqtt_mock, option: str = "90") -> list[str]:
    task, words = await _choose(hass, mqtt_mock, DEGREES, option, *_ok(int(option)))
    await task
    return words


async def test_no_report_no_entities(hass, panel_entry):
    await _online(hass)
    assert hass.states.get(DEGREES) is None and hass.states.get(METHOD) is None


async def test_a_panel_that_names_no_modes_has_only_the_rotation(hass, panel_entry):
    await _online(hass, _device(90, modes=None))
    assert hass.states.get(DEGREES).state == "90"
    assert hass.states.get(DEGREES).attributes["options"] == ["0", "90", "180", "270"]
    assert hass.states.get(METHOD) is None


async def test_the_method_offers_what_the_panel_lists_and_shows_its_choice(hass, panel_entry):
    await _online(hass, _device(180, chosen="cpu", modes="auto,cpu"))
    state = hass.states.get(METHOD)
    assert state.attributes["options"] == ["auto", "cpu"]  # a rgb panel without a command channel: no controller
    assert (state.state, state.attributes["path"]) == ("cpu", "cpu")
    assert hass.states.get(DEGREES).state == "180"
    fire(hass, "up/device", _device(0, chosen="auto", modes="auto,cpu,ppa"))
    await hass.async_block_till_done()
    assert hass.states.get(METHOD).attributes["options"] == ["auto", "cpu", "ppa"]  # only what a panel says
    assert hass.states.get(METHOD).state == "auto"


async def test_both_are_unavailable_while_the_panel_is_offline(hass, panel_entry):
    fire(hass, "up/device", _device(90), retain=True)
    await hass.async_block_till_done()
    assert hass.states.get(DEGREES).state == "unavailable"  # a retained report is not now
    await _online(hass)
    fire(hass, "up/health", {"up_ms": 5})
    await hass.async_block_till_done()
    assert hass.states.get(DEGREES).state == "90"
    fire(hass, "up/status", "offline")
    await hass.async_block_till_done()
    assert hass.states.get(DEGREES).state == hass.states.get(METHOD).state == "unavailable"


async def test_a_turn_sends_rotate_and_shows_the_report_not_the_request(hass, mqtt_mock, panel_entry):
    await _online(hass, _device(0))
    assert await _turned(hass, mqtt_mock, "90") == ["90"]
    state = hass.states.get(DEGREES)
    assert state.state == "0"  # the panel has not said it turned
    assert (state.attributes["confirmation"], state.attributes["requested"]) == ("pending", "90°")
    assert hass.states.get(METHOD).attributes["confirmation"] == "pending"
    fire(hass, "up/device", _device(90))
    await hass.async_block_till_done()
    assert hass.states.get(DEGREES).state == "90"


async def test_the_method_sends_its_word(hass, mqtt_mock, panel_entry):
    await _online(hass, _device(0))
    task, words = await _choose(hass, mqtt_mock, METHOD, "cpu", *_ok(0))
    await task
    assert words == ["cpu"]
    assert hass.states.get(METHOD).attributes["requested"] == "cpu"


async def test_a_confirmed_verdict_ends_the_trial(hass, mqtt_mock, panel_entry):
    await _online(hass, _device(0))
    await _turned(hass, mqtt_mock)
    fire(hass, "up/setup", {"t": "setup", "confirmed": True, "id": "x"})
    await hass.async_block_till_done()
    assert hass.states.get(DEGREES).attributes["confirmation"] == "confirmed"
    assert _issue(hass, panel_entry) is None


async def test_a_reverted_verdict_says_so_and_the_select_follows_the_panel_back(hass, mqtt_mock, panel_entry, caplog):
    await _online(hass, _device(0))
    await _turned(hass, mqtt_mock)
    fire(hass, "up/device", _device(90))
    await hass.async_block_till_done()
    with caplog.at_level(logging.WARNING):
        fire(hass, "up/setup", {"t": "setup", "reverted": True, "note": "not confirmed on the glass (timeout)"})
        await hass.async_block_till_done()
    assert hass.states.get(DEGREES).attributes["confirmation"] == "reverted"
    assert "rotation to 90° reverted: not confirmed on the panel" in caplog.text
    assert _issue(hass, panel_entry) is not None
    fire(hass, "up/device", _device(0))
    await hass.async_block_till_done()
    assert hass.states.get(DEGREES).state == "0"


async def test_a_later_confirmed_turn_closes_the_issue(hass, mqtt_mock, panel_entry):
    await _online(hass, _device(0))
    await _turned(hass, mqtt_mock)
    fire(hass, "up/setup", {"t": "setup", "reverted": True})
    await hass.async_block_till_done()
    assert _issue(hass, panel_entry) is not None
    await _turned(hass, mqtt_mock, "180")
    fire(hass, "up/setup", {"t": "setup", "confirmed": True})
    await hass.async_block_till_done()
    assert _issue(hass, panel_entry) is None


async def test_a_verdict_with_no_turn_of_ours_is_not_ours(hass, panel_entry):
    await _online(hass, _device(0))
    fire(hass, "up/setup", {"t": "setup", "reverted": True})
    await hass.async_block_till_done()
    assert _issue(hass, panel_entry) is None and "confirmation" not in hass.states.get(DEGREES).attributes


async def _past_the_wait(hass) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=rotation.TRIAL_WAIT + 1))
    await hass.async_block_till_done()


async def test_no_verdict_and_the_panel_still_shows_the_turn_is_confirmed(hass, mqtt_mock, panel_entry):
    await _online(hass, _device(0))
    await _turned(hass, mqtt_mock)
    fire(hass, "up/device", _device(90))
    await _past_the_wait(hass)
    assert hass.states.get(DEGREES).attributes["confirmation"] == "confirmed"
    assert _issue(hass, panel_entry) is None


async def test_no_verdict_and_the_panel_back_where_it_was_is_reverted(hass, mqtt_mock, panel_entry):
    await _online(hass, _device(0))
    await _turned(hass, mqtt_mock)
    await _past_the_wait(hass)  # a published image reports no verdict; its report never moved
    assert hass.states.get(DEGREES).attributes["confirmation"] == "reverted"
    assert _issue(hass, panel_entry) is not None


async def test_a_panel_gone_quiet_is_unknown_until_it_reports(hass, mqtt_mock, panel_entry):
    await _online(hass, _device(0))
    await _turned(hass, mqtt_mock)
    fire(hass, "up/status", "offline")
    await _past_the_wait(hass)
    assert panel_entry.runtime_data.rotation.turn.state == "unknown"  # the entity itself is unavailable meanwhile
    assert _issue(hass, panel_entry) is None
    fire(hass, "up/status", "online")
    fire(hass, "up/device", _device(0))  # it restarted into the last confirmed rotation
    await hass.async_block_till_done()
    assert hass.states.get(DEGREES).attributes["confirmation"] == "reverted"


async def test_a_refusal_is_an_error_and_no_trial(hass, mqtt_mock, panel_entry):
    await _online(hass, _device(0))
    refusal = '@@ROTATE {"rotation":0,"by":"cpu","result":"ESP_ERR_NOT_SUPPORTED","refused":0,"line":"x"}'
    task, _ = await _choose(hass, mqtt_mock, DEGREES, "90", "@@BEGIN {tag}", refusal, "@@DONE {tag}")
    with pytest.raises(HomeAssistantError) as err:
        await task
    assert err.value.translation_key == "rotation_refused"
    assert err.value.translation_placeholders["result"] == "ESP_ERR_NOT_SUPPORTED"
    assert "confirmation" not in hass.states.get(DEGREES).attributes


async def test_a_panel_that_does_not_answer_is_an_error_not_silence(hass, mqtt_mock, panel_entry, monkeypatch):
    from custom_components.lumilang import control

    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.05)
    await _online(hass, _device(0))
    with pytest.raises(HomeAssistantError) as err:
        await hass.services.async_call("select", "select_option", {"entity_id": DEGREES, "option": "90"}, blocking=True)
    assert err.value.translation_key == "rotation_no_answer"
    assert "confirmation" not in hass.states.get(DEGREES).attributes
