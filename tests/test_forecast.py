"""The weather week (display-fleet HA-44) and day (HA-66): the forecast's arrays, the 2x2 tile, and the binding."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import json
import os
from pathlib import Path

from homeassistant.components.weather import WeatherEntityFeature
from homeassistant.core import SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed
import voluptuous as vol

from custom_components.lumilang import display as displays
from custom_components.lumilang.bindings import (
    BindingSet,
    async_forecast_values,
    async_values,
    parse_bindings,
)
from custom_components.lumilang.forecast import (
    DASH,
    HOURLY_PARTS,
    HOURLY_SCALARS,
    PARTS,
    drawable,
    hourly_empty,
    hourly_parts,
    hourly_slice,
    parts,
)
from custom_components.lumilang.spec import compile_spec

from .test_spec import CTX, _ok

GOLDEN = Path(__file__).parent / "golden" / "weather.home.2x2.json"
TODAY = date(2026, 10, 5)  # a Monday
GLYPHS = {"sunny": "S", "rainy": "R", "cloudy": "C", "exceptional": "!"}


def _day(i: int, hi: float | None, lo: float | None, cond: str = "sunny") -> dict:
    f = {"datetime": f"{TODAY + timedelta(days=i)}T10:00:00+00:00", "condition": cond}
    f |= {"temperature": hi} if hi is not None else {}
    return f | ({"templow": lo} if lo is not None else {})


WEEK = [_day(i, h, lo) for i, (h, lo) in enumerate([(18, 9), (14, 8), (21, 11), (19, 10), (16, 7), (12, 3), (15, 6)])]


def _bars(p: dict, i: int) -> tuple[float, float]:
    """Day i's bar, top and bottom, in percent of its track."""
    return p["pos"][i] - p["size"][i] / 2, p["pos"][i] + p["size"][i] / 2


def test_seven_days_share_one_scale():
    p = parts(WEEK, 7, TODAY, glyphs=GLYPHS)
    assert p["days"] == ["Today", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    assert p["highs"][2] == "21°" and p["lows"][5] == "3°" and p["glyphs"][0] == "S"
    assert p["has"] == [2] * 7
    # The week's highest high is the top of every track, its lowest low the bottom.
    assert _bars(p, 2)[0] == pytest.approx(0, abs=0.01) and _bars(p, 5)[1] == pytest.approx(100, abs=0.01)
    for i in range(7):
        top, bottom = _bars(p, i)
        assert 0 <= top < bottom <= 100
    # A warmer day's bar sits higher than a colder one's.
    assert _bars(p, 2)[0] < _bars(p, 1)[0]


def test_missing_ends_fewer_days_and_none():
    fc = [_day(0, 18, 9), _day(1, 14, None, "rainy"), _day(2, None, 11, "cloudy"), _day(3, None, None, "hail")]
    p = parts(fc, 6, TODAY, glyphs=GLYPHS)
    assert (p["lows"][1], p["highs"][2]) == (DASH, DASH)
    assert p["size"][1] == p["size"][2] == 0 and p["has"][1:3] == [2, 2]  # a dot at the end it has
    assert p["pos"][1] == pytest.approx(_bars(p, 0)[0] + (18 - 14) * 100 / (18 - 9), abs=0.01)
    assert (p["highs"][3], p["lows"][3], p["has"][3]) == (DASH, DASH, 1)  # its sky, no bar
    assert p["glyphs"][3] == "!"  # a condition the map lacks: HA's `exceptional`
    assert p["days"][4:] == ["", ""] and p["has"][4:] == [0, 0]  # past the forecast: empty columns
    empty = parts(None, 5, TODAY)
    assert empty["has"] == [0] * 5 and empty["days"] == [""] * 5


def test_a_hot_outlier_stretches_the_scale_and_stays_in_it():
    fc = [_day(i, h, lo) for i, (h, lo) in enumerate([(14, 8), (15, 9), (13, 7), (41, 24), (15, 8), (14, 6), (16, 9)])]
    p = parts(fc, 7, TODAY)
    assert _bars(p, 3)[0] == pytest.approx(0, abs=0.01) and _bars(p, 5)[1] == pytest.approx(100, abs=0.01)
    for i in (0, 1, 2, 4, 5, 6):
        top, bottom = _bars(p, i)
        assert 50 < top < bottom <= 100 and p["size"][i] > 10  # squeezed low on the track, still a bar


def test_yesterday_is_skipped_a_swapped_pair_put_right_and_one_temperature_centred():
    fc = [_day(-1, 30, 20), _day(0, 5, 12), _day(1, float("nan"), 7)]
    p = parts(fc, 2, TODAY)
    assert p["days"] == ["Today", "Tue"] and (p["highs"][0], p["lows"][0]) == ("12°", "5°")
    assert p["highs"][1] == DASH
    flat = parts([_day(0, 10, 10)], 1, TODAY)
    assert flat["pos"] == [50] and flat["size"] == [0]
    assert parts([_day(0, -0.4, -2.5)], 1, TODAY)["highs"] == ["0°"]


@pytest.mark.parametrize(
    ("glass", "component", "days"),
    [
        (displays.Display(480, 320, 165, nodes=200), "week", 7),  # 3.5": three rows, the days below
        (displays.Display(480, 272, 165, nodes=200), "week_side", 6),  # 4.3" 480x272: two rows, the days beside
        (displays.Display(800, 480, 133, nodes=200), "week", 7),
        (displays.Display(320, 480, 165, nodes=200), "week", 6),  # portrait: three rows below
        (displays.Display(240, 240, 188, "round"), "week", 3),  # a focus face keeps it: nothing to press
        (displays.Display(170, 320, 188), "week", 2),  # narrow
        (displays.Display(400, 300, 119, touch=False), "week", 7),  # e-paper
    ],
)
def test_the_2x2_tile_holds_as_many_days_as_its_glass(glass, component, days):
    screen = compile_spec({"tiles": [{"entity": "weather.home", "size": "2x2"}]}, glass, CTX)
    _ok(screen)
    node = json.dumps(screen["document"]["root"])
    assert f'"type": "{component}"' in node and f'"shown": {days}' in node
    b = screen["bindings"]
    assert {k for k in b if k.startswith("t0.")} >= {f"t0.{p}" for p in PARTS}
    assert all(
        (b[f"t0.{p}"]["forecast"], b[f"t0.{p}"]["days"], b[f"t0.{p}"]["part"]) == ("weather.home", days, p)
        for p in PARTS
    )
    assert b["t0.days"]["names"][:2] == ["Today", "Mon"] and b["t0.glyphs"]["map"]["sunny"]


@pytest.mark.parametrize(
    ("glass", "days"),
    [
        (displays.Display(400, 300, 119, touch=False), 7),  # 4.2" e-paper: the days across the whole width
        (displays.Display(800, 480, 133, nodes=200), 7),
        (displays.Display(480, 320, 165, nodes=200), 7),
        (displays.Display(466, 466, 326, "round", nodes=200), 6),  # 25 mm of column: wide enough for the page
    ],
)
def test_a_focus_page_makes_the_weather_the_whole_glass(glass, days):  # @req HA-44
    screen = compile_spec({"layout": "focus", "tiles": [{"entity": "weather.home", "size": "2x2"}]}, glass, CTX)
    _ok(screen)
    root = screen["document"]["root"]
    node = json.dumps(root)
    # No week component: the page's own column, its temperature in the display face, its days named by the tile's keys.
    assert '"type": "week' not in node and '"font": "display"' in node and f'"{{i >= {days}}}"' in node
    assert '"$": "t0.days"' in node and '"{has == 0}"' in node and '"{t0.detail}"' in node and '"shown"' not in node
    b = screen["bindings"]
    assert {b[f"t0.{p}"]["days"] for p in PARTS} == {days} and "humidity" in b["t0.detail"]["template"]
    assert b["t0.detail"]["default"] == ""
    # The number in the display face, its unit beside it in `big`: the display face draws digits, not "°C".
    assert "t0.txt" not in b and "t0.now" in b and "t0.unit" in b and '"text": "{t0.unit}"' in node


@pytest.mark.parametrize(
    ("spec", "glass"),
    [
        ({"entity": "weather.home", "size": "2x2", "features": []}, displays.Display(800, 480, 133, nodes=200)),
        ({"entity": "weather.home", "size": "2x1"}, displays.Display(800, 480, 133, nodes=200)),
        ({"entity": "weather.home", "size": "2x2"}, displays.Display(320, 240, 167)),  # no glass row for three rows
    ],
)
def test_without_the_forecast_or_its_room_the_weather_now_alone(spec, glass):
    screen = compile_spec({"tiles": [spec]}, glass, CTX)
    assert '"week' not in json.dumps(screen["document"]["root"]) and "t0.days" not in screen["bindings"]


def test_week_golden():
    """The 3.5" 2x2 week; UPDATE_GOLDEN=1 rewrites it after a deliberate change."""
    screen = compile_spec({"tiles": [{"entity": "weather.home", "size": "2x2"}]}, CTX_GLASS, CTX)
    got = {k: screen[k] for k in ("document", "bindings", "actions", "state")}
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    assert got == json.loads(GOLDEN.read_text())


CTX_GLASS = displays.Display(480, 320, 165, nodes=200)


def _service(hass, answer):
    calls = []

    async def get_forecasts(call):
        calls.append(dict(call.data))
        if isinstance(answer, Exception):
            raise answer
        return {call.data["entity_id"]: {"forecast": answer}}

    hass.services.async_register("weather", "get_forecasts", get_forecasts, supports_response=SupportsResponse.ONLY)
    return calls


def _week_bindings(hass, days=3):
    spec = {"forecast": "weather.home", "days": days}
    raw = {f"w.{p}": {**spec, "part": p} for p in PARTS} | {"w.now": "weather.home"}
    raw["w.glyphs"]["map"] = GLYPHS
    return parse_bindings(hass, raw)


async def test_the_binding_asks_the_service_once_and_sends_every_part(hass, freezer):
    freezer.move_to("2026-10-05 08:00:00+00:00")
    hass.states.async_set("weather.home", "sunny", {"temperature": 14})
    calls = _service(hass, WEEK)
    seen: list[dict] = []
    bs = BindingSet(hass, _week_bindings(hass), seen.append)
    first = bs.async_start()
    assert first["w.days"] == ["", "", ""] and first["w.has"] == [0, 0, 0]  # the declared defaults, at once
    await hass.async_block_till_done()
    assert calls == [{"entity_id": "weather.home", "type": "daily"}]
    assert seen[-1]["w.days"] == ["Today", "Tue", "Wed"] and seen[-1]["w.glyphs"] == ["S"] * 3
    assert bs.values["w.highs"] == ["18°", "14°", "21°"]
    # The entity's own update asks again, at most every five minutes.
    hass.states.async_set("weather.home", "rainy", {"temperature": 13})
    await hass.async_block_till_done()
    assert len(calls) == 1
    bs.async_stop()


async def test_no_service_or_a_refusal_keeps_the_defaults(hass):
    bs = BindingSet(hass, _week_bindings(hass), lambda _d: pytest.fail("nothing changed"))
    bs.async_start()
    await hass.async_block_till_done()
    assert bs.values["w.has"] == [0, 0, 0]
    bs.async_stop()
    assert async_values(hass, _week_bindings(hass, 2))["w.days"] == ["", ""]


async def test_the_editors_preview_asks_once_and_waits(hass, freezer):
    freezer.move_to("2026-10-05 08:00:00+00:00")
    calls = _service(hass, [*WEEK[:1], {"datetime": "2026-13-40", "temperature": 3}])
    got = await async_forecast_values(hass, _week_bindings(hass, 2))
    assert len(calls) == 1 and got["w.days"] == ["Today", ""] and got["w.highs"] == ["18°", "3°"]
    assert "w.now" not in got


# --- the day (HA-66): the next 24 hours, hour by hour ---------------------------------------------------------------

BERLIN = "Europe/Berlin"
NOW = datetime(2026, 10, 5, 14, 20, tzinfo=UTC)  # 16:20 in Berlin (UTC+2): the hour running is 16:00


@pytest.fixture
def berlin():
    old = dt_util.DEFAULT_TIME_ZONE
    dt_util.set_default_time_zone(dt_util.get_time_zone(BERLIN))
    yield
    dt_util.set_default_time_zone(old)


def _hour(k: int, temp=None, rain=None, prob=None, **extra) -> dict:
    """The provider's entry k hours after the hour running (14:00 UTC)."""
    at = datetime(2026, 10, 5, 14, tzinfo=UTC) + timedelta(hours=k)
    f = {"datetime": at.isoformat(), "condition": "cloudy"} | extra
    f |= {"temperature": temp} if temp is not None else {}
    f |= {"precipitation": rain} if rain is not None else {}
    return f | ({"precipitation_probability": prob} if prob is not None else {})


def _day24(temps, rain=None, prob=None) -> list[dict]:
    return [_hour(k, t, (rain or {}).get(k), (prob or {}).get(k)) for k, t in enumerate(temps)]


def test_a_day_of_temperature_on_one_scale_with_three_hour_ticks(berlin):
    temps = [10 + (k % 12) for k in range(24)]  # 10..21, twice
    p = hourly_parts(_day24(temps), NOW)
    assert all(len(p[k]) == 24 for k in HOURLY_PARTS if k not in HOURLY_SCALARS)
    assert (p["top"], p["bottom"]) == ("21°", "10°") and p["has"] == [1] * 24
    assert p["jump"][0] == 0 and p["jump"][1] == pytest.approx(p["pos"][0] - p["pos"][1], abs=0.01)
    assert p["jump"][1] > 0 and p["jump"][12] == -100  # a rise is positive; 21 to 10 falls the whole track
    assert p["pos"][11] == 0 and p["pos"][0] == 100 and p["pos"][5] == pytest.approx(54.55, abs=0.01)
    # 16:00 is the first hour: the next multiples of 3 are 18, 21, 00, 03 ...
    assert p["ticks"][:8] == ["", "", "18", "", "", "21", "", ""] and p["ticks"][8] == "00"
    assert p["ticks"].count("") == 16 and p["rain"] == [0] * 24 and p["total"] == ""
    # Two halves of the day are cut from the same arrays, so they share the scale.
    assert hourly_slice("pos", p, 12, 12) == p["pos"][12:] and hourly_slice("top", p, 12, 12) == "21°"


def test_rain_is_a_bar_per_hour_solid_when_likely_and_an_outline_when_only_a_chance(berlin):
    rain = {0: 0.2, 1: 1.0, 2: 2.5, 3: 5.0, 4: 0.0, 5: 3.0, 6: 0.4}
    prob = {0: 90, 1: 49, 2: 50, 3: 100, 4: 40, 5: 10}
    p = hourly_parts(_day24([12] * 8, rain, prob), NOW)
    # An amount against 5 mm a full track, never under the floor so a drizzle shows.
    assert p["rain"][:7] == [16, 20, 50, 100, 16, 60, 16]
    # Solid from 50 %, an outline below it; a dry hour with a 40 % chance is a short outline; no chance stated: solid.
    assert p["wet"][:7] == [2, 1, 2, 2, 1, 1, 2] and p["wet"][7] == 0 and p["rain"][7] == 0
    assert p["total"] == "12.1 mm" and p["chance"] == "100 %"


def test_a_thunderstorm_stretches_the_rain_scale_and_the_decimal_follows_the_binding(berlin):
    p = hourly_parts(_day24([20] * 4, {0: 25.0, 1: 5.0, 2: 0.5}), NOW, "mm", ",")
    assert p["rain"][:4] == [100, 20, 16, 0] and p["total"] == "30,5 mm"


def test_inches_are_scaled_as_millimetres_and_named_as_inches(berlin):
    p = hourly_parts(_day24([8] * 2, {0: 0.2, 1: 0.1}), NOW, "in")
    assert p["rain"][:2] == [100, 50] and p["total"] == "0.3 in"  # 0.2 in is 5.08 mm, the new full track


@pytest.mark.parametrize(
    ("rain", "scale", "mark"),
    [
        ({}, "5 mm/h", 20.0),  # a dry day
        ({2: 0.1, 3: 0.3, 14: 0.2}, "5 mm/h", 20.0),  # a drizzle is under the floor of the scale
        ({0: 1.2, 1: 3.4, 2: 6.8, 3: 8.2, 4: 5.1}, "8.2 mm/h", 12.2),  # heavy: the peak is the full scale
        ({3: 4.0, 4: 22.0, 5: 11.0}, "22 mm/h", 4.55),  # a storm: the mark falls under the document's hide threshold
    ],
    ids=["dry", "drizzle", "heavy", "storm"],
)
def test_the_rain_scale_is_named_and_a_millimetre_marked(berlin, rain, scale, mark):  # @req HA-66
    p = hourly_parts(_day24([12] * 24, rain), NOW)
    assert (p["scale"], p["mark"]) == (scale, mark) and hourly_slice("mark", p, 12, 12) == mark
    assert hourly_parts(_day24([12] * 24, rain), NOW, "mm", ",")["scale"] == scale.replace(".", ",")


def test_the_scale_is_named_in_the_entitys_unit_and_blank_without_a_forecast(berlin):
    p = hourly_parts(_day24([8] * 2, {0: 0.2, 1: 0.1}), NOW, "in")
    assert (p["scale"], p["mark"]) == ("0.2 in/h", 19.69)  # 5.08 mm fills the track, 1 mm is a fifth of it
    assert hourly_parts(_day24([8], {0: 0.5}), NOW, "in")["scale"] == "0.5 in/h"
    assert hourly_parts(None, NOW)["scale"] == "5 mm/h"
    assert (hourly_empty("scale", 24), hourly_empty("mark", 24)) == ("", 0)


def test_negative_flat_and_missing_values(berlin):
    p = hourly_parts(_day24([-3.4, -7.6, None, -3.4]), NOW)
    assert (p["top"], p["bottom"]) == ("-3°", "-8°") and p["has"][:4] == [1, 1, 0, 1]
    assert p["pos"][2] == 50 and p["pos"][0] == 0 and p["pos"][1] == 100
    assert p["jump"][:4] == [0, -100, 0, 0]  # a gap joins nothing, either side of it
    flat = hourly_parts(_day24([5, 5, 5]), NOW)
    assert flat["pos"][:3] == [50, 50, 50] and (flat["top"], flat["bottom"]) == ("5°", "5°")


def test_fewer_hours_the_providers_past_and_junk_leave_blanks(berlin):
    fc = [
        _hour(-2, 99, 9.0, 99),  # the provider's past
        _hour(0, 12, 0.3),
        {"datetime": "never", "temperature": 50},
        {"temperature": 50},
        "junk",
        _hour(2, float("nan"), -1.0, 130),  # no number it can use
        _hour(3, 14),
        _hour(24, 30),  # beyond the 24 hours
    ]
    p = hourly_parts(fc, NOW)
    assert p["has"][:5] == [1, 0, 0, 1, 0] and p["has"][5:] == [0] * 19
    assert p["ticks"][2] == "" and p["ticks"][3] == "" and p["ticks"][5] == ""  # data, but no multiple of 3
    assert p["ticks"][11] == "" and p["rain"][2] == 0 and p["total"] == "0.3 mm"  # 18:00 has no data: no tick
    for none in (None, [], "no", {}):
        e = hourly_parts(none, NOW)
        assert e["has"] == [0] * 24 and e["ticks"] == [""] * 24 and e["top"] == e["total"] == e["chance"] == ""


def test_the_tick_hours_follow_the_clock_across_the_night_the_clocks_go_back(berlin):
    now = datetime(2026, 10, 24, 19, 5, tzinfo=UTC)  # 21:05 summer time; 03:00 summer time is 02:00 again
    start = now.replace(minute=0)
    fc = [{"datetime": (start + timedelta(hours=k)).isoformat(), "temperature": k} for k in range(24)]
    ticks = hourly_parts(fc, now)["ticks"]
    assert [(k, t) for k, t in enumerate(ticks) if t][:4] == [(0, "21"), (3, "00"), (7, "03"), (10, "06")]
    assert ticks[5] == ticks[6] == ""  # 02:00 twice


def _hourly_service(hass, answers, calls=None):
    """weather.get_forecasts answering by `type`; a type with no answer is refused as an entity that lacks it."""
    calls = [] if calls is None else calls

    async def get_forecasts(call):
        calls.append(dict(call.data))
        if (answer := answers.get(call.data["type"])) is None:
            raise ServiceValidationError("not supported")
        return {call.data["entity_id"]: {"forecast": answer}}

    hass.services.async_register("weather", "get_forecasts", get_forecasts, supports_response=SupportsResponse.ONLY)
    return calls


def _day_bindings(hass, parts_=("pos", "rain", "wet", "ticks", "top", "total"), hours=12, offset=0, **extra):
    raw = {
        f"d.{p}": {"forecast": "weather.home", "type": "hourly", "part": p, "hours": hours, "offset": offset, **extra}
        for p in parts_
    }
    return parse_bindings(hass, raw)


HOURLY = WeatherEntityFeature.FORECAST_HOURLY
DAILY = WeatherEntityFeature.FORECAST_DAILY


async def test_the_hourly_binding_asks_for_hourly_only_and_sends_both_halves(hass, freezer):
    await hass.config.async_set_time_zone(BERLIN)
    freezer.move_to("2026-10-05 14:20:00+00:00")
    hass.states.async_set(
        "weather.home", "rainy", {"temperature": 14, "supported_features": HOURLY | DAILY, "precipitation_unit": "mm"}
    )
    calls = _hourly_service(hass, {"hourly": _day24([10 + k for k in range(24)], {0: 1.5, 14: 0.5}, {0: 80})})
    first, second = (_day_bindings(hass, offset=o) for o in (0, 12))
    for b in second:
        b.key = b.key.replace("d.", "e.")
    seen: list[dict] = []
    bs = BindingSet(hass, first + second, seen.append)
    assert bs.async_start()["d.rain"] == [0] * 12 and bs.values["d.top"] == ""  # the declared defaults, at once
    await hass.async_block_till_done()
    assert calls == [{"entity_id": "weather.home", "type": "hourly"}]
    v = bs.values
    assert v["d.pos"][0] == 100 and v["e.pos"][11] == 0 and v["d.top"] == v["e.top"] == "33°"
    assert v["d.rain"][0] == 30 and v["e.rain"][2] == 16 and v["d.wet"][0] == 2 and v["e.wet"][2] == 2
    assert v["d.total"] == "2 mm" and v["d.ticks"][2] == "18" and v["e.ticks"][0] == ""
    assert seen[-1]["d.pos"] == v["d.pos"]
    bs.async_stop()


async def test_hourly_is_refreshed_as_each_hour_begins_and_daily_is_left_alone(hass, freezer):
    await hass.config.async_set_time_zone(BERLIN)
    freezer.move_to("2026-10-05 14:40:00+00:00")
    hass.states.async_set("weather.home", "sunny", {"supported_features": HOURLY | DAILY})
    calls = _hourly_service(hass, {"hourly": _day24([10] * 24), "daily": WEEK})
    bs = BindingSet(hass, _day_bindings(hass, ("pos",)), lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    assert [c["type"] for c in calls] == ["hourly"]
    freezer.move_to("2026-10-05 15:00:04+00:00")  # 17:00 in Berlin
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert [c["type"] for c in calls] == ["hourly", "hourly"]
    bs.async_stop()


async def test_an_entity_without_hourly_support_is_not_asked_and_stays_blank(hass, freezer):
    freezer.move_to("2026-10-05 14:20:00+00:00")
    hass.states.async_set("weather.home", "sunny", {"supported_features": DAILY})
    calls = _hourly_service(hass, {"hourly": _day24([10] * 24)})
    bs = BindingSet(hass, _day_bindings(hass, ("pos", "has", "total")), lambda _d: pytest.fail("nothing changed"))
    bs.async_start()
    await hass.async_block_till_done()
    assert calls == [] and bs.values["d.pos"] == [50] * 12 and bs.values["d.total"] == ""
    bs.async_stop()


async def test_a_refusal_or_fewer_hours_blank_the_rest_and_a_mixed_set_asks_each_once(hass, freezer):
    await hass.config.async_set_time_zone(BERLIN)
    freezer.move_to("2026-10-05 14:20:00+00:00")
    hass.states.async_set("weather.home", "sunny", {"supported_features": HOURLY | DAILY})  # lies about hourly
    calls = _hourly_service(hass, {"daily": WEEK})
    raw = {"w.highs": {"forecast": "weather.home", "days": 3, "part": "highs"}}
    mixed = parse_bindings(hass, raw) + _day_bindings(hass, ("has",))
    bs = BindingSet(hass, mixed, lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    assert sorted(c["type"] for c in calls) == ["daily", "hourly"]
    assert bs.values["w.highs"] == ["18°", "14°", "21°"] and bs.values["d.has"] == [0] * 12
    bs.async_stop()
    calls.clear()
    hass.services.async_remove("weather", "get_forecasts")
    _hourly_service(hass, {"hourly": _day24([1, 2, 3])}, calls)
    got = await async_forecast_values(hass, _day_bindings(hass, ("has", "ticks")))
    assert got["d.has"] == [1, 1, 1] + [0] * 9 and got["d.ticks"][2] == "18"


def test_the_schema_refuses_what_an_hourly_binding_cannot_mean(hass):
    ok = {"forecast": "weather.home", "type": "hourly", "part": "pos"}
    (b,) = parse_bindings(hass, {"x": ok})
    assert (b.kind, b.hours, b.offset, b.default) == ("hourly", 24, 0, [50] * 24)
    assert parse_bindings(hass, {"x": ok | {"part": "total"}})[0].default == ""
    for bad in (
        ok | {"part": "highs"},  # a daily part
        ok | {"days": 3},
        ok | {"hours": 12, "offset": 13},
        ok | {"hours": 25},
        ok | {"offset": 24},
        {"forecast": "weather.home", "part": "ticks"},  # an hourly part on a daily binding
        {"forecast": "weather.home", "part": "highs", "hours": 3},
        {"forecast": "weather.home", "type": "weekly"},
    ):
        with pytest.raises(vol.Invalid):
            parse_bindings(hass, {"x": bad})


# --- the house's language (HA-66): HA's words where it has them, ours where it has not -------------------------------


def test_the_faces_draw_latin_one_and_a_little_punctuation_only():
    assert all(
        drawable(w) for w in ("Regnerisch", "Gewitter, regnerisch", "Ensoleillé", "Orage / Pluie", "Nächste", "€…")
    )
    assert not any(drawable(w) for w in ("Дождь", "雨", "Deštivo", "Yağmurlu", "Ő", "α"))


async def _words(hass, language, **spec):
    hass.config.language = language
    await async_get_translations(hass, language, "entity_component", ["weather"])
    await async_get_translations(hass, "en", "entity_component", ["weather"])
    got = {}
    for state in ("rainy", "pouring", "lightning-rainy", "sunny"):
        hass.states.async_set("weather.home", state)
        (b,) = parse_bindings(hass, {"w": {"entity_id": "weather.home", "as": "string", "translate": True} | spec})
        bs = BindingSet(hass, [b], lambda _d: None)
        got[state] = bs.async_start()["w"]
        bs.async_stop()
    return got


@pytest.mark.parametrize(
    ("language", "rainy", "pouring"),
    [
        ("en", "Rainy", "Pouring"),
        ("de", "Regnerisch", "Strömender Regen"),
        ("fr", "Pluvieux", "Averses"),
        ("it", "Piovoso", "Rovescio"),
    ],
)
async def test_the_condition_in_home_assistants_own_words(hass, language, rainy, pouring):
    got = await _words(hass, language)
    assert (got["rainy"], got["pouring"]) == (rainy, pouring)


async def test_a_word_in_letters_the_panel_lacks_is_english_and_a_map_wins(hass):
    ru = await _words(hass, "ru")
    assert ru == {"rainy": "Rainy", "pouring": "Pouring", "lightning-rainy": "Lightning, rainy", "sunny": "Sunny"}
    cs = await _words(hass, "cs")  # Czech: "Deštivo" has a š the faces lack, "Slunečno" a č
    assert cs["rainy"] == "Rainy" and cs["sunny"] == "Sunny" and all(drawable(v) for v in cs.values())
    de = await _words(hass, "de", map={"rainy": "Regen"})
    assert (de["rainy"], de["sunny"]) == ("Regen", "Sonnig")


@pytest.mark.parametrize(
    ("language", "days", "title", "total"),
    [
        ("en", ["Today", "Tue", "Wed"], "Next 24 hours", "2 mm"),
        ("de", ["Heute", "Di", "Mi"], "Nächste 24 Stunden", "2 mm"),
        ("fr", ["Today", "Tue", "Wed"], "Next 24 hours", "2 mm"),  # no French catalogue yet: English, as HA falls back
    ],
)
async def test_days_the_title_and_the_decimal_follow_the_language(hass, freezer, language, days, title, total):
    await hass.config.async_set_time_zone(BERLIN)
    hass.config.language = language
    freezer.move_to("2026-10-05 14:20:00+00:00")
    hass.states.async_set("weather.home", "sunny", {"supported_features": HOURLY | DAILY})
    _hourly_service(hass, {"daily": WEEK, "hourly": _day24([10] * 24, {0: 1.5, 1: 0.5})})
    week = parse_bindings(hass, {"w.days": {"forecast": "weather.home", "days": 3, "part": "days"}})
    day = _day_bindings(hass, ("title", "total"))
    bs = BindingSet(hass, week + day, lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    bs.async_stop()
    assert bs.values["w.days"] == days and bs.values["d.title"] == title
    assert bs.values["d.total"] == total.replace(".", "," if language == "de" else ".")
