"""Screens in turn by the clock."""  # @req HA-93

from __future__ import annotations

import datetime
import logging

from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
import voluptuous as vol

from custom_components.lumilang.const import DOMAIN, SLEEPER_QUIET

from .conftest import fire, published

QUARTER = 900
HOME, GARDEN = "weather.home", "weather.garden"


# --- the cycle ---------------------------------------------------------------------------------------------------


def _steps() -> list[dict]:
    return [{"type": "weather", "entity_id": HOME}, {"type": "weather", "entity_id": GARDEN}]


def _at(freezer, iso: str) -> datetime.datetime:
    moment = datetime.datetime.fromisoformat(iso)
    freezer.move_to(moment)
    return moment


async def _turn_to(hass, freezer, iso: str) -> None:
    """The clock reaches `iso`; the cycle's timer for it fires."""
    async_fire_time_changed(hass, _at(freezer, iso))
    await hass.async_block_till_done()


async def _cycle(hass, panel_entry, steps=None, **extra) -> None:
    await hass.services.async_call(
        DOMAIN,
        "cycle",
        {"device_id": panel_entry.runtime_data.device_id, "screens": steps if steps is not None else _steps(), **extra},
        blocking=True,
    )
    await hass.async_block_till_done()


def _shown(panel) -> set[str]:
    """The weather entities the shown screen is bound to."""
    return {b["entity_id"] for b in panel.screen["bindings"].values() if b.get("entity_id", "").startswith("weather.")}


@pytest.fixture
async def clock(hass, freezer):
    await hass.config.async_set_time_zone("Europe/Berlin")
    for entity in (HOME, GARDEN):
        hass.states.async_set(entity, "rainy", {"temperature": 11, "temperature_unit": "°C", "humidity": 99})
    hass.states.async_set("zone.home", "0", {"friendly_name": "Musterstadt"})
    return freezer


async def test_the_screens_alternate_on_the_quarter_hours(hass, mqtt_mock, panel_entry, clock):
    panel = panel_entry.runtime_data
    _at(clock, "2026-10-17T12:07:00+00:00")  # slot 1991376 is even: the first screen
    await _cycle(hass, panel_entry)
    seen = [_shown(panel)]
    for quarter in ("12:15", "12:30", "12:45"):
        await _turn_to(hass, clock, f"2026-10-17T{quarter}:00+00:00")
        seen.append(_shown(panel))
    assert seen == [{HOME}, {GARDEN}, {HOME}, {GARDEN}]


async def test_a_slot_missed_shows_the_slots_own_screen_not_the_next_in_line(hass, mqtt_mock, panel_entry, clock):
    _at(clock, "2026-10-17T12:07:00+00:00")
    await _cycle(hass, panel_entry)
    # the 12:15 timer ran late: this slot's screen, not the next
    await _turn_to(hass, clock, "2026-10-17T12:30:00+00:00")
    assert _shown(panel_entry.runtime_data) == {HOME}


async def test_a_sleeping_panel_gets_the_retained_screen_without_a_patch(hass, mqtt_mock, panel_entry, clock):
    fire(hass, "up/power", {"v": 1, "mode": "deep", "interval_s": QUARTER}, retain=True)
    fire(hass, "up/status", "sleeping", retain=True)
    _at(clock, "2026-10-17T12:07:00+00:00")
    await _cycle(hass, panel_entry)
    # a sleeper's newest goes out when quiet
    await _turn_to(hass, clock, "2026-10-17T12:07:00+00:00")
    assert not published(mqtt_mock, "dn/lumilang/doc")
    async_fire_time_changed(hass, dt_util.utcnow() + datetime.timedelta(seconds=SLEEPER_QUIET + 1))
    await hass.async_block_till_done()
    assert published(mqtt_mock, "dn/lumilang/doc")[-1][1] is True
    assert not published(mqtt_mock, "dn/lumilang/patch")
    assert published(mqtt_mock, "dn/lumilang/rev")


async def test_the_cycle_comes_back_after_a_restart_at_the_slot_it_is_in(hass, mqtt_mock, panel_entry, clock):
    _at(clock, "2026-10-17T12:07:00+00:00")
    await _cycle(hass, panel_entry)
    assert await hass.config_entries.async_unload(panel_entry.entry_id)
    _at(clock, "2026-10-17T12:20:00+00:00")
    assert await hass.config_entries.async_setup(panel_entry.entry_id)
    await hass.async_block_till_done()
    panel = panel_entry.runtime_data
    assert _shown(panel) == {GARDEN}
    await _turn_to(hass, clock, "2026-10-17T12:30:00+00:00")
    assert _shown(panel) == {HOME}


async def _restart_with(hass, panel_entry, saved: list[dict], hass_storage) -> None:
    """The entry set up again with `saved` as the cycle it stored before an update that removed a screen type."""
    assert await hass.config_entries.async_unload(panel_entry.entry_id)
    key = f"{DOMAIN}.{panel_entry.entry_id}.cycle"
    hass_storage[key] = {"version": 1, "minor_version": 1, "key": key, "data": {"screens": saved, "minutes": 15}}
    assert await hass.config_entries.async_setup(panel_entry.entry_id)
    await hass.async_block_till_done()


async def test_a_saved_screen_of_a_removed_type_is_dropped_with_one_warning(
    hass, mqtt_mock, panel_entry, clock, hass_storage, caplog
):
    _at(clock, "2026-10-17T12:07:00+00:00")
    removed = {"type": "retired", "entity_id": HOME}
    with caplog.at_level(logging.WARNING):
        await _restart_with(hass, panel_entry, [{"type": "weather", "entity_id": GARDEN}, removed], hass_storage)
    panel = panel_entry.runtime_data
    assert panel.cycle.steps == [{"type": "weather", "entity_id": GARDEN}]
    assert _shown(panel) == {GARDEN}
    assert len([r for r in caplog.records if "no longer exists" in r.getMessage()]) == 1
    key = f"{DOMAIN}.{panel_entry.entry_id}.cycle"
    assert hass_storage[key]["data"]["screens"] == panel.cycle.steps


async def test_a_saved_cycle_of_only_removed_screens_ends(hass, mqtt_mock, panel_entry, clock, hass_storage):
    _at(clock, "2026-10-17T12:07:00+00:00")
    await _restart_with(hass, panel_entry, [{"type": "retired", "entity_id": HOME}], hass_storage)
    panel = panel_entry.runtime_data
    assert panel.cycle.steps == [] and not published(mqtt_mock, "dn/lumilang/doc")
    assert f"{DOMAIN}.{panel_entry.entry_id}.cycle" not in hass_storage


async def test_another_screen_ends_the_cycle_at_the_next_slot(hass, mqtt_mock, panel_entry, clock):
    _at(clock, "2026-10-17T12:07:00+00:00")
    await _cycle(hass, panel_entry)
    hass.states.async_set("sensor.outside", "5", {"unit_of_measurement": "°C"})
    await panel_entry.runtime_data.async_show_spec({"tiles": ["sensor.outside"]})
    shown = len(published(mqtt_mock, "dn/lumilang/doc"))
    await _turn_to(hass, clock, "2026-10-17T12:15:00+00:00")
    await _turn_to(hass, clock, "2026-10-17T12:30:00+00:00")
    assert len(published(mqtt_mock, "dn/lumilang/doc")) == shown and panel_entry.runtime_data.cycle.steps == []


async def test_an_empty_list_ends_the_cycle(hass, mqtt_mock, panel_entry, clock):
    _at(clock, "2026-10-17T12:07:00+00:00")
    await _cycle(hass, panel_entry)
    await _cycle(hass, panel_entry, [])
    shown = len(published(mqtt_mock, "dn/lumilang/doc"))
    await _turn_to(hass, clock, "2026-10-17T12:15:00+00:00")
    assert len(published(mqtt_mock, "dn/lumilang/doc")) == shown


async def test_a_screen_of_a_removed_type_is_refused_and_the_cycle_stays(hass, mqtt_mock, panel_entry, clock):
    _at(clock, "2026-10-17T12:07:00+00:00")
    await _cycle(hass, panel_entry)
    with pytest.raises(vol.Invalid):
        await _cycle(hass, panel_entry, [{"type": "retired", "entity_id": HOME}])
    assert panel_entry.runtime_data.cycle.steps == _steps()
