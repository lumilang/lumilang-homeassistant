"""FMT-5: a tile the `ha` library draws exactly as this integration does is drawn by the library, on a panel
that announces what the library needs; every other tile, and every other panel, stays as it was.

LIB is the pinned library as built from deps/lumilang.json (vendor/, test_lib_pin.py); REAL is its `tile`
before it took `note`, `lines` (display-fleet#1178) and `busy` (waits.py), without which it can't show our tile's text
or wait
(ha_lib_tile.json: ha@2.0.0 as on ha-looks e2e7e1b1)."""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
from pathlib import Path

import jsonschema
import pytest

from custom_components.lumilang import display as displays, theme as looks
from custom_components.lumilang.library import CAPS, Library
from custom_components.lumilang.lumilang import check_document, emit_verbs, parse_document
from custom_components.lumilang.spec import PAGE_VERBS, Context, compile_spec
from custom_components.lumilang.tiles import Entity

from .test_lib_pin import PINNED, pinned
from .test_paging_fixtures import _cases as _paging_cases
from .test_spec import CTX
from .test_while_looks import WHILE_SCHEMA, _all

FIXTURES = Path(__file__).parent / "fixtures"


def _lib(name: str) -> Library:
    blob = (FIXTURES / name).read_bytes()
    return Library.parse(blob, "2.0.0", hashlib.sha256(blob).hexdigest())


REAL, LIB = _lib("ha_lib_tile.json"), pinned()
SWITCH = Entity("switch.fan", "Fan", None, None, {"friendly_name": "Fan"})
LONG = Entity("switch.long", "The ceiling fan above the dining table", None, None, {})
LIGHT = Entity("light.lamp", "Lamp", None, None, {"friendly_name": "Lamp", "brightness": 128})
AUTOMATION = Entity("automation.night", "Night", None, None, {})
BOARDS = ["dlc35010r", "esp32_8048s070c", "esp32_2432s024"]
SPEC = {"tiles": ["switch.fan", {"entity": "light.lamp", "size": "2x1"}]}


def _ctx(library: Library | None) -> Context:
    return Context({e.entity_id: e for e in (SWITCH, LONG, LIGHT, AUTOMATION)}, library=library)


def _glass(board: str, caps: frozenset = CAPS):
    d = displays.BOARDS[board]
    return replace(d, caps=d.caps | caps)


def _node(screen: dict, tid: str) -> dict:
    """The tile instance `tid` on the root's tree."""
    found: list[dict] = []

    def walk(v) -> None:
        if isinstance(v, dict):
            if v.get("id") == tid:
                found.append(v)
            for x in v.values():
                walk(x)
        elif isinstance(v, list):
            for x in v:
                walk(x)

    walk(screen["document"]["root"])
    return found[0]


def _panel(spec: dict, board: str, library: Library | None, theme: str = "panel", colours=None) -> dict:
    return compile_spec(spec, _glass(board), _ctx(library), theme, colours=colours)


def _checked(screen: dict) -> None:
    """What the panel gets: a document every panel accepts, its looks the firmware's, every verb answered."""
    doc = screen["document"]
    check_document(doc)
    assert parse_document(json.dumps(doc)) == doc
    for looks_ in _all({k: v for k, v in doc.items() if k != "components"}, "while"):
        jsonschema.validate(looks_, WHILE_SCHEMA)
    assert emit_verbs(doc) <= set(screen["actions"]) | set(PAGE_VERBS)


@pytest.mark.parametrize("board", BOARDS)
def test_a_switch_is_the_library_tile_where_the_panel_draws_it(board: str) -> None:
    lib, own = _panel(SPEC, board, LIB), _panel(SPEC, board, None)
    tile = _node(lib, "t0")
    assert tile["type"] == "ha_tile" and tile["name"] == "Fan" and tile["icon"].startswith("mdi:")
    # Our tile's own state text, localized, unavailable included: the same binding.
    assert tile["note"] == "{t0.txt}" and lib["bindings"]["t0.txt"] == own["bindings"]["t0.txt"]
    assert tile["busy"] == "{t0.busy}" and lib["state"] == own["state"] and lib["state"]["t0.busy"] == 0
    assert lib["bindings"]["t0.on"] == own["bindings"]["t0.on"]
    assert tile["tone"] == "light"  # the state's colour, whole, as our `tone_` classes fill the circle
    for key in ("placed", "pages", "tiles"):
        assert lib[key] == own[key], key
    assert lib["actions"]["t0.toggle"] == own["actions"]["t0.tap"] and "t0.tap" not in lib["actions"]
    doc = lib["document"]
    assert {"ha_tile", "ha_ico", "ha_name", "ha_note"} <= set(doc["classes"]) and "ha_tile" in doc["components"]
    _checked(lib)


def test_a_long_name_is_clamped_as_ours_is() -> None:
    spec = {"tiles": ["switch.long"]}
    tile, own = _node(_panel(spec, "dlc35010r", LIB), "t0"), _node(_panel(spec, "dlc35010r", None), "t0")
    assert tile["lines"] == own.get("lines", 1)
    name = LIB.components["tile"]["root"]["children"][1]["children"][0]
    # SPEC's text-overflow default is ellipsis, as our tile sets it
    assert name["max-lines"] == {"param": "lines"} and name.get("text-overflow", "ellipsis") == "ellipsis"


def test_a_library_tile_that_cannot_draw_the_wait_is_not_used() -> None:
    lib = json.loads(PINNED.read_text())
    del lib["components"]["tile"]["params"]["busy"]
    blob = json.dumps(lib).encode()
    old = Library.parse(blob, lib["version"], hashlib.sha256(blob).hexdigest())
    assert _node(_panel(SPEC, "dlc35010r", old), "t0")["type"] == "tile"


def test_the_released_tile_cannot_show_our_text_so_ours_stays() -> None:
    assert _node(_panel(SPEC, "dlc35010r", REAL), "t0")["type"] == "tile"


def test_under_an_ha_look_sent_as_a_theme_the_library_tile_draws() -> None:
    """Its circle is the state's colour token, whole, which a theme message fills as it fills ours."""
    tile = _node(_panel(SPEC, "dlc35010r", LIB, "ha"), "t0")
    assert tile["type"] == "ha_tile" and tile["tone"] == "light"


def test_under_an_ha_look_sent_as_colours_the_library_tile_has_our_hairline_and_tone() -> None:
    msg = looks.message(None)
    screen, own = _panel(SPEC, "dlc35010r", LIB, "ha", msg), _panel(SPEC, "dlc35010r", None, "ha", msg)
    tile = _node(screen, "t0")
    assert tile["type"] == "ha_tile" and tile["tone"] == looks.palette("ha", msg)["light"]
    ours = own["document"]["classes"]["tile"]
    assert {k: screen["document"]["classes"]["ha_tile"][k] for k in ("border-width", "border-color")} == {
        "border-width": ours["border-width"],
        "border-color": ours["border-color"],
    }
    _checked(screen)


def test_a_tile_with_more_than_the_library_tile_stays_ours() -> None:
    assert _node(_panel(SPEC, "esp32_8048s070c", LIB), "t1")["type"] != "ha_tile"  # a 2x1 light's brightness row


def test_a_domain_our_tile_keeps_muted_stays_ours() -> None:
    assert _node(_panel({"tiles": ["automation.night"]}, "dlc35010r", LIB), "t0")["type"] == "tile"


@pytest.mark.parametrize("missing", sorted(CAPS))
def test_a_panel_missing_a_cap_the_library_needs_keeps_our_tiles(missing: str) -> None:
    glass = replace(_glass("dlc35010r"), caps=_glass("dlc35010r").caps - {missing})
    screen = compile_spec(SPEC, glass, _ctx(LIB), "panel")
    assert _node(screen, "t0")["type"] == "tile" and "ha_tile" not in screen["document"].get("components", {})


def test_a_panel_without_touch_keeps_our_read_only_tiles() -> None:
    assert _node(_panel(SPEC, "nm-epd-420", LIB), "t0")["type"] != "ha_tile"


def test_the_paging_fixtures_hold_with_library_tiles() -> None:
    """#61's shared cases: a library tile takes the same cells and widgets, so every screen is the same."""
    fixture = json.loads((FIXTURES / "paging_cases.json").read_text())
    used = 0
    for case in _paging_cases():
        glass = _glass(case["board"])
        on = compile_spec({"pages": case["pages"]}, glass, replace(CTX, library=LIB), "panel")
        off = compile_spec({"pages": case["pages"]}, glass, CTX, "panel")
        assert (on["pages"], on["placed"], on["dots"]) == (off["pages"], off["placed"], off["dots"]), case["name"]
        used += "ha_tile" in json.dumps(on["document"])
    assert len(fixture["cases"]) == len(_paging_cases()) and used  # the same cases, and library tiles among them
