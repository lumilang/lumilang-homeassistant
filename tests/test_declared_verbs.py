"""A panel acts on Home Assistant only through the verbs its screen's document declares."""  # @req HA-26

from __future__ import annotations

import logging

from pytest_homeassistant_custom_component.common import async_capture_events, async_mock_service

from custom_components.lumilang.const import DOMAIN, EVENT_EMIT
from custom_components.lumilang.lumilang import declared_verbs

from .conftest import fire

DOC = {
    "lumilang": 1,
    "id": "room",
    "root": {"type": "button", "id": "lamp", "text": "Lamp", "on": {"tap": "lamp.toggle"}},
}
ACTIONS = {
    "lamp.toggle": [{"action": "test.toggle"}],
    "door.open": [{"action": "test.open"}],  # no node emits it
}


def test_a_bound_emit_leaves_the_verbs_open():
    each = {
        "type": "col",
        "each": {"$": "rooms"},
        "children": [{"type": "button", "on": {"tap": {"emit": {"$": ".v"}}}}],
    }
    assert declared_verbs(DOC) == {"lamp.toggle"}
    assert declared_verbs({**DOC, "root": {"type": "col", "children": [DOC["root"], each]}}) is None


async def test_a_verb_the_document_does_not_declare_runs_nothing(hass, mqtt_mock, panel_entry, caplog):
    toggled = async_mock_service(hass, "test", "toggle")
    opened = async_mock_service(hass, "test", "open")
    events = async_capture_events(hass, EVENT_EMIT)
    panel = panel_entry.runtime_data
    await hass.services.async_call(
        DOMAIN, "show", {"device_id": panel.device_id, "document": DOC, "actions": ACTIONS}, blocking=True
    )
    with caplog.at_level(logging.WARNING):
        fire(hass, "up/lumilang/emit", {"doc": "room", "v": "door.open", "from": "lamp"})
        fire(hass, "up/lumilang/emit", {"doc": "room", "v": "lamp.toggle", "from": "lamp"})
        await hass.async_block_till_done()
    assert (len(toggled), len(opened)) == (1, 0)
    assert [e.data["verb"] for e in events] == ["lamp.toggle"]
    assert f"{panel.panel_id} emitted door.open, a verb its screen does not declare" in caplog.text


async def test_a_document_whose_verbs_come_with_its_items_still_runs_a_named_one(hass, mqtt_mock, panel_entry):
    opened = async_mock_service(hass, "test", "open")
    tpl = {"type": "button", "id": "door", "text": "{.name}", "on": {"tap": {"emit": {"$": ".verb"}}}}
    doc = {**DOC, "root": {"type": "col", "id": "doors", "each": {"$": "doors"}, "children": [tpl]}}
    panel = panel_entry.runtime_data
    data = {"device_id": panel.device_id, "document": doc, "actions": {"door.open": ACTIONS["door.open"]}}
    await hass.services.async_call(DOMAIN, "show", data, blocking=True)
    fire(hass, "up/lumilang/emit", {"doc": "room", "v": "door.open", "from": ""})
    await hass.async_block_till_done()
    assert len(opened) == 1


async def test_a_panel_system_verb_is_dropped_and_counted_never_relayed(hass, mqtt_mock, panel_entry, caplog):
    """display-fleet SEC-20: `sys.` is the panel firmware's; Home Assistant implements none of it, so it relays none."""
    reset = async_mock_service(hass, "test", "reset")
    events = async_capture_events(hass, EVENT_EMIT)
    panel = panel_entry.runtime_data
    doc = {**DOC, "root": {"type": "button", "id": "b", "text": "Reset", "on": {"tap": "sys.factory_reset"}}}
    data = {"device_id": panel.device_id, "document": doc, "actions": {"sys.factory_reset": [{"action": "test.reset"}]}}
    await hass.services.async_call(DOMAIN, "show", data, blocking=True)
    with caplog.at_level(logging.WARNING):
        fire(hass, "up/lumilang/emit", {"doc": "room", "v": "sys.factory_reset", "from": "b"})
        await hass.async_block_till_done()
    assert (len(reset), len(events), panel.system_verbs_dropped) == (0, 0, 1)
    assert "a panel system verb Home Assistant does not implement: nothing runs (1 dropped)" in caplog.text
