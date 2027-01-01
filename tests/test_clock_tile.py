"""The clock tile, and its large form, which a bedside page of an older version has over its tiles."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from custom_components.lumilang import display as displays
from custom_components.lumilang.spec import compile_spec
from custom_components.lumilang.tiles import CLOCK_GLOBALS, COMPONENTS

from . import lumiexpr
from .test_spec import CTX, _ok


def _walk(value):
    if isinstance(value, dict):
        yield value
        value = list(value.values())
    if isinstance(value, list):
        for item in value:
            yield from _walk(item)


# A seven-segment display's digits, written out apart from the compiler's table so that a wrong one is caught.
SEVEN = {"abcdef": "0", "bc": "1", "abdeg": "2", "abcdg": "3", "bcfg": "4", "acdfg": "5", "acdefg": "6", "abc": "7"}
SEVEN |= {"abcdefg": "8", "abcdfg": "9", "g": "-"}


@pytest.mark.parametrize(
    ("time", "reads"),
    [((7, 5, 1), "0705"), ((23, 59, 1), "2359"), ((18, 46, 1), "1846"), ((0, 0, 1), "0000"), ((12, 34, 0), "----")],
)
def test_the_large_clock_reads_the_time_and_dashes_before_the_panel_has_it(time, reads):  # @req HA-47
    env = dict(zip(("g.time.hour", "g.time.minute", "g.time.valid"), time, strict=True))
    segs = [n for n in _walk(COMPONENTS["clock_large"]["root"]) if "hidden" in n]
    on = [not lumiexpr.evaluate(lumiexpr.parse(s["hidden"][1:-1]), env) for s in segs]
    lit = ("".join(c for c, o in zip("abcdefg", on[k : k + 7], strict=True) if o) for k in range(0, len(on), 7))
    assert "".join(SEVEN.get(x, "?") for x in lit) == reads


@pytest.mark.parametrize("board", sorted(displays.BOARDS))
def test_an_old_bedside_page_is_a_large_clock_over_its_keys(board):  # @req HA-47
    keys = ["light.kitchen", "lock.front", "alarm_control_panel.home"]
    old = {"layout": "bedside", "tiles": keys}
    screen = compile_spec(old, displays.BOARDS[board], CTX)
    _ok(screen)
    used = {name.removesuffix("_l") for name in screen["document"]["components"]}
    assert screen["document"]["globals"] == CLOCK_GLOBALS and used & {"clock_large", "clock_large_key"}
    new, small = {"layout": "flow", "header": "none"}, [{"entity": e, "size": "1x1"} for e in keys]
    new["pages"] = [{"keys": True, "tiles": [{"tile": "clock", "size": "2x2"}, *small]}]
    assert compile_spec(new, displays.BOARDS[board], CTX)["document"] == screen["document"]


def _hhmm(lines: list[dict], hour: int, minute: int, valid: int) -> str:
    """What the clock tile's time reads at this time: its nodes not hidden, a bound label its global's number."""
    env = {"g.time.hour": hour, "g.time.minute": minute, "g.time.valid": valid}

    def shown(nodes: list[dict]) -> list[dict]:
        return [n for n in nodes if "hidden" not in n or not lumiexpr.evaluate(lumiexpr.parse(n["hidden"][1:-1]), env)]

    (line,) = shown(lines)
    texts = [k["text"] for k in shown(line.get("children", [line]))]
    return "".join(str(env[t[1:-1]]) if t[:1] == "{" and t[-1:] == "}" else t for t in texts)


@pytest.mark.parametrize(
    ("time", "reads"), [((7, 5, 1), "07:05"), ((23, 59, 1), "23:59"), ((10, 0, 1), "10:00"), ((12, 34, 0), "--:--")]
)
def test_the_clock_tile_reads_the_panels_own_time(time, reads):  # @req HA-40
    screen = compile_spec({"tiles": [{"tile": "clock"}]}, displays.BOARDS["dlc35010r"], CTX)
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
