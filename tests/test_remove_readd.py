"""A panel removed and added again: nothing of the first entry stays behind, and HA's screen reaches it again."""

from __future__ import annotations

import json

from homeassistant.helpers import device_registry as dr, entity_registry as er, issue_registry as ir

from custom_components.lumilang.const import DN_DOC, DN_REV, DN_STATE, DN_THEME, DOMAIN

from .conftest import ANNOUNCE, fire, published
from .test_foreign_document import _replay_on_subscribe


async def test_a_panel_removed_and_added_again_leaves_nothing_stale_and_gets_its_screen(
    hass, mqtt_mock, entry, monkeypatch, hass_storage
):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await entry.runtime_data.async_show_spec({"tiles": ["light.missing"]})  # a missing entity opens a repair
    await hass.async_block_till_done()
    first = published(mqtt_mock, DN_DOC)[-1][0]
    old = entry.entry_id
    await hass.config_entries.async_remove(old)
    await hass.async_block_till_done()
    assert not er.async_entries_for_config_entry(er.async_get(hass), old)
    assert not dr.async_entries_for_config_entry(dr.async_get(hass), old)
    assert not [i for i in ir.async_get(hass).issues.values() if i.domain == DOMAIN and old in i.issue_id]
    assert not [key for key in hass_storage if old in key], "the removed entry's storage stays"
    cleared = {leaf for leaf in (DN_DOC, DN_STATE, DN_REV, DN_THEME) if published(mqtt_mock, leaf)[-1:] == [("", True)]}
    assert cleared == {DN_DOC, DN_STATE, DN_REV, DN_THEME}, "HA's screen stays retained for a panel it removed"

    _replay_on_subscribe(monkeypatch, first)  # the broker still holds the screen the first entry sent
    fire(hass, "up/announce", ANNOUNCE)  # the panel says hello again: HA offers it
    await hass.async_block_till_done()
    flows = [f for f in hass.config_entries.flow.async_progress() if f["handler"] == DOMAIN]
    assert flows, "the panel is offered again"
    result = await hass.config_entries.flow.async_configure(flows[0]["flow_id"], {})
    await hass.async_block_till_done()
    again = hass.config_entries.async_get_entry(result["result"].entry_id)
    before = len(published(mqtt_mock, DN_DOC))
    await again.runtime_data.async_show_spec({"tiles": ["light.kitchen"]})
    await hass.async_block_till_done()
    assert len(published(mqtt_mock, DN_DOC)) == before + 1, "the old entry's screen counts as another writer's"
    assert json.loads(published(mqtt_mock, DN_DOC)[-1][0])["id"]
