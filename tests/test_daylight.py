"""The sun binding (display-fleet HA-71): the day's arc computed from the house's place, and its 2x2 tile."""

from __future__ import annotations

from datetime import UTC, datetime
import json
import os
from pathlib import Path

from homeassistant.util import dt as dt_util
import pytest
import voluptuous as vol

from custom_components.lumilang import daylight, display as displays
from custom_components.lumilang.bindings import BindingSet, parse_bindings
from custom_components.lumilang.spec import compile_spec
from custom_components.lumilang.tiles import Entity

from .test_spec import CTX, _ok

GOLDEN = Path(__file__).parent / "golden" / "sun.sun.2x2.json"
BERLIN_NOON = datetime(2026, 6, 21, 10, 0, tzinfo=UTC)  # 12:00 in Berlin, the longest day


@pytest.fixture(autouse=True)
def berlin():
    dt_util.set_default_time_zone(dt_util.get_time_zone("Europe/Berlin"))
    yield
    dt_util.set_default_time_zone(UTC)


def _at(hass, lat, lon=13.0):
    hass.config.latitude, hass.config.longitude, hass.config.elevation = lat, lon, 0


def test_a_summer_day_in_berlin_has_its_rise_set_length_and_a_peak_at_noon(hass):  # @req HA-71
    _at(hass, 52.0)
    got = daylight.parts(hass, BERLIN_NOON)
    assert (got["rise"], got["set"], got["length"]) == ("04:48", "21:31", "16 h 43 min")  # as the almanac has it
    assert len(got["arc"]) == daylight.SLOTS and max(got["arc"]) == got["arc"][6] >= 90  # slot 6 holds 12:00-14:00
    assert got["arc"][0] == 0 and got["arc"][-1] == 0 and got["now"] == 6
    assert 55 <= got["elevation"] <= 62


def test_the_arc_is_in_percent_of_the_highest_sun_the_latitude_gets(hass):  # @req HA-71
    _at(hass, 52.0)
    winter = daylight.parts(hass, datetime(2026, 12, 21, 11, 0, tzinfo=UTC))
    assert max(winter["arc"]) < max(daylight.parts(hass, BERLIN_NOON)["arc"]) and all(
        0 <= v <= 100 for v in winter["arc"]
    )
    assert winter["length"] == "7 h 43 min"


def test_a_polar_night_reads_dashes_and_an_arc_of_zeros(hass):  # @req HA-71
    _at(hass, 78.0, 15.0)
    got = daylight.parts(hass, datetime(2026, 12, 21, 11, 0, tzinfo=UTC))
    assert got["rise"] == daylight.DASH and got["set"] == daylight.DASH and got["length"] == "0 h"
    assert got["arc"] == [0] * daylight.SLOTS


def test_a_polar_day_has_a_whole_day_of_bars(hass):  # @req HA-71
    _at(hass, 78.0, 15.0)
    got = daylight.parts(hass, datetime(2026, 6, 21, 10, 0, tzinfo=UTC))
    assert got["rise"] == daylight.DASH and got["length"] == "24 h" and min(got["arc"]) > 0


def test_a_day_a_slot_long_marks_the_slot_now(hass):  # @req HA-71
    _at(hass, 52.0)
    assert daylight.parts(hass, datetime(2026, 6, 21, 22, 30, tzinfo=UTC))["now"] == 0  # 00:30 next day, Berlin
    assert daylight.parts(hass, datetime(2026, 6, 21, 21, 30, tzinfo=UTC))["now"] == 11  # 23:30


async def test_the_binding_computes_with_no_read_and_defaults_first(hass, freezer):  # @req HA-71
    await hass.config.async_set_time_zone("Europe/Berlin")
    _at(hass, 52.0)
    freezer.move_to(BERLIN_NOON)
    hass.states.async_set("sun.sun", "above_horizon")
    spec = {f"s.{p}": {"sun": "sun.sun", "part": p} for p in daylight.PARTS}
    bs = BindingSet(hass, parse_bindings(hass, spec), lambda _d: None)
    first = bs.async_start()
    assert first["s.arc"] == [0] * daylight.SLOTS and first["s.rise"] == ""
    await hass.async_block_till_done()
    assert bs.values["s.now"] == 6 and bs.values["s.arc"][6] >= 90
    bs.async_stop()


def test_a_binding_says_in_plain_words_what_is_wrong():  # @req HA-71
    with pytest.raises(vol.Invalid, match="a sun has no part 'titles'"):
        parse_bindings(None, {"s.x": {"sun": "sun.sun", "part": "titles"}})
    with pytest.raises(vol.Invalid, match="a sun takes no options, not within_hours"):
        parse_bindings(None, {"s.x": {"sun": "sun.sun", "within_hours": 3}})
    with pytest.raises(vol.Invalid):
        parse_bindings(None, {"s.x": {"sun": "light.kitchen"}})


SUN = {"sun.sun": Entity("sun.sun", "Sun", attributes={"friendly_name": "Sun"})}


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
def test_the_suns_2x2_tile_is_an_arc_on_every_glass_and_holds_thirteen_numbers(glass):  # @req HA-71
    ctx = type(CTX)(CTX.entities | SUN, CTX.translations, CTX.temp_unit)
    screen = compile_spec({"tiles": [{"entity": "sun.sun", "size": "2x2"}]}, glass, ctx)
    _ok(screen)
    assert "sun_arc" in json.dumps(screen["document"])
    assert {b["part"] for b in screen["bindings"].values() if "sun" in b} == {"rise", "set", "length", "arc", "now"}
    values = sum(
        len(b["default"]) if isinstance(b["default"], list) else 1 for b in screen["bindings"].values() if "sun" in b
    )
    assert values == daylight.SLOTS + 4  # 16 values, about 130 bytes on the panel


def test_a_small_sun_tile_or_an_unticked_feature_stays_a_reading():  # @req HA-71
    ctx = type(CTX)(CTX.entities | SUN, CTX.translations, CTX.temp_unit)
    glass = displays.Display(480, 320, 165, nodes=200)
    for spec in ({"entity": "sun.sun", "size": "1x1"}, {"entity": "sun.sun", "size": "2x2", "features": []}):
        screen = compile_spec({"tiles": [spec]}, glass, ctx)
        assert "sun_arc" not in json.dumps(screen["document"]["root"])


def test_sun_golden():
    """The 3.5" 2x2 sun arc; UPDATE_GOLDEN=1 rewrites it after a deliberate change."""
    ctx = type(CTX)(CTX.entities | SUN, CTX.translations, CTX.temp_unit)
    screen = compile_spec(
        {"tiles": [{"entity": "sun.sun", "size": "2x2"}]}, displays.Display(480, 320, 165, nodes=200), ctx
    )
    got = {k: screen[k] for k in ("document", "bindings", "actions", "state")}
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    assert got == json.loads(GOLDEN.read_text())


def test_a_set_before_the_rise_in_astrals_day_still_has_a_length():  # @req HA-71
    # far east or west, astral's sunset of the date can precede its sunrise
    assert (
        daylight._length(datetime(2026, 6, 21, 22, 0, tzinfo=UTC), datetime(2026, 6, 21, 6, 0, tzinfo=UTC), True)
        == "8 h 00 min"
    )
