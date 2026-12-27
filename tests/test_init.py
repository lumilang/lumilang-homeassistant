"""A panel entry end to end on HA's MQTT: entities, show, bindings, emits."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import json

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.lumilang.const import AWAY_AFTER, DOMAIN, EVENT_EMIT, HEALTH_STALE, PATCH_DEBOUNCE
from custom_components.lumilang.websocket import _panel_info, _status

from .conftest import fire, published

DOC = {
    "lumilang": 1,
    "id": "lamp",
    "root": {
        "type": "row",
        "id": "lamp",
        "checked": "{on == 1}",
        "on": {"tap": "lamp.set"},
        "children": [{"type": "label", "text": "{txt}"}],
    },
}


def device_id(hass: HomeAssistant) -> str:
    return er.async_get(hass).async_get("sensor.kitchen_panel_screen").device_id


async def show(hass, **extra):
    data = {"device_id": device_id(hass), "document": DOC, **extra}
    await hass.services.async_call(DOMAIN, "show", data, blocking=True)


async def tick(hass, seconds: float = PATCH_DEBOUNCE + 0.05) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def test_device_and_entities(hass, panel_entry):
    device = dr.async_get(hass).async_get(device_id(hass))
    assert (DOMAIN, "disp-b2") in device.identifiers
    assert device.name == "Kitchen panel" and device.model == "dlc35010r" and device.sw_version == "0.9.1"
    assert hass.states.get("binary_sensor.kitchen_panel_online").state == "unknown"
    assert hass.states.get("sensor.kitchen_panel_screen").state == "unknown"
    assert hass.states.get("event.kitchen_panel_emit") is not None
    assert hass.states.get("number.kitchen_panel_brightness") is None  # not announced


async def test_online_from_status_topic(hass, panel_entry):
    fire(hass, "up/status", "online", retain=True)
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.kitchen_panel_online").state == "on"
    fire(hass, "up/status", "offline")  # the last will, delivered live
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.kitchen_panel_online").state == "off"


async def test_online_from_live_health(hass, panel_entry):
    fire(hass, "up/health", {"version": "x", "up_ms": 5}, retain=True)
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.kitchen_panel_online").state == "unknown"  # retained proves nothing
    fire(hass, "up/health", {"version": "x", "up_ms": 6})
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.kitchen_panel_online").state == "on"
    await tick(hass, HEALTH_STALE + 1)
    assert hass.states.get("binary_sensor.kitchen_panel_online").state == "off"


async def test_an_online_the_broker_kept_for_a_gone_panel_turns_unknown(hass, panel_entry):
    """A retained `online` with no last will after it (a broker restarted, a lab deleted): not heard is not online."""
    online, seen = "binary_sensor.kitchen_panel_online", "sensor.kitchen_panel_last_seen"
    fire(hass, "up/status", "online", retain=True)
    fire(hass, "up/health", {"version": "x", "up_ms": 5}, retain=True)
    await hass.async_block_till_done()
    assert hass.states.get(online).state == "on" and hass.states.get(seen).state == "unknown"
    await tick(hass, HEALTH_STALE + 1)
    assert hass.states.get(online).state == "unknown"
    fire(hass, "up/health", {"version": "x", "up_ms": 6})
    await hass.async_block_till_done()
    assert hass.states.get(online).state == "on" and hass.states.get(seen).state != "unknown"
    await tick(hass, HEALTH_STALE + 1)
    assert hass.states.get(online).state == "unknown"  # gone quiet again
    fire(hass, "up/status", "offline")
    await hass.async_block_till_done()
    assert hass.states.get(online).state == "off"


async def test_a_panel_without_health_stays_as_its_status_says(hass, panel_entry):
    fire(hass, "up/status", "online", retain=True)
    await hass.async_block_till_done()
    await tick(hass, HEALTH_STALE + 1)
    assert hass.states.get("binary_sensor.kitchen_panel_online").state == "on"  # nothing to time it by


async def test_a_panel_away_for_an_hour_raises_a_repair_until_it_is_back(hass, panel_entry):
    issue = f"panel_away.{panel_entry.entry_id}"
    fire(hass, "up/status", "online")
    await hass.async_block_till_done()
    fire(hass, "up/status", "offline")
    await hass.async_block_till_done()
    await tick(hass, AWAY_AFTER - 60)
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue) is None
    await tick(hass, AWAY_AFTER + 1)
    found = ir.async_get(hass).async_get_issue(DOMAIN, issue)
    assert found.translation_key == "panel_away" and found.translation_placeholders["panel"] == "Kitchen panel"
    assert _status(hass, panel_entry.runtime_data) == "offline"  # away is its status, not "needs attention"
    assert _panel_info(hass, panel_entry.runtime_data)["attention"] == []  # so it is no reason for attention either
    fire(hass, "up/status", "online")
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, issue) is None


async def test_report_sets_screen_and_render(hass, panel_entry):
    fire(hass, "up/lumilang/report", {"t": "built", "id": "lamp", "nodes": 3}, retain=True)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.kitchen_panel_screen").state == "lamp"
    render = hass.states.get("sensor.kitchen_panel_last_render")
    assert render.state == "built" and render.attributes["nodes"] == 3
    fire(hass, "up/lumilang/report", {"t": "refused", "what": "doc", "why": "parse", "line": 1, "col": 9})
    await hass.async_block_till_done()
    assert hass.states.get("sensor.kitchen_panel_screen").state == "lamp"  # the previous one stays up
    assert hass.states.get("sensor.kitchen_panel_last_render").state == "refused"


async def test_show_publishes_state_then_doc_and_patches_bound_changes(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.kitchen", "off", {"brightness": 0})
    await show(
        hass,
        bindings={
            "on": {"entity_id": "light.kitchen", "map": {"on": 1, "off": 0}},
            "txt": "{{ 'Lamp ' ~ states('light.kitchen') }}",
        },
        state={"fixed": "x"},
    )
    state = published(mqtt_mock, "dn/lumilang/state")
    doc = published(mqtt_mock, "dn/lumilang/doc")
    assert json.loads(state[0][0]) == {"fixed": "x", "on": 0, "txt": "Lamp off"} and state[0][1] is True
    assert json.loads(doc[0][0]) == DOC and doc[0][1] is True
    calls = [c.args[0] for c in mqtt_mock.async_publish.call_args_list]
    assert calls.index("disp/disp-b2/dn/lumilang/state") < calls.index("disp/disp-b2/dn/lumilang/doc")

    hass.states.async_set("light.kitchen", "on", {"brightness": 255})
    await hass.async_block_till_done()
    await tick(hass)
    patches = published(mqtt_mock, "dn/lumilang/patch")
    assert [json.loads(p) for p, _ in patches] == [{"on": 1, "txt": "Lamp on"}]
    assert patches[0][1] is False
    assert json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])["on"] == 1

    hass.states.async_set("light.kitchen", "on", {"brightness": 100})  # nothing bound changed
    await hass.async_block_till_done()
    await tick(hass)
    assert len(published(mqtt_mock, "dn/lumilang/patch")) == 1


async def test_show_accepts_xml(hass, mqtt_mock, panel_entry):
    xml = '<lumilang version="1" id="hello"><col><label text="{msg}"/></col></lumilang>'
    await show(hass, document=xml, state={"msg": "hi"})
    assert json.loads(published(mqtt_mock, "dn/lumilang/doc")[0][0]) == {
        "lumilang": 1,
        "id": "hello",
        "root": {"type": "col", "children": [{"type": "label", "text": "{msg}"}]},
    }


@pytest.mark.parametrize(
    "bad",
    [
        {"lumilang": 2, "id": "x", "root": {"type": "box"}},
        {"lumilang": 1, "id": "x", "root": {"type": "blink"}},
        "<lumilang version='1' id='x'><col>",
        "{not json",
    ],
)
async def test_show_refuses_a_bad_document(hass, mqtt_mock, panel_entry, bad):
    with pytest.raises(ServiceValidationError):
        await show(hass, document=bad)
    assert not published(mqtt_mock, "dn/lumilang/doc")


async def test_show_waits_for_the_report(hass, mqtt_mock, panel_entry):
    task = hass.async_create_task(
        hass.services.async_call(
            DOMAIN, "show", {"device_id": device_id(hass), "document": DOC}, blocking=True, return_response=True
        )
    )
    for _ in range(5):
        await asyncio.sleep(0)
    assert published(mqtt_mock, "dn/lumilang/doc")
    fire(hass, "up/lumilang/report", {"t": "built", "id": "lamp", "nodes": 2}, retain=True)
    result = await task
    assert result == {"reports": {"disp-b2": {"t": "built", "id": "lamp", "nodes": 2}}}


async def test_emit_fires_event_and_runs_action(hass, panel_entry):
    events = async_capture_events(hass, EVENT_EMIT)
    turn_on = async_mock_service(hass, "light", "turn_on")
    turn_off = async_mock_service(hass, "light", "turn_off")
    await show(
        hass,
        actions={
            "lamp.set": [
                {
                    "action": "light.turn_{{ 'on' if (value | float(0)) > 0 else 'off' }}",
                    "target": {"entity_id": "light.kitchen"},
                }
            ]
        },
    )
    fire(hass, "up/lumilang/emit", {"doc": "lamp", "v": "lamp.set", "from": "", "value": 1})
    await hass.async_block_till_done()
    assert events[0].data == {
        "device_id": device_id(hass),
        "panel_id": "disp-b2",
        "verb": "lamp.set",
        "doc": "lamp",
        "value": 1,
        "from": "",
    }
    assert len(turn_on) == 1 and turn_on[0].data["entity_id"] == ["light.kitchen"]
    fire(hass, "up/lumilang/emit", {"doc": "lamp", "v": "lamp.set", "value": 0})
    await hass.async_block_till_done()
    assert len(turn_off) == 1
    ev = hass.states.get("event.kitchen_panel_emit")
    assert ev.attributes["event_type"] == "emit" and ev.attributes["verb"] == "lamp.set"
    fire(hass, "up/lumilang/emit", "not json")
    await hass.async_block_till_done()
    assert len(events) == 2


async def test_screen_survives_a_reload(hass, mqtt_mock, panel_entry):
    hass.states.async_set("light.kitchen", "off")
    await show(hass, bindings={"on": "light.kitchen"})
    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    await hass.async_block_till_done()
    mqtt_mock.async_publish.reset_mock()
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    await tick(hass)
    assert [json.loads(p) for p, _ in published(mqtt_mock, "dn/lumilang/patch")] == [{"on": "on"}]


async def test_clear(hass, mqtt_mock, panel_entry):
    await show(hass)
    await hass.services.async_call(DOMAIN, "clear", {"device_id": device_id(hass)}, blocking=True)
    assert published(mqtt_mock, "dn/lumilang/doc")[-1] == ("", True)
    assert published(mqtt_mock, "dn/lumilang/state")[-1] == ("", True)


async def test_unknown_device(hass, panel_entry):
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "show", {"device_id": "nope", "document": DOC}, blocking=True)


async def test_brightness_when_announced(hass, mqtt_mock, entry, announce):
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "announce": {**announce, "brightness": True}})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    fire(hass, "up/brightness", "40", retain=True)
    await hass.async_block_till_done()
    assert hass.states.get("number.kitchen_panel_brightness").state == "40"
    await hass.services.async_call(
        "number", "set_value", {"entity_id": "number.kitchen_panel_brightness", "value": 75}, blocking=True
    )
    assert published(mqtt_mock, "dn/brightness")[-1] == ("75", False)


async def test_brightness_offers_only_levels_the_panel_takes(hass, mqtt_mock, entry, announce):  # @req HA-130
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, data={**entry.data, "announce": {**announce, "brightness": True}})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    attributes = hass.states.get("number.kitchen_panel_brightness").attributes
    assert (attributes["min"], attributes["max"]) == (1, 100)
    sent = len(published(mqtt_mock, "dn/brightness"))
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            "number", "set_value", {"entity_id": "number.kitchen_panel_brightness", "value": 0}, blocking=True
        )
    assert len(published(mqtt_mock, "dn/brightness")) == sent  # nothing the panel would refuse is sent


async def test_unload(hass, panel_entry):
    assert await hass.config_entries.async_unload(panel_entry.entry_id)
    assert panel_entry.state is ConfigEntryState.NOT_LOADED


async def test_diagnostics(hass, panel_entry):
    from custom_components.lumilang.diagnostics import async_get_config_entry_diagnostics

    await show(hass)
    diag = await async_get_config_entry_diagnostics(hass, panel_entry)
    assert diag["panel"]["screen"]["document"] == DOC
    assert diag["entry"]["panel_id"] == "disp-b2"


async def test_needs_attention_says_which_repair_is_open(hass, panel_entry):
    """The Displays page says why a panel needs attention: the open repair's key and placeholders, which it shows as
    the repair's own title in the person's language."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"screen_refused.{panel_entry.entry_id}",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="screen_refused",
        translation_placeholders={"panel": "Kitchen panel"},
    )
    info = _panel_info(hass, panel_entry.runtime_data)
    assert info["status"] == "attention"
    assert info["attention"] == [
        {
            "issue_id": f"screen_refused.{panel_entry.entry_id}",
            "key": "screen_refused",
            "placeholders": {"panel": "Kitchen panel"},
        }
    ]


async def test_an_offline_panel_says_offline_though_a_repair_is_open(hass, panel_entry):
    """C5: "Needs attention" hid that the panel was gone."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        f"screen_refused.{panel_entry.entry_id}",
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="screen_refused",
        translation_placeholders={"panel": "Kitchen panel"},
    )
    fire(hass, "up/status", "offline")
    await hass.async_block_till_done()
    info = _panel_info(hass, panel_entry.runtime_data)
    assert info["status"] == "offline" and [a["key"] for a in info["attention"]] == ["screen_refused"]
