"""The agenda (display-fleet HA-69): a calendar's coming events as arrays, the binding that reads them, the 2x2 tile."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path

from homeassistant.core import SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
import voluptuous as vol

from custom_components.lumilang import agenda, display as displays
from custom_components.lumilang.bindings import (
    SOURCES,
    BindingSet,
    async_source_values,
    async_values,
    parse_bindings,
)
from custom_components.lumilang.sources import refuse_options
from custom_components.lumilang.spec import compile_spec
from custom_components.lumilang.tiles import TEXTS, Entity

from .test_spec import CTX, _ok

GOLDEN = Path(__file__).parent / "golden" / "calendar.family.2x2.json"
NOW = datetime(2026, 10, 9, 12, 20, tzinfo=UTC)  # 14:20 in Berlin (UTC+2), a Friday
BERLIN = "Europe/Berlin"


@pytest.fixture(autouse=True)
def berlin():
    """HA's own time zone: an event's hour is read in it."""
    dt_util.set_default_time_zone(dt_util.get_time_zone(BERLIN))
    yield
    dt_util.set_default_time_zone(UTC)


def _ev(summary, start, end, location=None):
    return {"summary": summary, "start": start, "end": end} | ({"location": location} if location else {})


TODAY = _ev("Dentist", "2026-10-09T15:30:00+02:00", "2026-10-09T16:15:00+02:00", "Dr. Meier, Hauptstrasse 4")
LATER = _ev("Piano", "2026-10-09T17:00:00+02:00", "2026-10-09T17:45:00+02:00")
SATURDAY = _ev("Parents' evening", "2026-10-10T19:00:00+02:00", "2026-10-10T21:00:00+02:00", "School")
SUNDAY = _ev("Grandma", "2026-10-11", "2026-10-12")
RUNNING = _ev("Workshop", "2026-10-09T09:00:00+02:00", "2026-10-09T17:00:00+02:00")
OVER = _ev("Lunch", "2026-10-09T12:00:00+02:00", "2026-10-09T13:00:00+02:00")


def test_a_timed_event_reads_its_hour_and_its_weekday_when_not_today():  # @req HA-69
    p = agenda.parts([TODAY, SATURDAY], 3, NOW, TEXTS)
    assert p["titles"] == ["Dentist", "Parents' evening", ""]
    assert p["starts"] == ["15:30", "Sat 19:00", ""]
    assert p["ends"] == ["16:15", "21:00", ""]
    assert p["places"] == ["Dr. Meier, Hauptstrasse 4", "School", ""]
    assert all(len(v) == 3 for v in p.values())  # exactly `count`, whatever the calendar holds


def test_a_whole_day_event_reads_its_weekday_or_all_day_while_it_is_on():  # @req HA-69
    on_now = _ev("Holiday", "2026-10-08", "2026-10-11")  # began yesterday, runs to Saturday
    p = agenda.parts([SUNDAY, on_now], 2, NOW, TEXTS)
    assert p["titles"] == ["Holiday", "Grandma"]
    assert p["starts"] == ["All day", "Sun"] and p["ends"] == ["", ""]


def test_an_event_that_began_earlier_shows_its_start_and_one_that_is_over_is_left_out():  # @req HA-69
    p = agenda.parts([OVER, RUNNING, TODAY], 3, NOW, TEXTS)
    assert p["titles"] == ["Workshop", "Dentist", ""] and p["starts"][0] == "09:00"
    assert agenda.parts([_ev("Yesterday", "2026-10-08T22:00:00+02:00", "2026-10-09T01:00:00+02:00")], 1, NOW, TEXTS)[
        "titles"
    ] == [TEXTS["no_events"]]


def test_an_event_that_ends_another_day_names_that_day():  # @req HA-69
    night = _ev("Night shift", "2026-10-09T22:00:00+02:00", "2026-10-10T06:00:00+02:00")
    assert agenda.parts([night], 1, NOW, TEXTS)["ends"] == ["Sat 06:00"]


def test_events_are_sorted_by_start_and_cut_to_count():  # @req HA-69
    p = agenda.parts([SATURDAY, LATER, SUNDAY, TODAY], 3, NOW, TEXTS)
    assert p["titles"] == ["Dentist", "Piano", "Parents' evening"]


def test_an_empty_calendar_says_so_in_its_first_row_only():  # @req HA-69
    p = agenda.parts([], 3, NOW, TEXTS)
    assert p["titles"] == [TEXTS["no_events"], "", ""] and p["starts"] == [""] * 3
    assert agenda.parts(None, 2, NOW, TEXTS)["titles"][0] == TEXTS["no_events"]  # an answer that is no list


def test_what_the_panels_faces_cannot_draw_is_dropped_and_a_long_text_is_cut():  # @req HA-69
    p = agenda.parts(
        [_ev("Bins \U0001f5d1 out\nsecond line", "2026-10-09T15:00:00+02:00", "2026-10-09T16:00:00+02:00")],
        1,
        NOW,
        TEXTS,
    )
    assert p["titles"] == ["Bins out"]  # the emoji and the second line, gone
    long = agenda.clean("x" * 80)
    assert len(long) == agenda.CUT and long.endswith("…")
    only = agenda.parts([_ev("\U0001f5d1", "2026-10-09T15:00:00+02:00", "2026-10-09T16:00:00+02:00")], 1, NOW, TEXTS)
    assert only["titles"] == [agenda.DASH]  # a title of nothing drawable is a dash, never a blank row


def test_a_malformed_event_is_skipped_and_the_rest_are_kept():  # @req HA-69
    junk = [
        None,
        3,
        {"summary": "No start"},
        {"summary": "Bad", "start": "soon"},
        _ev("Ok", "2026-10-09T15:00:00+02:00", "x"),
    ]
    assert agenda.parts(junk, 3, NOW, TEXTS)["titles"] == ["Ok", "", ""]


# --- the binding ------------------------------------------------------------------------------------------------


def _calendar(hass, answer):
    calls = []

    async def get_events(call):
        calls.append(dict(call.data))
        if isinstance(answer, Exception):
            raise answer
        return {call.data["entity_id"]: {"events": answer}}

    hass.services.async_register("calendar", "get_events", get_events, supports_response=SupportsResponse.ONLY)
    return calls


def _bindings(hass, count=3, hours=48, parts=agenda.PARTS):
    spec = {"calendar": "calendar.family", "count": count, "within_hours": hours}
    return parse_bindings(hass, {f"a.{p}": {**spec, "part": p} for p in parts})


async def test_the_binding_asks_once_for_every_part_and_sends_each(hass, freezer):  # @req HA-69
    await hass.config.async_set_time_zone(BERLIN)
    freezer.move_to(NOW)
    hass.states.async_set("calendar.family", "off")
    calls = _calendar(hass, [TODAY, LATER, SATURDAY])
    seen: list[dict] = []
    bs = BindingSet(hass, _bindings(hass), seen.append)
    first = bs.async_start()
    assert first["a.titles"] == ["", "", ""]  # the declared default, at once
    await hass.async_block_till_done()
    assert calls == [{"entity_id": "calendar.family", "duration": {"hours": 48}}]
    assert seen[-1]["a.titles"] == ["Dentist", "Piano", "Parents' evening"] and seen[-1]["a.starts"][2] == "Sat 19:00"
    assert bs.values["a.places"] == ["Dr. Meier, Hauptstrasse 4", "", "School"]
    bs.async_stop()


async def test_the_calendars_own_change_asks_again_after_a_minute_and_the_interval_every_quarter_hour(
    hass, freezer
):  # @req HA-69
    await hass.config.async_set_time_zone(BERLIN)
    freezer.move_to(NOW)
    hass.states.async_set("calendar.family", "off")
    calls = _calendar(hass, [TODAY])
    bs = BindingSet(hass, _bindings(hass, parts=("titles",)), lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    assert len(calls) == 1
    hass.states.async_set("calendar.family", "on")  # an event began: within the minute, nothing more is asked
    await hass.async_block_till_done()
    assert len(calls) == 1
    freezer.tick(timedelta(seconds=61))
    hass.states.async_set("calendar.family", "off")
    await hass.async_block_till_done()
    assert len(calls) == 2
    freezer.tick(timedelta(minutes=15))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(calls) == 3
    bs.async_stop()


async def test_two_looks_ahead_are_two_reads_and_one_is_one(hass, freezer):  # @req HA-69
    await hass.config.async_set_time_zone(BERLIN)
    freezer.move_to(NOW)
    hass.states.async_set("calendar.family", "off")
    calls = _calendar(hass, [TODAY, SATURDAY])
    raw = {
        "a.short": {"calendar": "calendar.family", "part": "titles", "count": 1, "within_hours": 6},
        "a.long": {"calendar": "calendar.family", "part": "titles", "count": 2, "within_hours": 72},
        "a.again": {"calendar": "calendar.family", "part": "starts", "count": 2, "within_hours": 72},
    }
    bs = BindingSet(hass, parse_bindings(hass, raw), lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    assert sorted(c["duration"]["hours"] for c in calls) == [6, 72]
    assert bs.values["a.short"] == ["Dentist"] and bs.values["a.long"] == ["Dentist", "Parents' evening"]
    bs.async_stop()


@pytest.mark.parametrize(
    "error", [HomeAssistantError("boom"), ServiceValidationError("no"), vol.Invalid("bad"), ValueError("x")]
)
async def test_a_failed_read_keeps_the_rows_as_they_were(hass, freezer, error):  # @req HA-69
    await hass.config.async_set_time_zone(BERLIN)
    freezer.move_to(NOW)
    hass.states.async_set("calendar.family", "off")
    _calendar(hass, [TODAY])
    bs = BindingSet(hass, _bindings(hass, parts=("titles",)), lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    good = dict(bs.values)
    hass.services.async_remove("calendar", "get_events")
    _calendar(hass, error)
    sent = []
    bs.on_change = sent.append
    await bs._fetch_source(SOURCES["calendar"], "calendar.family", bs.bindings)
    assert bs.values == good and sent == []  # nothing blanked, nothing sent
    bs.async_stop()


async def test_no_calendar_service_keeps_the_defaults(hass):  # @req HA-69
    hass.states.async_set("calendar.family", "off")
    bs = BindingSet(hass, _bindings(hass, parts=("titles",)), lambda _d: pytest.fail("nothing changed"))
    bs.async_start()
    await hass.async_block_till_done()
    assert bs.values["a.titles"] == ["", "", ""]
    bs.async_stop()


@pytest.mark.parametrize("state", [None, "unavailable"])
async def test_a_calendar_that_is_gone_or_unavailable_says_so_in_home_assistants_words(
    hass, freezer, state
):  # @req HA-69
    freezer.move_to(NOW)
    if state:
        hass.states.async_set("calendar.family", state)
    calls = _calendar(hass, [TODAY])
    bs = BindingSet(hass, _bindings(hass, parts=("titles", "starts")), lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    assert bs.values["a.titles"] == [TEXTS["not_found" if state is None else state], "", ""] and bs.values[
        "a.starts"
    ] == ["", "", ""]
    assert calls == []  # nothing to ask
    bs.async_stop()


async def test_the_editors_preview_reads_once_and_waits(hass, freezer):  # @req HA-69
    await hass.config.async_set_time_zone(BERLIN)
    freezer.move_to(NOW)
    hass.states.async_set("calendar.family", "off")
    calls = _calendar(hass, [TODAY])
    bound = _bindings(hass, parts=("titles", "starts")) + parse_bindings(hass, {"x": "light.kitchen"})
    got = await async_source_values(hass, bound)
    assert len(calls) == 1 and got["a.titles"] == ["Dentist", "", ""] and "x" not in got
    assert async_values(hass, bound)["a.titles"] == ["", "", ""]  # sync: the default


def test_a_binding_says_in_plain_words_what_is_wrong():  # @req HA-69
    def bad(spec):
        with pytest.raises(vol.Invalid) as err:
            parse_bindings(None, {"a.x": spec})
        return str(err.value)

    cal = {"calendar": "calendar.family"}
    assert (
        bad({**cal, "part": "highs"})
        == "binding a.x: a calendar has no part 'highs'; its parts are titles, starts, ends, places"
    )
    assert bad({**cal, "count": 9}) == "binding a.x: a calendar shows 1 to 8 events, not 9"
    assert bad({**cal, "within_hours": 1000}) == "binding a.x: a calendar looks 1 to 720 hours ahead, not 1000"
    assert "does not belong to domain 'calendar'" in bad({"calendar": "light.kitchen"})
    assert "exclusion" in bad({**cal, "history": "sensor.x"})  # one source a binding


def test_an_option_a_source_has_no_use_for_is_named():  # @req HA-69
    with pytest.raises(vol.Invalid, match="a calendar takes no options, not within_hours"):
        refuse_options("a.x", "a calendar", {"within_hours": 5}, ())


# --- the tile ---------------------------------------------------------------------------------------------------

CALENDAR = {"calendar.family": Entity("calendar.family", "Family", attributes={"friendly_name": "Family"})}


@pytest.mark.parametrize(
    "glass",
    [
        displays.Display(480, 320, 165, nodes=200),
        displays.Display(800, 480, 133, nodes=200),
        displays.Display(320, 240, 167),
        displays.Display(466, 466, 326, "round", nodes=200),
        displays.Display(400, 300, 119, touch=False, color="bwr"),
    ],
)
def test_a_calendars_2x2_tile_is_an_agenda_on_every_glass(glass):  # @req HA-69
    ctx = type(CTX)(CTX.entities | CALENDAR, CTX.translations, CTX.temp_unit)
    screen = compile_spec({"tiles": [{"entity": "calendar.family", "size": "2x2"}]}, glass, ctx)
    _ok(screen)
    assert '"type": "agenda"' in json.dumps(screen["document"]["root"])
    b = screen["bindings"]
    assert set(b) == {"t0.titles", "t0.starts"} and b["t0.titles"]["calendar"] == "calendar.family"
    assert b["t0.titles"]["count"] == len(b["t0.titles"]["default"]) and b["t0.titles"]["within_hours"] == 48


def test_a_calendar_is_an_agenda_from_the_picker_and_a_1x1_stays_a_reading():  # @req HA-69
    from custom_components.lumilang.tiles import default_kind, default_size

    assert default_size(default_kind("calendar"), CALENDAR["calendar.family"]) == "2x2"
    ctx = type(CTX)(CTX.entities | CALENDAR, CTX.translations, CTX.temp_unit)
    glass = displays.Display(480, 320, 165, nodes=200)
    for spec in (
        {"entity": "calendar.family", "size": "1x1"},
        {"entity": "calendar.family", "size": "2x2", "features": []},
    ):
        screen = compile_spec({"tiles": [spec]}, glass, ctx)
        assert "agenda" not in json.dumps(screen["document"]["root"]) and "t0.titles" not in screen["bindings"]


def test_agenda_golden():
    """The 3.5" 2x2 agenda; UPDATE_GOLDEN=1 rewrites it after a deliberate change."""
    ctx = type(CTX)(CTX.entities | CALENDAR, CTX.translations, CTX.temp_unit)
    screen = compile_spec(
        {"tiles": [{"entity": "calendar.family", "size": "2x2"}]}, displays.Display(480, 320, 165, nodes=200), ctx
    )
    got = {k: screen[k] for k in ("document", "bindings", "actions", "state")}
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    assert got == json.loads(GOLDEN.read_text())
