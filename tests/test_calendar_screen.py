"""The hero calendar screen (display-fleet UI-117, HA-93): the pinned example, its state read from a calendar."""

from __future__ import annotations

import datetime
import json
from pathlib import Path
import subprocess
import sys

from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
import pytest
import voluptuous as vol

from custom_components.lumilang import calendar_screen
from custom_components.lumilang.forecast import DASH
from custom_components.lumilang.lumilang import parse_document

ROOT = Path(__file__).parent.parent
EXAMPLE = json.loads(
    (Path(__file__).parent / "fixtures" / "hero_calendar" / "hero-calendar.scenarios.json").read_text("utf-8")
)
SCENARIOS = EXAMPLE["scenarios"]
BERLIN = "Europe/Berlin"
CALENDAR = "calendar.family"


@pytest.fixture(autouse=True)
def berlin():
    """HA's own time zone: an event's day is read in it."""
    dt_util.set_default_time_zone(dt_util.get_time_zone(BERLIN))
    yield
    dt_util.set_default_time_zone(datetime.UTC)


def test_the_example_is_the_pinned_one():
    """The document is the one at the commit scripts/hero_calendar.py records (REG-7)."""
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts/hero_calendar.py"), "--check"], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr


def test_the_pinned_document_is_a_valid_lumilang_document():
    assert parse_document(calendar_screen.document())["id"] == "hero_calendar"


@pytest.mark.parametrize("name", SCENARIOS)
def test_the_state_is_the_examples_for_each_scenario(name):
    """`state_for` gives each scenario's recorded state, key for key."""
    scenario = SCENARIOS[name]
    state = calendar_screen.state_for(
        datetime.date.fromisoformat(scenario["today"]),
        scenario["events"],
        scenario["weather"],
        EXAMPLE["icons"],
        EXAMPLE["calendar"],
    )
    assert state == scenario["state"]
    assert len(state) == 26


def test_the_scenarios_cover_what_the_screen_shows():
    assert {"today", "tomorrow", "twoday", "unknown", "quiet", "long", "nowx", "offline", "running"} <= set(SCENARIOS)


def test_an_event_of_countless_days_is_read_where_it_lies_on_the_screen():
    today = datetime.date(2026, 10, 17)
    state = calendar_screen.state_for(today, [{"title": "Dauer", "start": "2000-01-01", "days": 10**9}], None, {}, "A")
    assert state["h_state"] == 3 and state["d_mark"] == [1] * calendar_screen.HORIZON


def test_a_picture_that_is_not_drawn_is_refused():
    with pytest.raises(ValueError, match="not a picture"):
        calendar_screen.state_for(datetime.date(2026, 10, 17), [], None, {"x": "bin-bag"}, "A")
    with pytest.raises(vol.Invalid):
        calendar_screen.ICONS_SCHEMA({"x": "bin-bag"})
    with pytest.raises(vol.Invalid):
        calendar_screen.ICONS_SCHEMA({"": "bin"})  # an empty keyword would match every title


def test_missing_humidity_or_wind_leaves_its_part_out():
    state = calendar_screen.state_for(
        datetime.date(2026, 10, 17), [], {"condition": "sunny", "temperature": 9.6, "humidity": 40}, {}, "A"
    )
    assert (state["w_temp"], state["w_detail"]) == ("10°", "40 %")


# --- the events: what calendar.get_events says, as days ----------------------------------------------------------


def _event(summary, start, end):
    return {"summary": summary, "start": start, "end": end}


def test_a_whole_day_event_covers_its_days_and_its_end_is_the_day_after():
    got = calendar_screen.events_from(
        [_event("Restmüll", "2026-10-20", "2026-10-21"), _event("Klassenfahrt", "2026-11-03", "2026-11-06")]
    )
    assert got == [
        {"title": "Restmüll", "start": "2026-10-20", "days": 1},
        {"title": "Klassenfahrt", "start": "2026-11-03", "days": 3},
    ]


def test_a_timed_event_is_on_the_day_it_starts_in_local_time():
    # 22:30 UTC is 00:30 the next day in Berlin
    got = calendar_screen.events_from([_event("Nachtwache", "2026-10-19T22:30:00+00:00", "2026-10-19T23:30:00+00:00")])
    assert got == [{"title": "Nachtwache", "start": "2026-10-20", "days": 1}]


def test_an_event_over_midnight_is_two_days_and_one_ending_at_midnight_is_one():
    over = _event("Feier", "2026-10-19T23:00:00+02:00", "2026-10-20T01:00:00+02:00")
    until_midnight = _event("Kino", "2026-10-19T20:00:00+02:00", "2026-10-20T00:00:00+02:00")
    assert calendar_screen.events_from([over, until_midnight]) == [
        {"title": "Kino", "start": "2026-10-19", "days": 1},
        {"title": "Feier", "start": "2026-10-19", "days": 2},
    ]


def test_two_events_on_one_day_keep_the_whole_day_first_then_the_hours():
    got = calendar_screen.events_from(
        [
            _event("Zahnarzt", "2026-10-20T09:00:00+02:00", "2026-10-20T10:00:00+02:00"),
            _event("Restmüll", "2026-10-20", "2026-10-21"),
            _event("Apotheke", "2026-10-20T08:00:00+02:00", "2026-10-20T08:30:00+02:00"),
        ]
    )
    assert [event["title"] for event in got] == ["Restmüll", "Apotheke", "Zahnarzt"]


def test_a_title_the_faces_cannot_draw_is_cleaned_and_a_blank_one_is_a_dash():
    got = calendar_screen.events_from(
        [_event("Kino \U0001f3ac\nzweite Zeile", "2026-10-20", "2026-10-21"), _event("", "2026-10-21", "2026-10-22")]
    )
    assert got[0]["title"] == "Kino" and got[1]["title"] == DASH


def test_what_is_no_event_is_left_out():
    assert calendar_screen.events_from(None) == []
    assert calendar_screen.events_from(["x", {"summary": "no start"}, _event("ok", "2026-10-20", "2026-10-21")]) == [
        {"title": "ok", "start": "2026-10-20", "days": 1}
    ]


# --- reading a calendar entity ---------------------------------------------------------------------------------


def _calendar(hass, answer):
    calls = []

    async def get_events(call):
        calls.append(dict(call.data))
        if isinstance(answer, Exception):
            raise answer
        return {call.data["entity_id"]: {"events": answer}}

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    return calls


async def test_the_read_asks_for_today_and_sixty_days_on(hass):
    hass.states.async_set(CALENDAR, "off")
    calls = _calendar(hass, [_event("Restmüll", "2026-10-20", "2026-10-21")])
    got = await calendar_screen.async_events(hass, CALENDAR, datetime.date(2026, 10, 17))
    assert got == [{"title": "Restmüll", "start": "2026-10-20", "days": 1}]
    assert calls == [  # local midnights: the clocks change on the 25th
        {
            "entity_id": CALENDAR,
            "start_date_time": "2026-10-17T00:00:00+02:00",
            "end_date_time": "2026-12-17T00:00:00+01:00",
        }
    ]


async def test_a_recurring_series_is_read_as_the_occurrences_the_calendar_gives(hass):
    """A series arrives as one event a week; the screen lists the days, the hero is the first."""
    weekly = [_event("Restmüll", f"2026-10-{day}", f"2026-10-{day + 1}") for day in (20, 27)] + [
        _event("Restmüll", "2026-11-03", "2026-11-04")
    ]
    hass.states.async_set(CALENDAR, "off")
    _calendar(hass, weekly)
    today = datetime.date(2026, 10, 17)
    state = calendar_screen.state_for(
        today, await calendar_screen.async_events(hass, CALENDAR, today), None, {"Restmüll": "sack"}, "Familie"
    )
    assert (state["h_name"], state["h_date"], state["h_t"][0]) == ("Restmüll", "20.10.", calendar_screen.SACK)
    assert state["l_sub"][:2] == ["Di 27.10.", "Di 3.11."] and state["l_due"][:2] == ["in 10 Tagen", "in 17 Tagen"]


@pytest.mark.parametrize("calendar_state", [None, "unavailable"])
async def test_an_unavailable_calendar_is_none_and_the_screen_says_so(hass, calendar_state):
    if calendar_state:
        hass.states.async_set(CALENDAR, calendar_state)
    calls = _calendar(hass, [_event("Never shown", "2026-10-20", "2026-10-21")])
    assert await calendar_screen.async_events(hass, CALENDAR, datetime.date(2026, 10, 17)) is None
    assert not calls
    state = calendar_screen.state_for(datetime.date(2026, 10, 17), None, None, {}, "Familie")
    assert state["h_name"] == "Kalender nicht erreichbar" and state["l_on"] == [0] * 4 and state["d_mark"] == [0] * 14


async def test_a_read_that_fails_or_has_no_service_is_none(hass):
    hass.states.async_set(CALENDAR, "off")
    assert await calendar_screen.async_events(hass, CALENDAR, datetime.date(2026, 10, 17)) is None  # no service
    _calendar(hass, HomeAssistantError("the calendar's server is down"))
    assert await calendar_screen.async_events(hass, CALENDAR, datetime.date(2026, 10, 17)) is None


async def test_the_reading_is_in_degrees_and_kilometres_an_hour(hass):
    hass.states.async_set(
        "weather.us", "sunny", {"temperature": 50, "temperature_unit": "°F", "wind_speed": 10, "wind_speed_unit": "mph"}
    )
    reading = calendar_screen.reading(hass, "weather.us")
    assert reading["temperature"] == pytest.approx(10) and reading["wind"] == pytest.approx(16.09, abs=0.01)
    assert reading["humidity"] is None
    hass.states.async_set("weather.us", "unavailable")
    assert calendar_screen.reading(hass, "weather.us") is None and calendar_screen.reading(hass, None) is None


async def test_a_missing_weather_entity_reads_wetter_fehlt_and_the_rest_is_as_ever(hass, freezer):
    freezer.move_to("2026-10-17T10:00:00+00:00")
    hass.states.async_set(CALENDAR, "off", {"friendly_name": "Familie"})
    _calendar(hass, [_event("Restmüll", "2026-10-20", "2026-10-21")])
    step = {"type": "calendar", "entity_id": CALENDAR, "icons": {"Restmüll": "sack"}, "weather": "weather.gone"}
    document, bindings, state = await calendar_screen.async_build(hass, step, dt_util.utcnow().timestamp())
    assert (state["w_temp"], state["w_detail"]) == ("--", "Wetter fehlt")
    assert (state["cal"], state["today"], state["h_name"], state["h_t"][0]) == ("Familie", "Sa 17.10.", "Restmüll", 4)
    assert bindings == {} and document["id"] == "hero_calendar"
