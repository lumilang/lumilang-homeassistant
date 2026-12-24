"""A sleeper is available until its next wake is overdue, and a show says when it will appear."""  # @req HA-88

from __future__ import annotations

from datetime import timedelta

from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang.const import DOMAIN

from .conftest import fire, published

INTERVAL = 900
OVERDUE = INTERVAL * 1.5 + 60  # seconds after its last message


async def _after(hass, seconds: float) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def _asleep(hass, interval=INTERVAL) -> None:
    fire(hass, "up/power", {"v": 1, "mode": "deep", "interval_s": interval, "wake": "timer"})
    fire(hass, "up/status", "sleeping")
    await hass.async_block_till_done()


def _away(hass) -> list[str]:
    return [i for d, i in ir.async_get(hass).issues if d == DOMAIN and "panel_away" in i]


async def test_a_sleeper_is_available_until_its_wake_is_overdue(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    await _asleep(hass)
    assert panel.data.online is True
    await _after(hass, OVERDUE - 30)
    assert panel.data.online is True and not _away(hass)
    await _after(hass, OVERDUE + 1)
    assert panel.data.online is False
    await _after(hass, OVERDUE + 1)  # the loop's clock stands still under test: this is it passing
    assert len(_away(hass)) == 1  # the repair comes with the missed wake, not an hour later


async def test_a_sleeper_back_online_ends_the_repair(hass, mqtt_mock, panel_entry):
    await _asleep(hass)
    await _after(hass, OVERDUE + 1)
    fire(hass, "up/status", "online")
    await hass.async_block_till_done()
    assert panel_entry.runtime_data.data.online is True and not _away(hass)


async def test_a_panel_that_reports_no_interval_keeps_the_fixed_windows(hass, mqtt_mock, panel_entry):
    fire(hass, "up/status", "sleeping")
    await hass.async_block_till_done()
    assert panel_entry.runtime_data.interval is None
    await _after(hass, OVERDUE + 1)
    assert not _away(hass)  # nothing to time it by: the hour of AWAY_AFTER


async def test_a_reported_interval_is_capped_at_a_day(hass, mqtt_mock, panel_entry):
    await _asleep(hass, interval=10**9)
    assert panel_entry.runtime_data.interval == 86400


async def test_a_show_to_a_sleeper_answers_at_once_with_its_next_wake(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    await _asleep(hass)
    mqtt_mock.async_publish.reset_mock()
    out = await hass.services.async_call(
        DOMAIN,
        "show",
        {
            "device_id": [_device(hass, panel_entry)],
            "document": {"lumilang": 1, "id": "x", "root": {"type": "col", "children": []}},
        },
        blocking=True,
        return_response=True,
    )
    report = out["reports"][panel.panel_id]
    assert report["delivery"] == "pending"
    assert report["next_wake"] == (panel.data.last_seen + timedelta(seconds=INTERVAL)).isoformat()
    assert not published(mqtt_mock, "dn/lumilang/patch") and not published(mqtt_mock, "dn/lumilang/doc")


async def test_a_waited_show_to_a_sleeper_is_not_a_refusal(hass, mqtt_mock, panel_entry):
    await _asleep(hass)
    await hass.services.async_call(
        DOMAIN,
        "show",
        {
            "device_id": [_device(hass, panel_entry)],
            "document": {"lumilang": 1, "id": "x", "root": {"type": "col", "children": []}},
            "wait": True,
        },
        blocking=True,
    )


def _device(hass, entry) -> str:
    return dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)[0].id
