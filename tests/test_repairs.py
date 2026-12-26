"""Repairs say why and how to fix: a removed entity, a refused screen, MQTT missing."""

from __future__ import annotations

from homeassistant.components.repairs import DOMAIN as REPAIRS
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.diagnostics import async_get_config_entry_diagnostics

from .conftest import fire


def _issues(hass) -> dict:
    return {i: v for (d, i), v in ir.async_get(hass).issues.items() if d == DOMAIN}


async def test_a_removed_entity_raises_a_repair_that_replaces_it(hass, mqtt_mock, panel_entry, hass_client):
    source = MockConfigEntry(domain="demo")
    source.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create("light", "demo", "k", config_entry=source, suggested_object_id="kitchen")
    hass.states.async_set("light.kitchen", "on")
    hass.states.async_set("light.pantry", "off")
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"tiles": ["light.kitchen"]})
    assert _issues(hass) == {}

    registry.async_remove("light.kitchen")
    hass.states.async_remove("light.kitchen")
    await hass.async_block_till_done()
    (issue_id, issue), *_ = _issues(hass).items()
    assert issue.is_fixable and issue.translation_placeholders["entity"] == "light.kitchen"
    diag = await async_get_config_entry_diagnostics(hass, panel_entry)
    assert diag["panel"]["unresolved"] == ["light.kitchen"] and diag["panel"]["issues"] == [issue_id]

    assert await async_setup_component(hass, REPAIRS, {})
    client = await hass_client()
    flow = await (await client.post("/api/repairs/issues/fix", json={"handler": DOMAIN, "issue_id": issue_id})).json()
    assert flow["step_id"] == "replace"
    done = await (
        await client.post(f"/api/repairs/issues/fix/{flow['flow_id']}", json={"entity_id": "light.pantry"})
    ).json()
    assert done["type"] == "create_entry"
    await hass.async_block_till_done()
    assert panel.screen["spec"] == {"tiles": ["light.pantry"]}
    assert _issues(hass) == {}


async def test_a_refused_screen_raises_a_repair_with_the_reason(hass, panel_entry):
    fire(hass, "up/lumilang/report", {"t": "refused", "what": "document", "why": "220 widgets, 100 fit"})
    await hass.async_block_till_done()
    (issue,) = _issues(hass).values()
    assert issue.translation_placeholders["why"] == "220 widgets, 100 fit"
    fire(hass, "up/lumilang/report", {"t": "built", "id": "ha_kitchen", "nodes": 40})
    await hass.async_block_till_done()
    assert _issues(hass) == {}


async def test_a_panel_is_set_up_with_no_mqtt_integration_at_all(hass, entry):
    """@req HA-105"""
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    assert _issues(hass) == {}  # the broker inside Home Assistant serves it; nothing is missing


async def test_unloading_a_panel_drops_its_repairs(hass, panel_entry):
    fire(hass, "up/lumilang/report", {"t": "refused", "why": "x"})
    await hass.async_block_till_done()
    assert _issues(hass)
    assert await hass.config_entries.async_unload(panel_entry.entry_id)
    assert _issues(hass) == {}


async def test_a_disabled_entity_raises_its_own_repair_and_enabling_clears_it(hass, mqtt_mock, panel_entry):
    """A disabled entity's tile has nothing to show either, and the repair says it is disabled, not gone."""
    source = MockConfigEntry(domain="demo")
    source.add_to_hass(hass)
    registry = er.async_get(hass)
    registry.async_get_or_create("light", "demo", "k", config_entry=source, suggested_object_id="kitchen")
    hass.states.async_set("light.kitchen", "on")
    await panel_entry.runtime_data.async_show_spec({"tiles": ["light.kitchen"]})
    registry.async_update_entity("light.kitchen", disabled_by=er.RegistryEntryDisabler.USER)
    hass.states.async_remove("light.kitchen")
    await hass.async_block_till_done()
    ((_, issue),) = _issues(hass).items()
    assert issue.translation_key == "entity_disabled" and issue.is_fixable
    registry.async_update_entity("light.kitchen", disabled_by=None)
    hass.states.async_set("light.kitchen", "on")
    await hass.async_block_till_done()
    assert _issues(hass) == {}


async def test_the_only_entity_of_its_kind_is_replaced_by_any_other(hass, mqtt_mock, panel_entry, hass_client):
    """A list of the gone entity's own domain is empty when it was the only one."""
    hass.states.async_set("vacuum.robot", "docked")
    hass.states.async_set("light.pantry", "off")
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"tiles": [{"entity": "vacuum.robot", "tile": "vacuum", "size": "2x2"}]})
    hass.states.async_remove("vacuum.robot")
    await hass.async_block_till_done()
    ((issue_id, _),) = _issues(hass).items()
    assert await async_setup_component(hass, REPAIRS, {})
    client = await hass_client()
    flow = await (await client.post("/api/repairs/issues/fix", json={"handler": DOMAIN, "issue_id": issue_id})).json()
    assert "domain" not in flow["data_schema"][0]["selector"]["entity"]
    fix = f"/api/repairs/issues/fix/{flow['flow_id']}"
    assert (await (await client.post(fix, json={"entity_id": "light.pantry"})).json())["type"] == "create_entry"
    await hass.async_block_till_done()
    assert panel.screen["spec"] == {"tiles": [{"entity": "light.pantry"}]} and _issues(hass) == {}
