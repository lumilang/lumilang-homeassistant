"""@req HA-200: the last-heard time is kept over a restart and costs few writes."""

from __future__ import annotations

from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE

from custom_components.lumilang.const import HEALTH_STALE, SEEN_SAVE_EVERY

from .conftest import fire
from .test_init import tick

SEEN = "sensor.kitchen_panel_last_seen"


async def _restart(hass, entry):
    """Home Assistant stops (its final write flushes what is waiting to be saved) and starts again."""
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_the_last_heard_time_is_still_there_after_a_restart(hass, panel_entry):
    fire(hass, "up/health", {"version": "x", "up_ms": 5})
    await hass.async_block_till_done()
    heard = panel_entry.runtime_data.data.last_seen
    assert heard and hass.states.get(SEEN).state != "unknown"
    await _restart(hass, panel_entry)
    panel = panel_entry.runtime_data
    assert panel.data.last_seen == heard
    assert hass.states.get(SEEN).state != "unknown"


async def test_a_restored_time_is_not_a_panel_heard_now(hass, panel_entry):
    """The kept time is for "last heard"; whether the panel is there is still only what it says after the start."""
    fire(hass, "up/status", "online", retain=True)
    fire(hass, "up/health", {"version": "x", "up_ms": 5})
    await hass.async_block_till_done()
    await _restart(hass, panel_entry)
    fire(hass, "up/status", "online", retain=True)
    fire(hass, "up/health", {"version": "x", "up_ms": 5}, retain=True)
    await hass.async_block_till_done()
    online = "binary_sensor.kitchen_panel_online"
    assert hass.states.get(online).state == "on"  # the retained "online" with a health to time it by
    await tick(hass, HEALTH_STALE + 1)
    assert hass.states.get(online).state == "unknown"  # nothing live since the start: not proven


async def test_many_messages_make_few_writes(hass, panel_entry, monkeypatch):
    store = panel_entry.runtime_data._store
    writes: list[dict] = []
    original = store._async_write_data

    async def counted(data, *args, **kwargs):
        writes.append(data)
        return await original(data, *args, **kwargs)

    monkeypatch.setattr(store, "_async_write_data", counted)
    for n in range(200):  # a message every few seconds
        fire(hass, "up/health", {"version": "x", "up_ms": n})
        await hass.async_block_till_done()
        await tick(hass, 5)
    assert writes == []  # nothing yet: the store waits
    await tick(hass, SEEN_SAVE_EVERY + 1)
    assert len(writes) == 1 and writes[0]["data"]["last_seen"]


async def test_an_offline_panel_after_a_restart_is_offline_since_its_last_heard_time(hass, panel_entry):  # @req HA-240
    """The live view said "Offline since ?": `since` lived in memory only and the restart emptied it."""
    from custom_components.lumilang import virtual, websocket

    fire(hass, "up/health", {"version": "x", "up_ms": 5})
    await hass.async_block_till_done()
    heard = panel_entry.runtime_data.data.last_seen
    await _restart(hass, panel_entry)
    await tick(hass, HEALTH_STALE + 1)  # the panel is still off: nothing live since the start
    panel = panel_entry.runtime_data
    assert panel.data.online is not True and panel.data.last_seen == heard
    assert virtual.mirror_status(panel)["since"] == heard.isoformat()
    assert websocket._panel_info(hass, panel)["since"] == heard.isoformat()
