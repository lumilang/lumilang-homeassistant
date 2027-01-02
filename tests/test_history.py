"""The history card (display-fleet HA-49): hour means, the 2x2 tile on every glass, its scrub, and the binding."""

from __future__ import annotations

from datetime import datetime, timedelta
import json
import os
from pathlib import Path

import pytest
import voluptuous as vol

from custom_components.lumilang import display as displays, history as histories
from custom_components.lumilang.bindings import BindingSet, async_values, parse_bindings
from custom_components.lumilang.history import (
    DASH,
    FLOOR,
    HOURS,
    PARTS,
    means_from_states,
    means_from_stats,
    merged,
    parts,
    window,
)
from custom_components.lumilang.spec import SPEC_SCHEMA, compile_spec
from custom_components.lumilang.tiles import CHART_CLASSES

from .test_spec import CTX, _ok

GOLDEN = Path(__file__).parent / "golden" / "sensor.humidity.2x2.json"
NOW = datetime.fromisoformat("2026-10-06T14:20:00+00:00")
START, END = window(NOW)
DAY = [62, 63, 63, 64, 65, 66, 66, 64, 60, 56, 52, 49, 47, 46, 45, 46, 48, 51, 54, 56, 58, 59, 60, 61]


def _rows(means: list[float | None]) -> list[dict]:
    """Recorder statistics rows, as statistics_during_period answers: `start` a timestamp in seconds."""
    return [
        {"start": (START + timedelta(hours=k)).timestamp(), "mean": m} for k, m in enumerate(means) if m is not None
    ]


def _bars(p: dict) -> list[float]:
    return [*p["first"], *p["second"]]


def test_the_window_is_the_hour_running_now_and_the_23_before():
    assert datetime.fromisoformat("2026-10-05T15:00:00+00:00") == START
    assert timedelta(hours=24) == END - START


def test_24_hours_share_one_scale_and_read_their_hour():
    p = parts(means_from_stats(_rows(DAY), START), START, "%")
    bars = _bars(p)
    assert len(bars) == HOURS and len(p["first"]) == len(p["second"]) == HOURS // 2
    assert bars[DAY.index(66)] == 100 and bars[DAY.index(45)] == FLOOR  # the highest and the lowest hour
    assert bars[0] < bars[4]  # a higher hour's bar is taller
    assert p["since"] == "15:00" and p["read0"] == "15:00 · 62 %" and p["read23"] == "14:00 · 61 %"
    assert set(PARTS) == set(p)


def test_missing_hours_are_no_bar_and_a_dash():
    means = [*DAY[:5], None, None, *DAY[7:]]
    p = parts(means_from_stats(_rows(means), START), START, "%")
    assert _bars(p)[5] == _bars(p)[6] == 0 and p["read5"] == "20:00 · –" and DASH in p["read6"]
    none = parts([None] * HOURS, START)
    assert _bars(none) == [0] * HOURS and none["read3"].endswith(DASH)


def test_a_hot_outlier_stretches_the_scale_and_every_other_hour_stays_visible():
    means = [21.5] * HOURS
    means[9] = 48.0
    p = parts(means, START, "°C", ",")
    bars = _bars(p)
    assert bars[9] == 100 and all(b == FLOOR for k, b in enumerate(bars) if k != 9)
    assert p["read9"] == "00:00 · 48,0 °C" and p["read0"] == "15:00 · 21,5 °C"  # the language's decimal mark
    flat = parts([20.0] * HOURS, START)
    assert set(_bars(flat)) == {round((FLOOR + 100) / 2, 1)}  # one value all day: mid-height


def test_a_sensor_with_no_statistics_reads_time_weighted_hour_means_of_its_states():
    t0 = START.timestamp()
    points = [(t0 - 600, 10.0), (t0 + 1800, 20.0), (t0 + 3600, None), (t0 + 5400, 30.0)]
    means = means_from_states(points, START, NOW)
    assert means[0] == pytest.approx(15)  # half an hour of 10, half of 20
    assert means[1] == pytest.approx(30)  # unavailable holds nothing: the half hour of 30
    assert means[23] == pytest.approx(30)  # the hour running now, up to now
    stats = [None] * HOURS
    stats[0] = 12.0
    assert merged(stats, means)[:2] == [12.0, pytest.approx(30)]  # a statistics mean wins where there is one


@pytest.mark.parametrize(
    "glass",
    [
        displays.Display(480, 320, 165, nodes=200),
        displays.Display(800, 480, 133, nodes=200),
        displays.Display(320, 480, 165, nodes=200),
        displays.Display(466, 466, 326, "round", nodes=200),
        displays.Display(170, 320, 188),
    ],
)
def test_a_numeric_sensors_2x2_tile_is_a_history_card_on_every_glass(glass):
    screen = compile_spec({"tiles": [{"entity": "sensor.humidity", "size": "2x2"}]}, glass, CTX)
    _ok(screen)
    assert '"type": "history"' in json.dumps(screen["document"]["root"])
    b = screen["bindings"]
    assert all(b[f"t0.{p}"]["history"] == "sensor.humidity" and b[f"t0.{p}"]["part"] == p for p in histories.CARD)
    assert b["t0.read0"]["unit"] == "%" and screen["state"] == {"t0.hr": -1, "t0.scrub": 0}


def test_each_hour_names_the_next_so_a_line_can_join_them():
    p = parts(means_from_stats(_rows(DAY), START), START, "%")
    following = [*p["first_next"], *p["second_next"]]
    assert following[:-1] == _bars(p)[1:] and following[-1] == _bars(p)[-1]  # the newest hour runs to itself


GLASSES = [
    displays.Display(480, 480, 150, nodes=200),
    displays.Display(320, 240, 167),
    displays.Display(800, 480, 133, nodes=200),
]


@pytest.mark.parametrize("glass", GLASSES)
@pytest.mark.parametrize("chart", histories.CHARTS[1:])
def test_a_history_card_draws_its_hours_as_the_chart_asked_for(chart, glass):
    screen = compile_spec({"tiles": [{"entity": "sensor.humidity", "size": "2x2", "chart": chart}]}, glass, CTX)
    _ok(screen)
    doc, bound = screen["document"], screen["bindings"]
    assert f'"type": "history_{chart}' in json.dumps(doc["root"]) and CHART_CLASSES.keys() & doc["classes"].keys()
    asked = (*histories.CARD, *histories.CHART_PARTS.get(chart, ()))
    assert all(
        bound[f"t0.{part}"] | {"default": None} == {**bound["t0.since"], "part": part, "default": None}
        for part in asked
    )
    bars = compile_spec({"tiles": [{"entity": "sensor.humidity", "size": "2x2"}]}, glass, CTX)["document"]
    (card,) = [c for k, c in doc["components"].items() if k.startswith(f"history_{chart}")]  # its larger one too
    graph, (plain,) = _graph(card["root"]), bars["components"].values()
    assert graph["drag"] == _graph(plain["root"])["drag"]  # the same scrub
    assert "hr" not in json.dumps(graph["children"][1:-1])  # the chart reads no finger key: a scrub patches in place


def test_thin_bars_are_the_default_and_bring_no_chart_classes():
    screen = compile_spec(
        {"tiles": [{"entity": "sensor.humidity", "size": "2x2"}]}, displays.Display(480, 320, 165), CTX
    )
    assert '"type": "history"' in json.dumps(screen["document"]["root"])
    assert not CHART_CLASSES.keys() & screen["document"]["classes"].keys() and "t0.first_next" not in screen["bindings"]


def test_a_chart_the_card_does_not_draw_is_refused():
    with pytest.raises(vol.Invalid):
        SPEC_SCHEMA({"tiles": [{"entity": "sensor.humidity", "size": "2x2", "chart": "pie"}]})


def _graph(doc: dict) -> dict:
    found = []

    def walk(v):
        if isinstance(v, dict):
            if v.get("id") == "graph":
                found.append(v)
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(doc)
    return found[0]


def test_the_scrub_is_the_panels_alone_and_patches_in_place():
    """press, drag, release: the drag writes `hr` and `scrub` from touch-down and restores both, reporting nothing."""
    screen = compile_spec(
        {"tiles": [{"entity": "sensor.humidity", "size": "2x2"}]}, displays.Display(480, 320, 165), CTX
    )
    g = _graph(screen["document"]["components"]["history"]["root"])
    assert g["drag"] == {
        "x": {"set": "hr", "min": 0, "max": HOURS - 1, "step": 1},
        "start": "press",
        "pressed": "scrub",
        "release": "restore",
    }
    assert "on" not in g  # no on.drag*, nothing reaches Home Assistant
    card = screen["document"]["components"]["history"]
    assert "hr" not in json.dumps(_hiddens(card))  # a hidden flip would rebuild under the finger
    looks = [w for w in _whiles(card) if "hr" in json.dumps(w) or "scrub" in json.dumps(w)]
    assert looks and all(w["duration"] == 0 for w in looks)  # every look the finger drives snaps
    bars = g["children"][1]["children"]
    assert "hr" not in json.dumps(bars) and "scrub" not in json.dumps(bars)  # the bars read no finger key
    assert not any(k.endswith((".hr", ".scrub")) for k in screen["actions"])  # no verb answers the finger


def _hiddens(v) -> list:
    out = []
    if isinstance(v, dict):
        out += [v["hidden"]] if "hidden" in v else []
        for x in v.values():
            out += _hiddens(x)
    elif isinstance(v, list):
        for x in v:
            out += _hiddens(x)
    return out


def _whiles(v) -> list[dict]:
    out = []
    if isinstance(v, dict):
        out += v.get("while", []) if isinstance(v.get("while"), list) else []
        for x in v.values():
            out += _whiles(x)
    elif isinstance(v, list):
        for x in v:
            out += _whiles(x)
    return out


@pytest.mark.parametrize(
    "spec",
    [
        {"entity": "sensor.humidity", "size": "2x2", "features": []},
        {"entity": "sensor.humidity", "size": "2x1"},
        {"entity": "binary_sensor.window", "size": "2x2"},
    ],
)
def test_without_the_feature_or_a_number_no_history(spec):
    screen = compile_spec({"tiles": [spec]}, displays.Display(800, 480, 133, nodes=200), CTX)
    assert '"history"' not in json.dumps(screen["document"]["root"]) and "t0.first" not in screen["bindings"]


def test_history_golden():
    """The 3.5" 2x2 history card; UPDATE_GOLDEN=1 rewrites it after a deliberate change."""
    screen = compile_spec(
        {"tiles": [{"entity": "sensor.humidity", "size": "2x2"}]}, displays.Display(480, 320, 165, nodes=200), CTX
    )
    got = {k: screen[k] for k in ("document", "bindings", "actions", "state")}
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    assert got == json.loads(GOLDEN.read_text())


def _history_bindings(hass):
    raw = {f"h.{p}": {"history": "sensor.humidity", "part": p, "unit": "%"} for p in PARTS}
    return parse_bindings(hass, raw)


async def test_the_binding_reads_the_recorder_once_and_sends_every_part(hass, freezer, monkeypatch):
    await hass.config.async_set_time_zone("UTC")  # the hours read in HA's own zone
    freezer.move_to(NOW)
    hass.states.async_set("sensor.humidity", "61", {"unit_of_measurement": "%"})
    calls = []

    async def means(_hass, eid, start, end, now):
        calls.append((eid, start, end))
        return [float(v) for v in DAY]

    monkeypatch.setattr("custom_components.lumilang.bindings.async_hour_means", means)
    seen: list[dict] = []
    bs = BindingSet(hass, _history_bindings(hass), seen.append)
    first = bs.async_start()
    assert first["h.first"] == [0] * 12 and first["h.read3"] == ""  # the declared defaults, at once
    await hass.async_block_till_done()
    assert calls == [("sensor.humidity", START, END)]
    assert seen[-1]["h.read23"] == "14:00 · 61 %" and max(seen[-1]["h.first"]) == 100
    hass.states.async_set("sensor.humidity", "62", {"unit_of_measurement": "%"})
    await hass.async_block_till_done()
    assert len(calls) == 1  # the sensor's own update asks again at most every five minutes
    bs.async_stop()
    assert async_values(hass, _history_bindings(hass))["h.second"] == [0] * 12


async def test_no_recorder_keeps_dashes(hass, freezer):
    freezer.move_to(NOW)
    from custom_components.lumilang.bindings import async_hour_means

    assert await async_hour_means(hass, "sensor.humidity", START, END, NOW) == [None] * HOURS
    assert parts([None] * HOURS, START)["read0"] == "15:00 · –"
    assert histories.empty("first") == [0] * 12 and histories.empty("read0") == ""


async def test_a_failing_recorder_keeps_the_last_hours(hass, freezer, monkeypatch):
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(NOW)
    answers = [[float(v) for v in DAY], None]

    async def means(*_args):
        return answers.pop(0)

    monkeypatch.setattr("custom_components.lumilang.bindings.async_hour_means", means)
    seen: list[dict] = []
    bs = BindingSet(hass, _history_bindings(hass), seen.append)
    bs.async_start()
    await hass.async_block_till_done()
    good = dict(bs.values)
    await bs._fetch_history("sensor.humidity", bs.bindings)
    assert bs.values == good and len(seen) == 1  # nothing sent, nothing blanked
    bs.async_stop()


def test_a_history_binding_names_a_part_it_has():
    with pytest.raises(Exception, match="part"):
        parse_bindings(None, {"h.x": {"history": "sensor.humidity", "part": "days"}})


def test_low_high_range_and_change_are_read_off_the_same_means_as_the_bars():  # @req HA-68
    p = parts(means_from_stats(_rows(DAY), START), START, "%")
    assert (p["low"], p["high"], p["range"]) == ("45 %", "66 %", "45–66 %")
    assert p["change"] == "-1 %"  # 61 now against 62 a day ago
    warm = parts([20.0, 21.25, *[None] * 21, 23.0], START, "°C", ",")
    assert (warm["low"], warm["high"], warm["range"]) == ("20,0 °C", "23,0 °C", "20,0–23,0 °C")
    assert warm["change"] == "+3,0 °C"  # the newest hour that exists less the oldest, not a missing one
    assert parts([5.0, *[None] * 23], START, "W")["change"] == "0 W"  # one hour: no change


def test_a_change_that_rounds_to_nothing_has_no_sign():  # @req HA-68
    assert parts([20.04, *[None] * 22, 20.0], START, "°C")["change"] == "0 °C"
    assert parts([20.0, *[None] * 22, 20.04], START, "°C")["change"] == "0 °C"
    assert parts([20.0, *[None] * 22, 19.0], START)["change"] == "-1.0"  # no unit: no trailing space


def test_a_sensor_with_no_hour_reads_a_dash_in_every_statistic():  # @req HA-68
    p = parts([None] * HOURS, START, "°C")
    assert {p[k] for k in histories.STATS} == {DASH}
    assert all(histories.empty(k) == "" for k in histories.STATS)  # before the first fetch: blank
