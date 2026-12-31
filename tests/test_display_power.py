"""The panel's screen from Home Assistant: state, timers, on/off, and presence sensors that keep it lit. @req HA-131"""

from __future__ import annotations

import asyncio
from datetime import timedelta
import json

from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang import control, wake
from custom_components.lumilang.const import CONF_WAKE_DELAY, CONF_WAKE_SENSORS

from .conftest import fire, published

STATE = "sensor.kitchen_panel_screen_state"
DIM = "number.kitchen_panel_dim_after"
OFF = "number.kitchen_panel_off_after"
SCREEN = "switch.kitchen_panel_screen_on"
PRESENCE = "switch.kitchen_panel_wake_on_presence"
OLD_HEALTH = {"version": "0.1.2", "up_ms": 5000, "present": "dim", "present_s": 4}  # released firmware: no DISPLAY
NEW_HEALTH = {**OLD_HEALTH, "present": "active", "timeouts": [60, 180, 0]}


@pytest.fixture(autouse=True)
def quick_answers(monkeypatch):
    monkeypatch.setattr(control, "ANSWER_WITHIN", 0.05)


async def _health(hass, health) -> None:
    fire(hass, "up/health", health, retain=True)
    await hass.async_block_till_done()


def _says(hass, tag: str, dim: int, off: int, held: int = 0) -> None:
    """The panel's answer to the DISPLAY line sent with `tag`."""
    said = {"state": "active", "dim_s": dim, "off_s": off, "held_s": held, "result": "ok"}
    fire(hass, "up/ctrl", f"@@BEGIN {tag}\n@@DISPLAY {json.dumps(said)}\n@@DONE {tag}")


async def _sent(mqtt_mock, what: str, n: int = 1) -> str:
    """The `n`th line `DISPLAY <what>`, once it is sent."""
    while True:
        lines = [line for line, _r in published(mqtt_mock, "dn/ctrl") if f" DISPLAY {what}" in line]
        if len(lines) >= n:
            return lines[n - 1]
        await asyncio.sleep(0)


def _lines(mqtt_mock) -> list[str]:
    """The DISPLAY lines sent, without their #tag."""
    return [line.split(" ", 1)[1] for line, _retain in published(mqtt_mock, "dn/ctrl") if " DISPLAY" in line]


async def _answered(hass, mqtt_mock, call) -> None:
    """Run a service call and answer its DISPLAY line as the firmware does."""
    task = hass.async_create_task(call)
    for _ in range(50):
        await asyncio.sleep(0)
        sent = [line for line, _r in published(mqtt_mock, "dn/ctrl") if " DISPLAY" in line]
        if sent:
            break
    tag = sent[-1].split(" ")[0][1:]
    fire(hass, "up/ctrl", f"@@BEGIN {tag}")
    fire(hass, "up/ctrl", '@@DISPLAY {"state":"off","dim_s":60,"off_s":180,"held_s":0,"result":"ok"}')
    fire(hass, "up/ctrl", f"@@DONE {tag}")
    await task


async def test_released_firmware_gets_the_state_and_nothing_it_cannot_do(hass, mqtt_mock, panel_entry):
    await _health(hass, OLD_HEALTH)
    assert hass.states.get(STATE).state == "dimmed"
    for entity_id in (DIM, OFF, SCREEN, PRESENCE):
        assert hass.states.get(entity_id) is None, entity_id


async def test_a_panel_that_takes_display_gets_timers_and_a_switch(hass, mqtt_mock, panel_entry):
    await _health(hass, NEW_HEALTH)
    assert hass.states.get(STATE).state == "on"
    assert hass.states.get(DIM).state == "1.0" and hass.states.get(OFF).state == "3.0"
    assert hass.states.get(SCREEN).state == "on" and hass.states.get(PRESENCE).state == "on"
    await _answered(
        hass, mqtt_mock, hass.services.async_call("number", "set_value", {"entity_id": OFF, "value": 10}, blocking=True)
    )
    assert _lines(mqtt_mock)[-1] == "DISPLAY TIMEOUT 60 600"  # the other timer kept
    await _answered(
        hass, mqtt_mock, hass.services.async_call("switch", "turn_off", {"entity_id": SCREEN}, blocking=True)
    )
    assert _lines(mqtt_mock)[-1] == "DISPLAY OFF"
    await _answered(
        hass, mqtt_mock, hass.services.async_call("switch", "turn_on", {"entity_id": SCREEN}, blocking=True)
    )
    assert _lines(mqtt_mock)[-1] == "DISPLAY ON 0"
    assert all(retain is False for line, retain in published(mqtt_mock, "dn/ctrl"))


async def test_presence_holds_the_screen_and_lets_go_after_the_delay(hass, mqtt_mock, panel_entry):
    await _health(hass, NEW_HEALTH)
    hass.states.async_set("binary_sensor.hall", "off", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.desk", "off", {"device_class": "occupancy"})
    hass.config_entries.async_update_entry(
        panel_entry, options={CONF_WAKE_SENSORS: ["binary_sensor.hall", "binary_sensor.desk"], CONF_WAKE_DELAY: 3}
    )
    await hass.async_block_till_done()
    assert _lines(mqtt_mock) == []  # nobody there: nothing sent
    hass.states.async_set("binary_sensor.hall", "on", {"device_class": "motion"})
    await hass.async_block_till_done()
    assert _lines(mqtt_mock) == [f"DISPLAY ON {wake.HOLD}"]
    hass.states.async_set("binary_sensor.desk", "on", {"device_class": "occupancy"})
    await hass.async_block_till_done()
    assert len(_lines(mqtt_mock)) == 1  # a second sensor while one holds sends nothing more
    async_fire_time_changed(hass, dt_util.utcnow() + wake.RENEW + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert _lines(mqtt_mock)[-1] == f"DISPLAY ON {wake.HOLD}" and len(_lines(mqtt_mock)) == 2  # renewed
    hass.states.async_set("binary_sensor.hall", "off", {"device_class": "motion"})
    hass.states.async_set("binary_sensor.desk", "unavailable")  # never taken for presence
    await hass.async_block_till_done()
    assert _lines(mqtt_mock)[-1] == "DISPLAY ON 180"  # the 3-minute off delay, then the panel's timers
    sent = len(_lines(mqtt_mock))
    async_fire_time_changed(hass, dt_util.utcnow() + 3 * wake.RENEW)
    await hass.async_block_till_done()
    assert len(_lines(mqtt_mock)) == sent  # no more renewals


async def test_the_switch_pauses_presence_and_a_dead_sensor_holds_nothing(hass, mqtt_mock, panel_entry):
    await _health(hass, NEW_HEALTH)
    hass.states.async_set("binary_sensor.hall", "unavailable")
    hass.config_entries.async_update_entry(panel_entry, options={CONF_WAKE_SENSORS: ["binary_sensor.hall"]})
    await hass.async_block_till_done()
    assert _lines(mqtt_mock) == []
    await hass.services.async_call("switch", "turn_off", {"entity_id": PRESENCE}, blocking=True)
    hass.states.async_set("binary_sensor.hall", "on")
    await hass.async_block_till_done()
    assert _lines(mqtt_mock) == [] and hass.states.get(PRESENCE).state == "off"
    await hass.services.async_call("switch", "turn_on", {"entity_id": PRESENCE}, blocking=True)
    await hass.async_block_till_done()
    assert _lines(mqtt_mock) == [f"DISPLAY ON {wake.HOLD}"]  # someone is still there: held at once


async def test_the_panel_page_keeps_the_sensors_and_the_off_delay(hass, mqtt_mock, panel_entry, panel_ws):
    ids = {"panel_id": "disp-b2"}
    await _health(hass, OLD_HEALTH)
    assert (await panel_ws("panels/wake", **ids))["result"]["supported"] is False
    fire(hass, "up/health", NEW_HEALTH)  # live: a broker sends the retained copy once
    await hass.async_block_till_done()
    assert (await panel_ws("panels/wake", **ids))["result"] == {"supported": True, "sensors": [], "delay": 2}
    kept = {"sensors": ["binary_sensor.hall"], "delay": 1.5}
    assert (await panel_ws("panels/set_wake", **ids, **kept))["success"]
    assert (
        panel_entry.options[CONF_WAKE_SENSORS] == ["binary_sensor.hall"] and panel_entry.options[CONF_WAKE_DELAY] == 1.5
    )
    assert (await panel_ws("panels/wake", **ids))["result"] == {"supported": True, **kept}
    assert not (await panel_ws("panels/set_wake", **ids, sensors=["light.hall"], delay=2))["success"]
    assert not (await panel_ws("panels/set_wake", **ids, sensors=[], delay=61))["success"]


async def test_firmware_that_loses_display_leaves_its_entities_unavailable_not_silent(hass, mqtt_mock, panel_entry):
    await _health(hass, NEW_HEALTH)
    for entity_id in (DIM, OFF, SCREEN, PRESENCE):
        assert hass.states.get(entity_id).state != "unavailable", entity_id
    fire(hass, "up/health", OLD_HEALTH)  # the panel went back to an image without DISPLAY
    await hass.async_block_till_done()
    for entity_id in (DIM, OFF, SCREEN, PRESENCE):
        assert hass.states.get(entity_id).state == "unavailable", entity_id
    assert hass.states.get(STATE).state == "dimmed"  # what every firmware reports stays


async def test_a_timer_that_would_make_the_panel_drop_its_dim_is_refused_in_words(
    hass, mqtt_mock, panel_entry
):  # @req HA-240
    """The firmware lets off win where the two meet and sets dim to 0 (never): Off after set below Dim after silently
    changed Dim after to 0. Now the setting says so and nothing is sent."""
    from homeassistant.exceptions import ServiceValidationError
    import pytest

    await _health(hass, NEW_HEALTH)  # dim 1 min, off 3 min
    sent = len(_lines(mqtt_mock))
    for entity_id, value in ((OFF, 0.5), (OFF, 1), (DIM, 3), (DIM, 5)):
        with pytest.raises(ServiceValidationError) as err:
            await hass.services.async_call(
                "number", "set_value", {"entity_id": entity_id, "value": value}, blocking=True
            )
        assert err.value.translation_key == "timers_overlap", (entity_id, value)
    assert len(_lines(mqtt_mock)) == sent, "nothing is sent"
    for entity_id, value, line in (
        (OFF, 0, "DISPLAY TIMEOUT 60 0"),
        (OFF, 2, "DISPLAY TIMEOUT 60 120"),
        (DIM, 2.5, "DISPLAY TIMEOUT 150 180"),
    ):
        await _answered(
            hass,
            mqtt_mock,
            hass.services.async_call("number", "set_value", {"entity_id": entity_id, "value": value}, blocking=True),
        )
        assert _lines(mqtt_mock)[-1] == line
        await _health(hass, NEW_HEALTH)


@pytest.mark.parametrize("together", [False, True])
@pytest.mark.parametrize(
    ("first", "second", "want"),
    [
        ((DIM, 0.5), (OFF, 1), [30, 60]),  # refused before: off after "1" does not pass the old dim after of 1
        ((OFF, 10), (DIM, 5), [300, 600]),  # refused before: dim after 5 passes the old off after of 3
        ((DIM, 0.5), (OFF, 2), [30, 120]),  # sent the old dim after again before, so the first call was undone
    ],
)
async def test_an_automation_sets_both_timers_one_right_after_the_other(
    hass, mqtt_mock, panel_entry, monkeypatch, first, second, want, together
):  # @req HA-131
    """The second call comes before the panel's next health, up to a minute later, says what the first one changed."""
    await _health(hass, NEW_HEALTH)
    monkeypatch.setattr(control, "ANSWER_WITHIN", 1)
    times = [60, 180]

    async def panel() -> None:
        """Takes each line and answers it as the firmware does; sends no health meanwhile."""
        seen = 0
        while True:
            await asyncio.sleep(0)
            lines = [line for line, _r in published(mqtt_mock, "dn/ctrl") if " DISPLAY TIMEOUT" in line]
            for line in lines[seen:]:
                tag, *_, dim, off = line.split(" ")
                times[:] = [int(dim), int(off)]
                _says(hass, tag[1:], *times)
            seen = len(lines)

    def calls():
        for entity_id, value in (first, second):
            yield hass.services.async_call(
                "number", "set_value", {"entity_id": entity_id, "value": value}, blocking=True
            )

    answering = asyncio.create_task(panel())
    try:
        if together:
            await asyncio.gather(*calls())
        else:
            for call in calls():
                await call
    finally:
        answering.cancel()
    assert times == want
    # The panel's page shows them at once too, and its own next health still has the last word.
    assert [float(hass.states.get(e).state) * 60 for e in (DIM, OFF)] == want
    fire(hass, "up/health", NEW_HEALTH)  # live: a broker sends the retained copy once
    await hass.async_block_till_done()
    assert [float(hass.states.get(e).state) * 60 for e in (DIM, OFF)] == [60, 180]


async def test_a_presence_holds_answer_is_not_taken_for_a_timers(hass, mqtt_mock, panel_entry, monkeypatch):
    """Both are DISPLAY lines: the hold's answer has the old times, and comes while the timer waits for its own."""
    await _health(hass, NEW_HEALTH)
    monkeypatch.setattr(control, "ANSWER_WITHIN", 1)

    def set_to(entity_id: str, value: float) -> asyncio.Task[None]:
        data = {"entity_id": entity_id, "value": value}
        return asyncio.create_task(hass.services.async_call("number", "set_value", data, blocking=True))

    wake.async_light(hass, panel_entry.runtime_data, 90)
    held = (await _sent(mqtt_mock, "ON")).split(" ")[0][1:]
    dim = set_to(DIM, 0.5)
    first = (await _sent(mqtt_mock, "TIMEOUT")).split(" ")[0][1:]
    _says(hass, held, 60, 180, 90)
    await asyncio.sleep(0.01)
    assert not dim.done()  # its own answer is still to come
    _says(hass, first, 30, 180, 90)
    await dim
    off = set_to(OFF, 2)
    line = await _sent(mqtt_mock, "TIMEOUT", 2)
    _says(hass, line.split(" ")[0][1:], 30, 120, 90)
    await off
    assert line.endswith("DISPLAY TIMEOUT 30 120")


async def test_a_health_right_after_the_answer_has_the_last_word(hass, mqtt_mock, panel_entry, monkeypatch):
    await _health(hass, NEW_HEALTH)
    monkeypatch.setattr(control, "ANSWER_WITHIN", 1)
    data = {"entity_id": OFF, "value": 10}
    call = asyncio.create_task(hass.services.async_call("number", "set_value", data, blocking=True))
    _says(hass, (await _sent(mqtt_mock, "TIMEOUT")).split(" ")[0][1:], 60, 600)
    fire(hass, "up/health", {**NEW_HEALTH, "timeouts": [120, 1200, 0]})  # changed on the panel itself just after
    await call
    await hass.async_block_till_done()
    assert [float(hass.states.get(e).state) for e in (DIM, OFF)] == [2, 20]
