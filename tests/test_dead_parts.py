"""A control nothing answers and a display nothing feeds are warnings on their tile, never a refusal; the repository's
own fixture designs have none on any board."""  # @req HA-12

from __future__ import annotations

from dataclasses import replace
import json

import pytest

from custom_components.lumilang import display as displays, spec as specs
from custom_components.lumilang.designs import spec_of
from custom_components.lumilang.library import CAPS
from custom_components.lumilang.lumilang import dead_parts
from custom_components.lumilang.websocket import _dead
from scripts import browser_compiler as bc

FX = json.loads(bc.FIXTURES.read_text("utf-8"))
BOARDS = [b["id"] for b in displays.catalogue()]


def test_a_producer_states_what_it_answers_and_sends():
    doc = {
        "root": {
            "type": "col",
            "children": [
                {"type": "button", "on": {"tap": "lamp.set"}},
                {"type": "label", "text": "{temp}"},
                {"type": "button", "on": {"tap": {"set": {"open": 1}}}},
                {"type": "box", "hidden": "{open == 0}"},
            ],
        }
    }
    assert dead_parts(doc, set(), set()) == [
        {"part": "control", "name": "lamp.set"},
        {"part": "display", "name": "temp"},
    ]
    assert dead_parts(doc, {"lamp.set"}, {"temp"}) == []  # `open` the panel writes itself


@pytest.mark.parametrize("name", sorted(FX["designs"]))
def test_every_fixture_design_has_no_dead_part_on_any_board(name):
    ctx, full = bc._context(FX, bc._lib()), specs.SPEC_SCHEMA(spec_of(FX["designs"][name]))
    for board in BOARDS:
        # as the board's data says, and as a panel says it draws the library and `while` looks (a chip's wait)
        for glass in (displays.BOARDS[board], replace(displays.BOARDS[board], caps=displays.BOARDS[board].caps | CAPS)):
            assert specs.compile_spec(full, glass, ctx, None, 0, None)["dead"] == [], (board, sorted(glass.caps))


def test_a_raw_tile_whose_tap_nothing_answers_still_compiles_and_is_badged():
    raw = {"tile": "lumilang", "node": {"type": "button", "text": "Bell", "on": {"tap": "bell.ring"}}}
    spec = specs.SPEC_SCHEMA({"pages": [{"tiles": ["switch.coffee", raw]}]})
    screen = specs.compile_spec(spec, displays.BOARDS["dlc35010r"], bc._context(FX, None), None, 0, None)
    assert screen["dead"] == [{"part": "control", "name": "bell.ring", "index": 1}]
    assert _dead(screen["dead"]) == [
        {"severity": "warning", "code": "dead_control", "message": "bell.ring: nothing answers its verb", "index": 1}
    ]
