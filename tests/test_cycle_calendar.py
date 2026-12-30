"""A calendar screen in the cycle: its slot, its state read at each slot, the removed waste screen."""  # @req HA-93

from __future__ import annotations

import datetime
import logging

from homeassistant.core import SupportsResponse
import pytest
import voluptuous as vol

from custom_components.lumilang.const import DOMAIN

from . import test_cycle
from .conftest import published
from .test_cycle import GARDEN, HOME, _at, _cycle, _restart_with, _turn_to

clock = test_cycle.clock  # the cycle's own fixture: the time zone and the weather entities
CALENDAR = "calendar.family"
ICONS = {"Restmüll": "sack", "Grün": "bin"}


def _steps() -> list[dict]:
    return [
        {"type": "weather", "entity_id": HOME},
        {"type": "calendar", "entity_id": CALENDAR, "icons": ICONS, "weather": HOME},
    ]


def _event(summary: str, start: str, end: str) -> dict:
    return {"summary": summary, "start": start, "end": end}


def _calendar(hass, events: list[dict]) -> list[dict]:
    """A `calendar.get_events` that answers with `events` as the list stands at each call."""
    calls: list[dict] = []

    async def get_events(call):
        calls.append(dict(call.data))
        return {call.data["entity_id"]: {"events": list(events)}}

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    return calls


@pytest.fixture
def family(hass, clock):
    hass.states.async_set(CALENDAR, "off", {"friendly_name": "Familie"})
    return [_event("Restmüll", "2026-10-20", "2026-10-21"), _event("Grünabfälle", "2026-10-19", "2026-10-20")]


def _state(panel) -> dict:
    return panel.screen["state"]


async def test_a_calendar_screen_takes_its_slot_and_is_read_again_at_each_one(
    hass, mqtt_mock, panel_entry, clock, family
):
    events = family
    calls = _calendar(hass, events)
    _at(clock, "2026-10-17T12:07:00+00:00")  # an even slot: the weather
    await _cycle(hass, panel_entry, _steps())
    panel = panel_entry.runtime_data
    assert panel.screen["document"]["id"] != "hero_calendar" and not calls
    await _turn_to(hass, clock, "2026-10-17T12:15:00+00:00")  # an odd slot: the calendar
    state = _state(panel)
    assert panel.screen["document"]["id"] == "hero_calendar" and len(calls) == 1
    shown = (state["cal"], state["h_name"], state["h_date"], state["h_t"][0])
    assert shown == ("Familie", "Grünabfälle", "19.10.", 1)
    assert (state["w_temp"], state["l_top"][0]) == ("11°", "Restmüll")
    events.append(_event("Zahnarzt", "2026-10-18T09:00:00+02:00", "2026-10-18T10:00:00+02:00"))  # added in the calendar
    await _turn_to(hass, clock, "2026-10-17T12:30:00+00:00")
    assert panel.screen["document"]["id"] != "hero_calendar"
    await _turn_to(hass, clock, "2026-10-17T12:45:00+00:00")
    assert len(calls) == 2 and (_state(panel)["h_name"], _state(panel)["h_t"][0]) == ("Zahnarzt", 5)
    # the 0.4.7 keys go along, so a panel still holding the old design draws its pictures until the new document arrives
    assert (_state(panel)["h_t1"], _state(panel)["h_t2"]) == tuple(_state(panel)["h_t"])


async def test_the_day_is_the_local_one_and_a_new_day_is_a_new_state(hass, mqtt_mock, panel_entry, clock, family):
    _calendar(hass, family)
    _at(clock, "2026-10-17T21:50:00+00:00")  # 23:50 in Berlin
    await _cycle(hass, panel_entry, [_steps()[1]])
    panel = panel_entry.runtime_data
    assert _state(panel)["today"] == "Sa 17.10." and _state(panel)["h_n"] == 2
    await _turn_to(hass, clock, "2026-10-17T22:00:00+00:00")  # midnight in Berlin
    assert _state(panel)["today"] == "So 18.10." and _state(panel)["h_n"] == 1 and _state(panel)["h_state"] == 2


async def test_an_unavailable_calendar_says_so_and_nothing_is_invented(hass, mqtt_mock, panel_entry, clock, family):
    calls = _calendar(hass, family)
    hass.states.async_set(CALENDAR, "unavailable")
    _at(clock, "2026-10-17T12:07:00+00:00")
    await _cycle(hass, panel_entry, [_steps()[1]])
    state = _state(panel_entry.runtime_data)
    assert state["h_name"] == "Kalender nicht erreichbar" and state["l_on"] == [0] * 4 and not calls
    assert (state["h_t1"], state["h_t2"]) == tuple(state["h_t"])  # the old keys go along here too


async def test_a_missing_weather_entity_reads_wetter_fehlt(hass, mqtt_mock, panel_entry, clock, family):
    _calendar(hass, family)
    _at(clock, "2026-10-17T12:07:00+00:00")
    await _cycle(hass, panel_entry, [{**_steps()[1], "weather": "weather.gone"}])
    assert _state(panel_entry.runtime_data)["w_detail"] == "Wetter fehlt"


async def test_the_calendar_screen_goes_out_as_a_document_and_a_state_to_a_sleeping_panel(
    hass, mqtt_mock, panel_entry, clock, family
):
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    from custom_components.lumilang.const import SLEEPER_QUIET

    from .conftest import fire

    _calendar(hass, family)
    fire(hass, "up/power", {"v": 1, "mode": "deep", "interval_s": 900}, retain=True)
    fire(hass, "up/status", "sleeping", retain=True)
    _at(clock, "2026-10-17T12:07:00+00:00")
    await _cycle(hass, panel_entry, [_steps()[1]])
    async_fire_time_changed(hass, datetime.datetime.now(datetime.UTC) + datetime.timedelta(seconds=SLEEPER_QUIET + 1))
    await hass.async_block_till_done()
    document = published(mqtt_mock, "dn/lumilang/doc")[-1]
    assert document[1] is True and b"hero_calendar" in (
        document[0] if isinstance(document[0], bytes) else document[0].encode()
    )
    assert published(mqtt_mock, "dn/lumilang/rev") and not published(mqtt_mock, "dn/lumilang/patch")


async def test_a_calendar_step_needs_a_calendar_and_only_known_pictures(hass, mqtt_mock, panel_entry, clock, family):
    for bad in (
        {"type": "calendar", "entity_id": "sensor.x"},
        {"type": "calendar", "entity_id": CALENDAR, "icons": {"Restmüll": "dustbin"}},
        {"type": "calendar", "entity_id": CALENDAR, "weather": "sensor.x"},
    ):
        with pytest.raises(vol.Invalid):
            await _cycle(hass, panel_entry, [bad])


async def test_the_removed_waste_screen_is_refused_with_what_to_use_instead(
    hass, mqtt_mock, panel_entry, clock, family
):
    _at(clock, "2026-10-17T12:07:00+00:00")
    await _cycle(hass, panel_entry, [{"type": "weather", "entity_id": HOME}])
    with pytest.raises(vol.Invalid, match="Use a calendar screen"):
        await _cycle(hass, panel_entry, [{"type": "waste", "schedule": {"place": "X"}}])
    assert panel_entry.runtime_data.cycle.steps == [{"type": "weather", "entity_id": HOME}]  # the cycle stays


async def test_a_saved_waste_screen_is_dropped_and_the_log_says_what_to_use(
    hass, mqtt_mock, panel_entry, clock, family, hass_storage, caplog
):
    _calendar(hass, family)
    _at(clock, "2026-10-17T12:07:00+00:00")
    with caplog.at_level(logging.ERROR):
        await _restart_with(
            hass,
            panel_entry,
            [{"type": "weather", "entity_id": GARDEN}, {"type": "waste", "schedule": {}}],
            hass_storage,
        )
    assert panel_entry.runtime_data.cycle.steps == [{"type": "weather", "entity_id": GARDEN}]
    assert any("Use a calendar screen" in record.getMessage() for record in caplog.records)


async def test_a_saved_calendar_screen_comes_back_at_its_slot(
    hass, mqtt_mock, panel_entry, clock, family, hass_storage
):
    _calendar(hass, family)
    _at(clock, "2026-10-17T12:07:00+00:00")  # an even slot: the first screen of the list
    await _restart_with(
        hass, panel_entry, _steps()[::-1], hass_storage
    )  # calendar, weather: this slot is the calendar's
    assert _state(panel_entry.runtime_data)["h_name"] == "Grünabfälle"
    key = f"{DOMAIN}.{panel_entry.entry_id}.cycle"
    assert hass_storage[key]["data"]["screens"] == _steps()[::-1]
