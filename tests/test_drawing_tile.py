"""A drawn tile (`tile: lumilang`, an AI card's drawing) in the editor's design: it has a box, keeps its name and is
never cut. @req HA-171"""

import contextlib
import json
from pathlib import Path
import time

import pytest

from custom_components.lumilang import draft
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.spec import SpecError, compile_spec, drawn_size
from custom_components.lumilang.write_out import needs_writing

from .test_draft import answer, home, ws  # noqa: F401
from .test_spec import CTX, SIZES, _node

# An AI card's drawing as `draft.build` keeps one: its parts in px, 249 px high on the glass.
LABEL = {"type": "label", "text": "Sofa lamp", "style": {"font": "title"}}
DIAL = {
    "type": "col",
    "width": "fill",
    "height": "fill",
    "align": "start",
    "justify": "center",
    "children": [
        LABEL,
        {"type": "arc", "width": 120, "height": 120, "value": 50},
        {"type": "label", "text": "50 %", "style": {"font": "title"}},
        {"type": "row", "height": 44, "width": "fill", "children": []},
    ],
}
DEVICE = {"entity": "light.kitchen_ceiling"}


def _screen(node, board, more=(DEVICE,), **tile):
    spec = {"tiles": [{"tile": "lumilang", "node": node, **tile}, *more]}
    return compile_spec(spec, SIZES[board], CTX)


@pytest.mark.parametrize("board", list(SIZES))
def test_every_tile_has_a_box_a_drawn_one_too(board):
    """Today's fault: the editor hits a tile by the node `t<index>`, and a drawn tile had none."""
    screen = _screen(DIAL, board)
    for index in range(2):
        assert _node(screen["document"], f"t{index}")


def test_a_drawing_with_its_own_id_keeps_it_inside_its_tile():
    screen = _screen({**DIAL, "id": "dial"}, "480x320")
    assert _node(screen["document"], "t0")["children"][0]["id"] == "dial"


def test_a_drawing_gets_the_rows_it_needs():
    """On 3.5 inches a row is 79 px: a 249 px drawing was cut to one, its value and key gone."""
    screen = _screen(DIAL, "480x320")
    placed = {t["index"]: t for page in screen["placed"] for t in page}
    assert placed[0]["rows"] == 3 and placed[0]["drawn"] == {"rows": 3, "span": 1}
    assert "cut" not in placed[0]


def test_a_drawing_asked_smaller_keeps_its_rows():
    screen = _screen(DIAL, "480x320", rows=1)
    assert screen["placed"][0][0]["rows"] == 3


def test_a_wide_drawing_takes_both_columns():
    screen = _screen({"type": "row", "children": [{"type": "box", "width": 300, "height": 20}]}, "480x320")
    assert screen["placed"][0][0]["span"] == 2


def test_a_drawing_taller_than_the_glass_is_swiped_to():
    tall = {"type": "col", "children": [{"type": "box", "height": 600, "width": 50}, LABEL]}
    screen = _screen(tall, "480x320")
    node = _node(screen["document"], "t0")
    assert node["scroll"] == "y" and node["children"][0]["height"] == 637
    assert screen["placed"][0][0]["too_big"] == "scroll"


def test_a_cards_height_stays_home_assistants():
    spec = {"header": "none", "pages": [{"tiles": [{"tile": "lumilang", "node": DIAL}]}]}
    card = SIZES["480x320"].__class__(460, 64, 119, nodes=200, card="one")
    screen = compile_spec(spec, card, CTX)
    assert "drawn" not in screen["placed"][0][0] and "scroll" not in _node(screen["document"], "t0")


async def test_an_ai_card_in_the_editor(hass, home, ws, mqtt_mock):  # noqa: F811 (fixtures)
    """The card an AI drew, opened in the editor beside a device: both tiles have a box and the drawing is whole."""
    parts = [
        {"type": "label", "text": "Sofa lamp", "font": "title"},
        {"type": "arc", "width": 120, "height": 120, "bind": {"$": "level", "min": 0, "max": 100}},
        {"type": "label", "text": "{level} %", "font": "display"},
        {"type": "row", "height": 44, "width": "fill", "on": {"tap": {"emit": "go"}}, "children": []},
    ]
    spec = draft.build(home, answer(children=parts), {s.entity_id for s in draft.shared(hass)})
    tiles = [spec["pages"][0]["tiles"][0] | {"name": "Lamp dial"}, {"entity": "light.sofa"}]
    client = await ws(hass)
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/designs/compile",
            "board": "dlc35010r",
            "design": {"name": "n", "pages": [{"tiles": tiles}]},
        }
    )
    reply = await client.receive_json()
    assert reply["success"], reply
    got = reply["result"]
    assert got["drawn"]["0"]["rows"] == 3
    assert [t["rows"] for t in got["layout"][0]["tiles"] if t["index"] == 0] == [3]
    for index in range(2):
        assert _node(got["screen"]["document"], f"t{index}")


async def test_the_editor_is_told_of_a_drawing_too_tall(hass, ws, mqtt_mock):  # noqa: F811
    tall = {"type": "col", "children": [{"type": "spacer", "height": 600}]}
    client = await ws(hass)
    design = {"name": "n", "pages": [{"tiles": [{"tile": "lumilang", "node": tall}]}]}
    await client.send_json_auto_id({"type": f"{DOMAIN}/designs/compile", "board": "dlc35010r", "design": design})
    got = (await client.receive_json())["result"]
    [finding] = [f for f in got["findings"] if f["code"] == "drawing_scroll"]
    assert finding["index"] == 0


# Hidden for each of 32 values of four keys: the most moments a part can ask to be reckoned for.
ASKS = " || ".join(" && ".join(f"{k}!={n}" for n in range(32)) for k in "abcd")
HIDES = {"type": "label", "hidden": f"{{{ASKS}}}"}


def _repeats(deep, count, inner):
    for _ in range(deep):
        inner = {"type": "repeat", "count": count, "children": [inner]}
    return inner


@pytest.mark.parametrize(
    "kids",
    [
        [_repeats(6, 64, {"type": "label"})],  # 64**6 parts written out
        [_repeats(30, 10**12, {"type": "label"})],
        [_repeats(6, 64, {"type": "col", "children": [_repeats(6, 64, {"type": "label"})]})],
        [_repeats(6, 64, {"type": "label", "hidden": True})] * 2000,
        [_repeats(2000, 2, {"type": "label"})],
        [{"type": "col", "children": [HIDES, _repeats(1, 15, {"type": "label"})]} for _ in range(150)],
    ],
)
def test_repeats_in_repeats_are_not_written_out(kids):
    """A few hundred bytes must not hold Home Assistant: the drawing is reckoned with a bounded number of parts."""
    node = {"type": "col", "children": kids}
    began = time.monotonic()
    w, h = drawn_size(node, 165)
    assert w <= 100_000 and h <= 100_000
    with contextlib.suppress(SpecError, RecursionError):  # refused is fine; hanging is not
        compile_spec({"tiles": [{"tile": "lumilang", "node": node}]}, SIZES["480x320"], CTX)
    assert time.monotonic() - began < 2


def test_a_repeat_still_counts_what_it_shows():
    assert drawn_size({"type": "col", "children": [_repeats(1, 3, {"type": "label"})]}, 165) == (0, 3 * 20 + 2 * 11)


CASES = json.loads((Path(__file__).parent / "fixtures" / "shown_together.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=[c["what"] for c in CASES])
def test_parts_that_never_show_together_take_the_room_of_the_tallest(case):  # frontend/test/drawnsize.test.ts too
    parts = [{"type": "box", "height": h, "width": 10} | ({"hidden": c} if c else {}) for h, c in case["parts"]]
    assert drawn_size({"type": "col", "gap": 5, "children": parts}, 165)[1] == case["high"]


def _bound(entity):
    button = {"type": "button", "id": "k", "text": "{v}", "on": {"tap": "go"}}
    return {
        "tile": "lumilang",
        "node": {"type": "col", "children": [button]},
        "bindings": {"v": {"entity_id": entity}},
        "actions": {"go": [{"action": "light.toggle", "target": {"entity_id": entity}}]},
    }


def test_two_drawings_never_share_a_name_for_different_devices():
    """The second's value and action took the first's place: a tap on one drawing switched the other's device."""
    with pytest.raises(SpecError, match="two drawings use"):
        compile_spec(
            {"tiles": [_bound("light.kitchen_ceiling"), _bound("light.kitchen_counter")]}, SIZES["480x320"], CTX
        )
    same = compile_spec({"tiles": [_bound("light.kitchen_ceiling")] * 2}, SIZES["480x320"], CTX)
    assert same["bindings"]["v"] == {"entity_id": "light.kitchen_ceiling"}


async def test_the_editors_picture_of_a_gauge_has_its_scale(hass, ws, mqtt_mock):  # noqa: F811
    """The renderer reads no `scale`: a panel gets the document written out, and so must the editor's glass."""
    import json
    from pathlib import Path

    gauge = json.loads((Path(__file__).parent / "fixtures/write_out/scale-gauge.lumi.json").read_text())["root"]
    client = await ws(hass)
    await client.send_json_auto_id(
        {
            "type": f"{DOMAIN}/designs/compile",
            "board": "dlc35010r",
            "preview": True,
            "design": {"name": "n", "pages": [{"tiles": [{"tile": "lumilang", "node": gauge}]}]},
        }
    )
    reply = await client.receive_json()
    assert reply["result"]["ok"], reply
    assert needs_writing({"root": gauge})  # as drawn it holds a `scale`
    assert not needs_writing(reply["result"]["screen"]["document"])  # as the editor's glass reads it, it is written out
