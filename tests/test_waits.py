"""A tap's wait: the tile says working after a beat, failed when nothing answered, and never flickers."""  # @req HA-23

from __future__ import annotations

import asyncio
from datetime import timedelta
import json

from homeassistant.core import Context
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed, async_mock_service

from custom_components.lumilang.tiles import WHILE_CAP

from .conftest import ANNOUNCE, fire, published

pytestmark = pytest.mark.usefixtures("confirmed", "instant_setpoints")  # what asks first is test_asking.py's


@pytest.fixture
def announce() -> dict:
    return {**ANNOUNCE, "caps": [WHILE_CAP]}


async def _idle(hass) -> None:
    """Until what HA dispatched a tick later, and the patch the panel sends a tick after that, are done."""
    for _ in range(3):
        await hass.async_block_till_done()
        await asyncio.sleep(0)
    await hass.async_block_till_done()


async def _show(hass, panel_entry, *tiles) -> None:
    await panel_entry.runtime_data.async_show_spec({"tiles": list(tiles) or ["light.kitchen"]})
    await _idle(hass)


async def _tap(hass, verb: str = "t0.tap", value: int = 1) -> None:
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": verb, "from": "", "value": value})
    await _idle(hass)


async def _after(hass, seconds: float) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await _idle(hass)


def _patches(mqtt_mock) -> list[dict]:
    return [json.loads(p) for p, _ in published(mqtt_mock, "dn/lumilang/patch")]


def _busy(mqtt_mock, tid: str = "t0") -> list[int]:
    return [p[f"{tid}.busy"] for p in _patches(mqtt_mock) if f"{tid}.busy" in p]


async def test_a_tap_waits_and_the_entitys_change_ends_it(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.kitchen", "off")
    async_mock_service(hass, "light", "turn_on")
    await _show(hass, panel_entry)
    assert panel_entry.runtime_data.screen["state"]["t0.busy"] == 0
    await _tap(hass)
    assert _busy(mqtt_mock) == []  # under the beat: nothing to see yet
    await _after(hass, 0.2)
    assert _busy(mqtt_mock) == [1]
    hass.states.async_set("light.kitchen", "on")
    await _idle(hass)
    # The clearing and the state it waited for leave in one patch: the tile never shows one without the other.
    assert _patches(mqtt_mock)[-1] == {"t0.busy": 0, "t0.on": 1, "t0.tone": 1, "t0.txt": "On"}
    await _after(hass, 5)
    assert _busy(mqtt_mock) == [1, 0]  # its timeout finds nothing left to fail


async def test_an_answer_under_the_beat_never_shows_the_wait(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.kitchen", "off")
    async_mock_service(hass, "light", "turn_on")
    await _show(hass, panel_entry)
    await _tap(hass)
    hass.states.async_set("light.kitchen", "on")  # no clock has moved: well under the beat
    await _idle(hass)
    await _after(hass, 5)
    assert _busy(mqtt_mock) == []
    assert _patches(mqtt_mock)[-1]["t0.on"] == 1


async def test_a_script_error_shows_failed_then_what_the_entity_is(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.kitchen", "off")

    async def refuse(call) -> None:
        raise HomeAssistantError("bulb unreachable")

    hass.services.async_register("light", "turn_on", refuse)
    await _show(hass, panel_entry)
    await _tap(hass)
    failed = _patches(mqtt_mock)[-1]
    assert failed["t0.busy"] == 2
    assert failed["t0.on"] == 0  # the tap had flipped the tile ahead of the answer: put back
    await _after(hass, 1.6)
    assert _busy(mqtt_mock) == [2, 0]


async def test_no_answer_within_the_time_shows_failed(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.kitchen", "off")
    async_mock_service(hass, "light", "turn_on")
    await _show(hass, panel_entry)
    await _tap(hass)
    await _after(hass, 1.0)
    assert _busy(mqtt_mock) == [1]
    await _after(hass, 2.6)
    assert _busy(mqtt_mock) == [1, 2]
    assert _patches(mqtt_mock)[-1]["t0.on"] == 0
    await _after(hass, 4)
    assert _busy(mqtt_mock) == [1, 2, 0]


async def test_a_lock_gets_longer_than_a_light(hass, mqtt_mock, panel_entry):
    hass.states.async_set("lock.door", "unlocked")
    async_mock_service(hass, "lock", "lock")
    await _show(hass, panel_entry, "lock.door")
    await _tap(hass)
    await _after(hass, 2.2)
    assert _busy(mqtt_mock) == [1]
    await _after(hass, 3.5)
    assert _busy(mqtt_mock) == [1, 2]


async def test_an_unavailable_entity_fails_when_the_script_ends(hass, mqtt_mock, panel_entry):
    # HA skips an unavailable target without an error: the script ends, and no state will follow.
    hass.states.async_set("light.kitchen", "unavailable")
    async_mock_service(hass, "light", "turn_on")
    await _show(hass, panel_entry)
    await _tap(hass)
    assert _busy(mqtt_mock) == [2]


async def test_a_change_of_the_state_answers_whatever_its_context(hass, mqtt_mock, panel_entry):
    """A device reporting for itself answers under a context of its own."""
    hass.states.async_set("light.kitchen", "off")
    async_mock_service(hass, "light", "turn_on")
    await _show(hass, panel_entry)
    await _tap(hass)
    await _after(hass, 0.2)
    hass.states.async_set("light.kitchen", "on", context=Context())
    await _idle(hass)
    await _after(hass, 5)
    assert _busy(mqtt_mock) == [1, 0]


async def test_a_lock_takes_no_second_tap_while_it_moves(hass, mqtt_mock, panel_entry):
    hass.states.async_set("lock.door", "unlocked")
    calls = async_mock_service(hass, "lock", "lock")
    await _show(hass, panel_entry, "lock.door")
    await _tap(hass)
    await _tap(hass)
    assert len(calls) == 1
    assert _patches(mqtt_mock)[-1]["t0.on"] == 0  # its local flip is put back


async def test_the_tap_that_opens_a_locks_confirm_waits_for_nothing(hass, mqtt_mock, panel_entry):
    """Locked, the tap only opens the confirm sheet and calls nothing: it showed busy, then failed, 3 s later."""
    hass.states.async_set("lock.door", "locked")
    await _show(hass, panel_entry, "lock.door")
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": "t0.tap", "from": "t0.sheet", "value": 1})
    await _idle(hass)
    await _after(hass, 5)
    assert _busy(mqtt_mock) == []


async def test_the_first_patch_after_a_tap_is_not_debounced(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.kitchen", "off")
    hass.states.async_set("sensor.x", "1")
    async_mock_service(hass, "light", "turn_on")
    await _show(hass, panel_entry, "light.kitchen", "sensor.x")
    await _tap(hass)
    hass.states.async_set("light.kitchen", "on")
    await _idle(hass)
    assert _patches(mqtt_mock)[-1]["t0.on"] == 1  # no clock moved: nothing waited for the debounce


async def test_a_change_no_tap_asked_for_is_still_debounced(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.kitchen", "off")
    await _show(hass, panel_entry)
    hass.states.async_set("light.kitchen", "on")
    await _idle(hass)
    assert _patches(mqtt_mock) == []
    await _after(hass, 0.2)
    assert _patches(mqtt_mock)[-1]["t0.on"] == 1


async def test_a_tile_with_its_own_tap_has_no_wait(hass, mqtt_mock, panel_entry):
    own = {"entity": "light.kitchen", "tap": [{"action": "script.turn_on", "target": {"entity_id": "script.x"}}]}
    await _show(hass, panel_entry, own)
    assert "t0.busy" not in panel_entry.runtime_data.screen["state"]


async def test_a_panel_without_the_while_look_gets_no_wait(hass, mqtt_mock, panel_entry, announce):
    """No look to draw it: a wait would only cost patches."""
    fire(hass, "up/announce", {**announce, "caps": []})
    await _idle(hass)
    hass.states.async_set("light.kitchen", "off")
    async_mock_service(hass, "light", "turn_on")
    await _show(hass, panel_entry)
    await _tap(hass)
    await _after(hass, 5)
    assert _busy(mqtt_mock) == []


VALUE_TILES = pytest.mark.parametrize(
    ("tile", "attrs", "service", "verb", "value"),
    [
        ({"entity": "light.kitchen", "size": "2x1"}, {"brightness": 128}, "light.turn_on", "t0.lvl", 40),
        ("climate.living", {"temperature": 20}, "climate.set_temperature", "t0.sp", 22),
    ],
    ids=["slider", "climate"],
)


async def _value_tile(hass, mqtt_mock, panel_entry, tile, attrs, service, verb):
    entity = tile["entity"] if isinstance(tile, dict) else tile
    hass.states.async_set(entity, "heat" if entity.startswith("climate.") else "on", attrs)
    calls = async_mock_service(hass, *service.split("."))
    await _show(hass, panel_entry, tile)
    assert verb in panel_entry.runtime_data.screen["actions"]
    return entity, calls


def _release(hass, verb: str, value: float) -> None:
    fire(hass, "up/lumilang/emit", {"doc": "ha_screen", "v": verb, "from": verb, "value": value})


@VALUE_TILES
async def test_a_release_to_the_entitys_own_value_is_no_wait(
    hass, mqtt_mock, panel_entry, tile, attrs, service, verb, value
):
    """A release that sets what the entity already is: nothing would answer it, so it neither waits nor fails."""
    _, calls = await _value_tile(hass, mqtt_mock, panel_entry, tile, attrs, service, verb)
    _release(hass, verb, panel_entry.runtime_data._bindings.values[verb])
    await _idle(hass)
    await _after(hass, 5)
    assert len(calls) == 1
    assert _busy(mqtt_mock) == []


@VALUE_TILES
async def test_a_release_nothing_answers_shows_failed_then_the_real_value(  # @req #126
    hass, mqtt_mock, panel_entry, tile, attrs, service, verb, value
):
    """The entity never answers: the tile shows it failed, and its real value goes back for the panel to show."""
    _, calls = await _value_tile(hass, mqtt_mock, panel_entry, tile, attrs, service, verb)
    real = panel_entry.runtime_data._bindings.values[verb]
    assert real != value
    _release(hass, verb, value)
    await _idle(hass)
    assert len(calls) == 1
    await _after(hass, 0.2)
    assert _busy(mqtt_mock) == [1]
    await _after(hass, 2.6)
    assert _busy(mqtt_mock) == [1, 2]
    assert _patches(mqtt_mock)[-1][verb] == real  # what HA has, not what the finger set
    await _after(hass, 4)
    assert _busy(mqtt_mock) == [1, 2, 0]


@VALUE_TILES
async def test_a_failed_setpoint_call_shows_failed_at_once(  # @req #126
    hass, mqtt_mock, panel_entry, tile, attrs, service, verb, value
):
    entity = tile["entity"] if isinstance(tile, dict) else tile
    hass.states.async_set(entity, "heat" if entity.startswith("climate.") else "on", attrs)

    async def refuse(call) -> None:
        raise HomeAssistantError("device unreachable")

    hass.services.async_register(*service.split("."), refuse)
    await _show(hass, panel_entry, tile)
    real = panel_entry.runtime_data._bindings.values[verb]
    _release(hass, verb, value)
    await _idle(hass)
    failed = _patches(mqtt_mock)[-1]
    assert failed["t0.busy"] == 2
    assert failed[verb] == real
    await _after(hass, 4)  # the failed look ends: the real value goes again, for a slider that was still settling
    last = _patches(mqtt_mock)[-1]
    assert (last["t0.busy"], last[verb]) == (0, real)


@VALUE_TILES
async def test_an_attribute_the_device_reports_answers_a_release(  # @req #126
    hass, mqtt_mock, panel_entry, tile, attrs, service, verb, value
):
    """A device reporting its new brightness or setpoint under its own context answers: no failed look."""
    entity, _ = await _value_tile(hass, mqtt_mock, panel_entry, tile, attrs, service, verb)
    _release(hass, verb, value)
    await _idle(hass)
    await _after(hass, 0.2)
    state = hass.states.get(entity)
    key = "temperature" if entity.startswith("climate.") else "brightness"
    hass.states.async_set(entity, state.state, {**state.attributes, key: value + 1}, context=Context())
    await _idle(hass)
    await _after(hass, 5)
    assert _busy(mqtt_mock) == [1, 0]
