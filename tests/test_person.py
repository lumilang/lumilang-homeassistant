"""The person binding (display-fleet HA-72): zone, distance and since as texts, and never a coordinate."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path

from homeassistant.util import dt as dt_util
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
import pytest
import voluptuous as vol

from custom_components.lumilang import display as displays, person
from custom_components.lumilang.bindings import BindingSet, parse_bindings
from custom_components.lumilang.spec import compile_spec
from custom_components.lumilang.tiles import TEXTS, Entity

from .test_spec import CTX, _ok

GOLDEN = Path(__file__).parent / "golden" / "person.anna.2x1.json"
NOW = datetime(2026, 10, 9, 12, 20, tzinfo=UTC)  # 14:20 in Berlin
ANNA = "person.anna"


@pytest.fixture(autouse=True)
def berlin():
    dt_util.set_default_time_zone(dt_util.get_time_zone("Europe/Berlin"))
    yield
    dt_util.set_default_time_zone(UTC)


@pytest.mark.parametrize(
    ("metres", "miles", "text"),
    [
        (40, False, "< 100 m"),
        (800, False, "800 m"),
        (4230, False, "4.2 km"),
        (38000, False, "38 km"),
        (4230, True, "2.6 mi"),
    ],
)
def test_a_distance_is_rounded_to_what_a_glance_needs(metres, miles, text):  # @req HA-72
    assert person.distance_text(metres, miles, ".") == text
    assert person.distance_text(4230, False, ",") == "4,2 km"


async def _at(hass, freezer, state, **attrs):
    await hass.config.async_set_time_zone("Europe/Berlin")
    hass.config.latitude, hass.config.longitude = 52.0, 13.0
    freezer.move_to(NOW)
    hass.states.async_set(ANNA, state, attrs)
    return person.parts(hass, hass.states.get(ANNA), {"home": "Home", "not_home": "Away"}, TEXTS)


async def test_away_reads_the_zone_the_distance_and_the_time_it_began(hass, freezer):  # @req HA-72
    got = await _at(hass, freezer, "not_home", latitude=52.0, longitude=13.06, gps_accuracy=12)
    assert got["zone"] == "Away" and got["since"] == "14:20" and got["distance"].endswith(" km")
    assert 3 < float(got["distance"].split()[0]) < 5
    assert "52" not in json.dumps(got) and "13.06" not in json.dumps(got)  # no coordinate, no accuracy


async def test_at_home_the_distance_is_blank_and_a_named_zone_is_kept(hass, freezer):  # @req HA-72
    got = await _at(hass, freezer, "home", latitude=52.0, longitude=13.0)
    assert got == {"zone": "Home", "distance": "", "since": "14:20"}
    assert (await _at(hass, freezer, "Work", latitude=52.1, longitude=13.0))["zone"] == "Work"


async def test_a_zone_changed_on_another_day_names_the_weekday(hass, freezer):  # @req HA-72
    await _at(hass, freezer, "home")
    freezer.tick(timedelta(days=1))
    hass.states.async_set(ANNA, "not_home")
    freezer.tick(timedelta(days=1))
    got = person.parts(hass, hass.states.get(ANNA), {}, TEXTS)
    assert got["since"] == "Sat 14:20" and got["distance"] == person.DASH  # no position: a dash, never a stale distance


@pytest.mark.parametrize("state", [None, "unavailable", "unknown"])
async def test_a_person_unknown_or_gone_reads_dashes(hass, freezer, state):  # @req HA-72
    await hass.config.async_set_time_zone("Europe/Berlin")
    if state:
        hass.states.async_set(ANNA, state)
    assert person.parts(hass, hass.states.get(ANNA), {}, TEXTS) == dict.fromkeys(person.PARTS, person.DASH)


async def test_an_undrawable_zone_name_is_a_dash_and_a_long_one_is_cut(hass, freezer):  # @req HA-72
    assert (await _at(hass, freezer, "\U0001f3e0"))["zone"] == person.DASH
    assert len((await _at(hass, freezer, "x" * 60))["zone"]) == person.CUT


async def test_imperial_homes_read_miles(hass, freezer):  # @req HA-72
    hass.config.units = US_CUSTOMARY_SYSTEM
    got = await _at(hass, freezer, "not_home", latitude=52.0, longitude=13.5)
    assert got["distance"].endswith(" mi")


async def test_the_binding_reads_and_keeps_when_nothing_changed(hass, freezer):  # @req HA-72
    await _at(hass, freezer, "home")
    seen = []
    spec = {f"p.{p}": {"person": ANNA, "part": p} for p in person.PARTS}
    bs = BindingSet(hass, parse_bindings(hass, spec), seen.append)
    assert bs.async_start()["p.zone"] == ""  # the default, at once
    await hass.async_block_till_done()
    assert bs.values["p.zone"] == "Home" and bs.values["p.since"] == "14:20"
    bs.async_stop()


def test_a_binding_says_in_plain_words_what_is_wrong():  # @req HA-72
    with pytest.raises(vol.Invalid, match="a person has no part 'titles'"):
        parse_bindings(None, {"p.x": {"person": ANNA, "part": "titles"}})
    with pytest.raises(vol.Invalid, match="a person takes no options, not count"):
        parse_bindings(None, {"p.x": {"person": ANNA, "count": 2}})
    with pytest.raises(vol.Invalid):
        parse_bindings(None, {"p.x": {"person": "light.kitchen"}})


PERSON = {ANNA: Entity(ANNA, "home", attributes={"friendly_name": "Anna", "latitude": 52.0, "longitude": 13.0})}


@pytest.mark.parametrize(
    "glass",
    [
        displays.Display(480, 320, 165, nodes=200),
        displays.Display(800, 480, 133, nodes=200),
        displays.Display(400, 300, 119, touch=False, color="bwr"),
    ],
)
def test_a_wide_person_tile_is_a_presence_on_a_wide_glass_and_never_binds_a_coordinate(glass):  # @req HA-72
    ctx = type(CTX)(CTX.entities | PERSON, CTX.translations, CTX.temp_unit)
    screen = compile_spec({"tiles": [{"entity": ANNA, "size": "2x1"}]}, glass, ctx)
    _ok(screen)
    flat = json.dumps(screen)
    assert "presence" in flat and "latitude" not in flat and "longitude" not in flat
    assert {b["part"] for b in screen["bindings"].values() if "person" in b} == {"distance", "since"}


def test_a_small_tile_a_one_column_glass_or_an_unticked_feature_stays_a_reading():  # @req HA-72
    ctx = type(CTX)(CTX.entities | PERSON, CTX.translations, CTX.temp_unit)
    for spec, glass in (
        ({"entity": ANNA}, displays.Display(480, 320, 165, nodes=200)),
        ({"entity": ANNA, "size": "2x1", "features": []}, displays.Display(480, 320, 165, nodes=200)),
        ({"entity": ANNA, "size": "2x1"}, displays.Display(320, 240, 167)),
        ({"entity": ANNA, "size": "2x1"}, displays.Display(466, 466, 326, "round", nodes=200)),
    ):
        screen = compile_spec({"tiles": [spec]}, glass, ctx)
        assert "presence" not in json.dumps(screen["document"]["root"])


def test_presence_golden():
    """The 3.5" 2x1 presence tile; UPDATE_GOLDEN=1 rewrites it after a deliberate change."""
    ctx = type(CTX)(CTX.entities | PERSON, CTX.translations, CTX.temp_unit)
    screen = compile_spec({"tiles": [{"entity": ANNA, "size": "2x1"}]}, displays.Display(480, 320, 165, nodes=200), ctx)
    got = {k: screen[k] for k in ("document", "bindings", "actions", "state")}
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    assert got == json.loads(GOLDEN.read_text())
