"""The glass stays true: after an HA restart, a panel reconnect and an entity rename."""

from __future__ import annotations

import json

from homeassistant.helpers import entity_registry as er, issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.lumilang.const import DOMAIN

from .conftest import fire, published
from .value_text import said

SPEC = {"tiles": ["sensor.outside", "light.kitchen"]}


def _last_state(mqtt_mock) -> dict:
    return json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])


async def test_a_change_while_ha_was_down_is_in_the_first_publish(hass, hass_storage, mqtt_mock, entry):
    """The stored screen comes back bound to the entity as it is now, not as it was stored."""
    entry.add_to_hass(hass)
    hass_storage[f"{DOMAIN}.{entry.entry_id}"] = {
        "version": 1,
        "key": f"{DOMAIN}.{entry.entry_id}",
        "data": {"spec": SPEC, "page": 0, "document": None, "state": {"t0.txt": "12 °C"}},
    }
    hass.states.async_set("sensor.outside", "17", {"unit_of_measurement": "°C", "friendly_name": "Outside"})
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    first = json.loads(published(mqtt_mock, "dn/lumilang/state")[0][0])
    assert said(entry.runtime_data.screen["document"], first) == "17 °C"


async def test_a_panel_back_online_gets_what_changed_while_it_was_away(hass, mqtt_mock, panel_entry, freezer):
    hass.states.async_set("sensor.outside", "5", {"unit_of_measurement": "°C"})
    await panel_entry.runtime_data.async_show_spec(SPEC)
    fire(hass, "up/status", "offline")
    hass.states.async_set("sensor.outside", "9", {"unit_of_measurement": "°C"})
    freezer.tick(1)
    await hass.async_block_till_done()
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    # What a reconnecting panel reads first is the retained state, and it is current.
    assert said(panel_entry.runtime_data.screen["document"], _last_state(mqtt_mock)) == "9 °C"
    assert published(mqtt_mock, "dn/lumilang/state")[-1][1] is True


async def test_a_renamed_entity_stays_on_the_screen(hass, mqtt_mock, panel_entry):
    source = MockConfigEntry(domain="demo")
    source.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create("light", "demo", "k", config_entry=source, suggested_object_id="kitchen")
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen"})
    hass.states.async_set("sensor.outside", "5")
    panel = panel_entry.runtime_data
    await panel.async_show_spec(SPEC)

    registry.async_update_entity("light.kitchen", new_entity_id="light.kitchen_ceiling")
    hass.states.async_remove("light.kitchen")  # as the entity's platform does on a rename
    hass.states.async_set("light.kitchen_ceiling", "off", {"friendly_name": "Kitchen"})
    await hass.async_block_till_done()
    assert panel.screen["spec"] == {"tiles": ["sensor.outside", "light.kitchen_ceiling"]}
    assert "light.kitchen_ceiling" in json.dumps(panel.screen["bindings"])
    assert _last_state(mqtt_mock)["t1.on"] == 0
    assert not [i for d, i in ir.async_get(hass).issues if d == DOMAIN]  # a rename is not a removal
