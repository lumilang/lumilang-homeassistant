"""A tile can take a whole page (HA-46), and a bedside page shows the panel's own time over round keys (HA-47)."""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path
import re

import pytest

from custom_components.lumilang import display as displays
from custom_components.lumilang.spec import (
    CLOCK,
    CLOCK_DIGITS,
    CLOCK_GLOBALS,
    HOURS,
    KEY_MM,
    MINUTES,
    Grid,
    compile_spec,
    pick,
)
from custom_components.lumilang.tiles import ROUNDS
from custom_components.lumilang.values import check

from . import lumiexpr
from .test_spec import CTX, _ok

PORTRAIT = displays.Display(320, 480, 165, nodes=200)
GLASSES = {**{b["id"]: displays.BOARDS[b["id"]] for b in displays.catalogue()}, "portrait": PORTRAIT}
TOUCH = [b for b, d in GLASSES.items() if d.touch]
WIDE = ["dlc35010r", "esp32_8048s070c", "esp32_2432s024", "portrait"]  # wider than a round face
BEDROOM = ["light.kitchen", "lock.front", "alarm_control_panel.home"]


def _alone(tile, board: str, **spec) -> tuple[dict, dict]:
    """A focus page of one tile on `board`: the screen and the tile's node."""
    screen = compile_spec({"layout": "focus", "tiles": [tile], **spec}, GLASSES[board], CTX)
    _ok(screen)
    return screen, next(n for n in _walk(screen["document"]["root"]) if n.get("id") == "t0")


def _walk(node):
    if isinstance(node, dict):
        yield node
        for kid in node.get("children") or []:
            yield from _walk(kid)


@pytest.mark.parametrize("board", TOUCH)
@pytest.mark.parametrize(
    "tile",
    [
        {"entity": "light.kitchen", "size": "2x1"},
        *("switch.coffee", "input_boolean.guests", "scene.evening", "script.good_night", "button.doorbell_test"),
    ],
)
def test_a_switch_on_a_focus_page_is_one_key_the_size_of_the_glass(board, tile):  # @req HA-46
    screen, node = _alone(tile, board)
    root = screen["document"]["components"][node["type"]]["root"]
    # As wide as the glass's inset, as tall as the room between the header's and the dots' bands (a round face's
    # inscribed square, four pixels short each way).
    tall = "fill" if GLASSES[board].shape != "round" else node["height"]
    assert node["width"].endswith("mm") and node["height"] == tall and node["type"] in ("tile", "action")
    assert root["on"]["tap"] == "tap" and screen["actions"]["t0.tap"]  # anywhere on it, its own tap
    assert screen["placed"] == [[{"index": 0, "span": 1, "rows": 1, "size": "2x1" if "size" in tile else "1x1"}]]


@pytest.mark.parametrize("board", WIDE)
def test_a_thermostat_page_shows_the_room_temperature_large_over_its_modes(board):  # @req HA-46
    screen, node = _alone("climate.living", board)
    labels = next(k for k in node["children"] if k.get("id") == "t0_now")["children"]
    assert labels[0] == {"type": "label", "style": {"font": "display", "color": "fg"}, "text": "{t0.now}"}
    assert "current_temperature" in screen["bindings"]["t0.now"]["template"]
    last = node["children"][-1]
    if last.get("id") == "t0_mode":  # three keys of MODE_KEY_MM do not fit this glass: one key opens the sheet
        assert last["on"]["tap"] == {"set": {"t0.sheet": 1}} and GLASSES[board].w / GLASSES[board].dpi * 25.4 < 55
        return
    keys = last["children"]
    for i, (key, mode) in enumerate(zip(keys, ["off", "heat", "auto"], strict=True)):
        assert key["checked"] == check("t0.sel", "==", i)
        assert screen["actions"][key["on"]["tap"]][0]["data"] == {"hvac_mode": mode}
    tap = next(k for k in node["children"] if k.get("id") == "t0_now")["on"]["tap"]
    sheet = json.dumps(screen["document"]["layers"])
    assert tap == {"set": {"t0.sheet": 1}} and '"t0s_up"' in sheet and '"t0s_dn"' in sheet


@pytest.mark.parametrize("board", TOUCH)
def test_six_modes_that_do_not_fit_are_one_key_that_opens_the_sheet(board):  # @req HA-46
    living = CTX.entities["climate.living"]
    modes = ["off", "heat", "cool", "heat_cool", "dry", "fan_only"]
    six = replace(living, attributes={**living.attributes, "hvac_modes": modes})
    ctx = replace(CTX, entities={**CTX.entities, "climate.living": six})
    screen = compile_spec({"layout": "focus", "tiles": ["climate.living"]}, GLASSES[board], ctx)
    _ok(screen)
    nodes = list(_walk_all(screen["document"]))
    rows = [n for n in nodes if any(k.get("id") == "t0_m0" for k in n.get("children") or [])]
    key = next((n for n in nodes if n.get("id") == "t0_mode"), None)
    assert not any(row.get("scroll") for row in rows)  # a sideways scroller cut its last key
    if key:  # one key: the mode in HA's words, a tap opening the sheet whose keys set it
        assert not rows and key["text"] == "{t0.mode}" and key["on"]["tap"] == {"set": {"t0.sheet": 1}}
        mode = screen["bindings"]["t0.mode"]
        assert (mode["entity_id"], mode["as"], mode["map"]["unavailable"]) == (
            "climate.living",
            "string",
            "Unavailable",
        )
        assert screen["actions"]["t0.o5"][0]["data"] == {"hvac_mode": "fan_only"}
    else:  # a key per mode in one row, or the smallest round face's plain thermostat
        assert rows or any(n.get("type") == "thermostat_more" for n in nodes)


def _walk_all(value):
    if isinstance(value, dict):
        yield value
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from _walk_all(item)


def test_a_round_face_keeps_its_thermostat_and_any_other_tile_fills_the_page_as_its_card():  # @req HA-46
    assert _alone("climate.living", "gc9a01")[1]["type"] == "thermostat_more"
    _, node = _alone("media_player.speaker", "esp32_8048s070c")
    assert node["type"] == "media_tall" and node["height"] == "fill"


def _bedside(board: str, tiles: list, page: int = 0, **spec) -> dict:
    screen = compile_spec({"layout": "bedside", "tiles": tiles, **spec}, GLASSES[board], CTX, page=page)
    _ok(screen)
    return screen


def _walk(v):
    if isinstance(v, dict):
        yield v
        v = list(v.values())
    if isinstance(v, list):
        for x in v:
            yield from _walk(x)


@pytest.mark.parametrize("board", GLASSES)
def test_a_bedside_page_shows_the_panels_own_time_over_its_keys(board):  # @req HA-47
    screen = _bedside(board, BEDROOM, theme="panel")
    doc = screen["document"]
    assert doc["globals"] == CLOCK_GLOBALS and pick("bedside", Grid.for_display(GLASSES[board]), GLASSES[board])[0]
    clocks = [n for n in _walk(doc["root"]) if n.get("type") == "shapes"]
    assert clocks and all(c["children"] in (CLOCK["children"], HOURS["children"], MINUTES["children"]) for c in clocks)
    # The time is the panel's: Home Assistant binds no time value and renders no template that reads it.
    assert not any("now()" in json.dumps(b) or k.startswith("g.") for k, b in screen["bindings"].items())
    keys = screen["placed"][0]
    assert len(keys) == (2 if GLASSES[board].shape == "round" else 3)
    assert float(doc["classes"]["round_key"]["width"].removesuffix("mm")) >= KEY_MM[0]
    ids = {n.get("id") for n in _walk(doc)}
    assert not ids & {"prev", "next", "dots"} and not re.search(r'"#[0-9a-fA-F]{6}"', json.dumps(doc["root"]))
    for n in _walk(doc):  # every expression within what the panel compiles
        for v in n.values():
            if isinstance(v, str) and v[:1] == "{" and v[-1:] == "}" and "'" not in v and v.count("{") == 1:
                assert lumiexpr.compiles(lumiexpr.parse(v[1:-1])), v


# A seven-segment display's digits, written out apart from the compiler's table so that a wrong one is caught.
SEVEN = {"abcdef": "0", "bc": "1", "abdeg": "2", "abcdg": "3", "bcfg": "4", "acdfg": "5", "acdefg": "6", "abc": "7"}
SEVEN |= {"abcdefg": "8", "abcdfg": "9", "g": "-"}


def _read(groups: list[dict], hour: int, minute: int, valid: int) -> str:
    """What the clock's lit segments read at this time."""
    env = {"g.time.hour": hour, "g.time.minute": minute, "g.time.valid": valid}
    env |= {k: lumiexpr.evaluate(lumiexpr.parse(v[1:-1]), env) for k, v in CLOCK_DIGITS.items()}
    out = ""
    for group in groups:
        segs = [s for s in group["children"] if "hidden" in s]
        for k in range(0, len(segs), 7):
            on = [not lumiexpr.evaluate(lumiexpr.parse(s["hidden"][1:-1]), env) for s in segs[k : k + 7]]
            lit = "".join(seg for seg, o in zip("abcdefg", on, strict=True) if o)
            out += SEVEN.get(lit, "?")
    return out


@pytest.mark.parametrize(
    ("time", "reads"),
    [((7, 5, 1), "0705"), ((23, 59, 1), "2359"), ((18, 46, 1), "1846"), ((0, 0, 1), "0000"), ((12, 34, 0), "----")],
)
@pytest.mark.parametrize("groups", [[CLOCK], [HOURS, MINUTES]])
def test_the_clock_reads_the_time_and_dashes_before_the_panel_has_it(time, reads, groups):  # @req HA-47
    assert _read(groups, *time) == reads


def test_a_glass_taller_than_wide_shows_the_hours_over_the_minutes():  # @req HA-47
    def clocks(board: str) -> list[dict]:
        return [n for n in _walk(_bedside(board, BEDROOM)["document"]["root"]) if n.get("type") == "shapes"]

    tall, wide = clocks("portrait"), clocks("dlc35010r")
    assert [c["children"] for c in tall] == [HOURS["children"], MINUTES["children"]] and len(wide) == 1
    assert float(tall[0]["height"][:-2]) > float(wide[0]["height"][:-2])  # larger digits than one row would draw


def test_a_round_key_does_what_its_tile_does():  # @req HA-47
    screen = _bedside("dlc35010r", BEDROOM)
    doc, actions = screen["document"], screen["actions"]
    cells = doc["root"]["children"][0]["children"][1]["children"]
    light, lock, alarm = (c["children"][0] for c in cells)
    assert (light["type"], lock["type"], alarm["type"]) == (ROUNDS["tile"], ROUNDS["guard"], ROUNDS["opener"])
    circle = {k: doc["components"][n["type"]]["root"] for k, n in (("light", light), ("lock", lock), ("alarm", alarm))}
    assert circle["light"]["on"] == {"tap": "tap"} and "'turn_on' if" in actions["t0.tap"][0]["action"]
    # A lock asks for a second tap through its confirm sheet; locked, the tap only opens it.
    assert circle["lock"]["on"]["tap"] == {"set": {"sheet": "{on}"}, "emit": "tap"}
    confirm = next(x for x in doc["layers"] if x["id"] == "t1s")
    assert "t1.unlock" in json.dumps(confirm) and actions["t1.unlock"][0]["action"] == "lock.unlock"
    # An alarm wears its arm state's tone, says it under the key, and opens its arm sheet.
    assert circle["alarm"]["class"][:2] == ["chip", "round_key"] and "armed_away" in json.dumps(screen["bindings"])
    assert circle["alarm"]["on"] == {"tap": {"set": {"sheet": 1}}} and any(x["id"] == "t2s" for x in doc["layers"])
    assert [c["children"][1]["text"] for c in cells] == ["Kitchen", "Front door", "{t2.txt}"]


def test_more_keys_go_on_to_another_screen_with_the_time_and_no_touch_reads_only():  # @req HA-47
    screen = _bedside("dlc35010r", [*BEDROOM, "switch.coffee"], page=1)
    assert [len(p) for p in screen["placed"]] == [3, 1] and "shapes" in json.dumps(screen["document"])
    still = _bedside("nm-epd-420", BEDROOM)["document"]
    assert not any("on" in n for n in _walk(still.get("components") or {}))


def _hhmm(lines: list[dict], hour: int, minute: int, valid: int) -> str:
    """What the clock tile's time reads at this time: its nodes not hidden, a bound label its global's number."""
    env = {"g.time.hour": hour, "g.time.minute": minute, "g.time.valid": valid}

    def shown(nodes: list[dict]) -> list[dict]:
        return [n for n in nodes if "hidden" not in n or not lumiexpr.evaluate(lumiexpr.parse(n["hidden"][1:-1]), env)]

    (line,) = shown(lines)
    texts = [k["text"] for k in shown(line.get("children", [line]))]
    return "".join(str(env[t[1:-1]]) if t[:1] == "{" and t[-1:] == "}" else t for t in texts)


@pytest.mark.parametrize("layout", ["grid", "focus"])
@pytest.mark.parametrize(
    ("time", "reads"), [((7, 5, 1), "07:05"), ((23, 59, 1), "23:59"), ((10, 0, 1), "10:00"), ((12, 34, 0), "--:--")]
)
def test_the_clock_tile_reads_the_panels_own_time(layout, time, reads):  # @req HA-40
    screen = compile_spec({"layout": layout, "tiles": [{"tile": "clock"}]}, GLASSES["dlc35010r"], CTX)
    _ok(screen)
    doc = screen["document"]
    assert doc["globals"] == CLOCK_GLOBALS
    # Home Assistant sends the date when the day turns over, and no time: no binding of the time, none per minute.
    assert [b["template"] for b in screen["bindings"].values()] == [
        "{{ ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'][now().weekday()] ~ now().strftime(' ') ~ "
        "['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][now().month - 1] ~ "
        "now().strftime(' %-d') }}"
    ]
    texts = next(n for n in _walk(doc["components"]["clock"]) if n.get("type") == "col" and "class" not in n)
    assert _hhmm(texts["children"][:2], *time) == reads


async def test_the_clock_tile_names_the_day_in_home_assistants_language(hass, freezer):
    """HA's strftime is always English ("Sun Oct 11" on a German panel, the audit): the names come from the glass
    texts of HA's language, the numbers from strftime."""
    from homeassistant.helpers.template import Template

    from custom_components.lumilang.tiles import date_template

    de = json.loads((Path(__file__).parent.parent / "custom_components/lumilang/translations/de.json").read_text())
    texts = de["config_panel"]["panel"]
    tpl = date_template(texts["date_format"], texts["weekdays"], texts["months"])
    freezer.move_to("2026-10-11T12:00:00+00:00")  # a Sunday
    assert Template(tpl, hass).async_render() == "So 11.10."
    tpl = date_template(
        "%a %b %-d", "Mo Di Mi Do Fr Sa So", "Jan. Feb. März Apr. Mai Juni Juli Aug. Sep. Okt. Nov. Dez."
    )
    assert Template(tpl, hass).async_render() == "So Okt. 11"


@pytest.mark.parametrize("board", [b for b, d in GLASSES.items() if d.shape == "round"])
def test_an_authored_node_on_a_round_face_sits_in_the_middle_of_its_page(board):  # @req HA-46
    """A label the size of its text sat in the inscribed square's corner, at the glass's edge."""
    label = {"type": "label", "id": "hello", "text": "Hello"}
    screen = compile_spec({"tiles": [{"tile": "lumilang", "node": label}]}, GLASSES[board], CTX)
    _ok(screen)
    cell = next(n for n in _walk_all(screen["document"]["root"]) if label in (n.get("children") or []))
    assert (cell["type"], cell["align"], cell["justify"]) == ("col", "center", "center") and cell["width"].endswith(
        "mm"
    )
