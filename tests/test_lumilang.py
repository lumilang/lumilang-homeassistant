"""Document checks and the XML form, held to lumilangxml.js."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from custom_components.lumilang.lumilang import (
    MOST_ENDS,
    LumiLangError,
    dead_parts,
    emit_verbs,
    ends_together,
    panel_only_keys,
    parse_document,
    parse_outside,
    state_keys,
    written_keys,
    xml_to_json,
)

PAIRS = json.loads(gzip.decompress((Path(__file__).parent / "fixtures" / "xml_pairs.json.gz").read_bytes()))


@pytest.mark.parametrize("pair", PAIRS, ids=[p["source"] for p in PAIRS])
def test_xml_matches_lumilangxml_js(pair):
    assert xml_to_json(pair["xml"]) == pair["json"]


def test_spec_example():
    xml = """<lumilang version="1" id="blinds">
  <classes>
    <class name="card" background-color="surface-2" border-radius="1.5mm" padding="1mm"/>
    <class name="lit" background-color="accent"/>
  </classes>
  <col class="card {drive == 1 ? 'lit' : ''}">
    <label id="title">Blinds</label>
    <label text="{temp_txt}"/>
    <repeat count="3" binding.value="{$=levels ease=follow}">
      <box height="{value * 2}"/>
    </repeat>
    <line>
      <points>0,20 50,80</points>
      <point x="100" y="{lvl}"/>
    </line>
    <button id="up" style="border-radius: 2mm" on.tap="blind.up">Up</button>
  </col>
</lumilang>"""
    assert xml_to_json(xml) == {
        "lumilang": 1,
        "id": "blinds",
        "classes": {
            "card": {"background-color": "surface-2", "border-radius": "1.5mm", "padding": "1mm"},
            "lit": {"background-color": "accent"},
        },
        "root": {
            "type": "col",
            "class": ["card", "{drive == 1 ? 'lit' : ''}"],
            "children": [
                {"type": "label", "id": "title", "text": "Blinds"},
                {"type": "label", "text": "{temp_txt}"},
                {
                    "type": "repeat",
                    "count": 3,
                    "binding": {"value": {"$": "levels", "ease": "follow"}},
                    "children": [{"type": "box", "height": "{value * 2}"}],
                },
                {"type": "line", "points": [[0, 20], [50, 80], {"x": 100, "y": "{lvl}"}]},
                {
                    "type": "button",
                    "id": "up",
                    "style": {"border-radius": "2mm"},
                    "on": {"tap": "blind.up"},
                    "text": "Up",
                },
            ],
        },
    }


@pytest.mark.parametrize(
    ("xml", "want"),
    [
        ("<lumilang version='1' id='a'><label text=\"'42'\"/></lumilang>", {"type": "label", "text": "42"}),
        (
            "<lumilang version='1' id='a'><box hidden='{a > 1}' width='{$=setpoint min=5 max=30}'/></lumilang>",
            {"type": "box", "hidden": "{a > 1}", "width": {"$": "setpoint", "min": 5, "max": 30}},
        ),
        # A value string is kept as written, even a refused one: `{= a + b}` and `{temp min=5}` are no spellings.
        (
            "<lumilang version='1' id='a'><box hidden='{= a + b}' width='{temp min=5}' height=\"{a == 'x{y}'}\"/>"
            "</lumilang>",
            {"type": "box", "hidden": "{= a + b}", "width": "{temp min=5}", "height": "{a == 'x{y}'}"},
        ),
        (
            "<lumilang version='1' id='a'><box class=\"card {on ? 'lit' : 'dim'} {mode == 'a b' ? 'x' : ''}\"/>"
            "</lumilang>",
            {"type": "box", "class": ["card", "{on ? 'lit' : 'dim'}", "{mode == 'a b' ? 'x' : ''}"]},
        ),
        (
            "<lumilang version='1' id='a'><box style='background-color: surface-3; when.wide.height: 9mm'/></lumilang>",
            {"type": "box", "style": {"background-color": "surface-3", "when": {"wide": {"height": "9mm"}}}},
        ),
        (
            "<lumilang version='1' id='a'><label>a &amp; <![CDATA[<b>]]></label></lumilang>",
            {"type": "label", "text": "a & <b>"},
        ),
    ],
)
def test_value_syntax(xml, want):
    assert xml_to_json(xml)["root"] == want


@pytest.mark.parametrize(
    "xml",
    [
        "<nope/>",
        "<lumilang version='1' id='a'><label on.tap='x' on='y'/></lumilang>",
        "<lumilang version='1' id='a'><box>text</box></lumilang>",
        "<lumilang version='1' id='a'><box w='{a=1'/></lumilang>",
        "<lumilang version='1' id='a'><line points='0,0'/></lumilang>",
    ],
)
def test_xml_refusals(xml):
    with pytest.raises(LumiLangError):
        xml_to_json(xml)


@pytest.mark.parametrize(
    ("doc", "why"),
    [
        ([], "object"),
        ({"id": "a", "root": {"type": "box"}}, "lumilang"),
        ({"lumilang": 1, "root": {"type": "box"}}, "id"),
        ({"lumilang": 1, "id": "a"}, "root"),
        ({"lumilang": 1, "id": "a", "root": {"type": "blink"}}, "unknown node type"),
        (
            {
                "lumilang": 1,
                "id": "a",
                "root": {"type": "col", "children": [{"type": "box", "id": "x"}, {"type": "box", "id": "x"}]},
            },
            "twice",
        ),
        ({"lumilang": 1, "id": "a", "on": {"swipe": {"down": {"emit": "x"}}}, "root": {"type": "box"}}, "only left"),
        ({"lumilang": 1, "id": "a", "on": {"swipe": {"up": {"nav": "x"}}}, "root": {"type": "box"}}, "or both"),
    ],
)
def test_refusals(doc, why):
    with pytest.raises(LumiLangError, match=why):
        parse_document(doc)


def test_notes_are_dropped_before_the_check_and_the_wire():
    doc = {
        "_doc": "why",
        "lumilang": 1,
        "id": "n",
        "components": {"_doc": {"type": "tile", "id": "x"}, "c": {"_doc": "y", "root": {"type": "box"}}},
        "root": {"type": "col", "_doc": ["a", {"b": 1}], "children": [{"type": "c", "_doc": "z"}]},
    }
    got = parse_document(doc)
    assert got == {
        "lumilang": 1,
        "id": "n",
        "components": {"c": {"root": {"type": "box"}}},
        "root": {"type": "col", "children": [{"type": "c"}]},
    }
    assert "_doc" in doc["root"]  # the caller's own document is left as written
    assert parse_document(json.dumps(doc)) == got


def test_what_ends_together_is_counted_at_the_deepest_end():
    assert ends_together("a") == 0
    assert ends_together([]) == ends_together({"a": 1}) == ends_together([[], 1]) == 1
    assert ends_together({"a": [1, {"b": []}]}) == 4
    assert ends_together([[[[0]]], {"a": 1}]) == 3  # the first item's lists end before the outer one goes on


def test_a_document_from_outside_ends_at_most_so_much_at_once():
    def doc(levels: int) -> dict:
        inner: list = []
        for _ in range(levels - 2):
            inner = [inner]
        return {"lumilang": 1, "id": "a", "root": {"type": "box"}, "x": inner}

    assert parse_outside(doc(MOST_ENDS)) == doc(MOST_ENDS)
    with pytest.raises(LumiLangError, match="end together"):
        parse_outside(doc(MOST_ENDS + 1))
    assert parse_document(doc(MOST_ENDS + 1))  # a person's own file is shown as before


def test_components_are_node_types():
    parse_document(
        {
            "lumilang": 1,
            "id": "a",
            "components": {"chip": {"root": {"type": "box"}}},
            "root": {"type": "col", "children": [{"type": "chip"}]},
        }
    )


def test_keys_and_verbs():
    doc = {
        "lumilang": 1,
        "id": "a",
        "on": {"swipe": {"left": {"emit": "page.next"}}},
        "root": {
            "type": "col",
            "children": [
                {"type": "button", "id": "b", "text": "{t}", "on": {"tap": "go", "hold": {"emit": "more"}}},
                {"type": "repeat", "count": 2, "children": [{"type": "label", "text": "{.x}"}]},
            ],
        },
    }
    assert state_keys(doc) == {"t"}
    assert emit_verbs(doc) == {"page.next", "go", "more"}


KEYS_DOC = {
    "lumilang": 1,
    "id": "k",
    "root": {
        "type": "col",
        "children": [
            {"type": "label", "text": "Temp {fixed(temp, 1)} \u00b0C", "hidden": "{mode == 'heat' ? 0 : lvl > 5}"},
            {"type": "box", "class": ["a", "{on == 1 ? 'lit' : ''}"], "width": "{/night * 1% + g.time.hour}"},
            {"type": "slider", "id": "vol", "value": {"$": "volume"}},
            {"type": "image", "src": {"$": "art"}},
            {
                "type": "repeat",
                "count": 3,
                "binding": {"v": {"$": "levels"}},
                "children": [{"type": "box", "height": "{v * 2 + i + total}", "hidden": "{.dist > 1}"}],
            },
            {"type": "button", "id": "go", "on": {"tap": {"set": {"count": "{count + 1}"}, "emit": "go"}}},
            {"type": "label", "text": "\\{literal} {count}"},
        ],
    },
}


def test_keys_are_read_inside_value_strings_and_in_the_write_back_forms():
    """A key a value string reads, one a control writes, a picture binds or a repeat's binding names; not a repeat's
    own names, `i`, `total`, a global (`g.`), an item's field (`.`) or text outside braces."""
    keys = {"temp", "mode", "lvl", "on", "night", "volume", "art", "levels", "count"}
    assert state_keys(KEYS_DOC) == keys
    assert written_keys(KEYS_DOC) == {"count"} and emit_verbs(KEYS_DOC) == {"go"}
    assert dead_parts(KEYS_DOC, {"go"}, {"temp", "mode"}) == [
        {"part": "display", "name": k} for k in sorted(keys - {"temp", "mode", "count"})
    ]


def test_the_key_a_drag_holds_while_a_finger_is_down_is_the_panels_own():
    """HA-116: it needs no entity, whether or not the drag tells Home Assistant where it ended."""
    drag = {"pressed": "held", "y": {"set": "pos", "min": 0, "max": 100}}
    node = {"type": "shape", "drag": drag, "hidden": "{!held}"}
    for on, own in (({}, {"held", "pos"}), ({"release": {"emit": "cover.a.position", "value": "{pos}"}}, {"held"})):
        document = {"root": {**node, "on": on}}
        assert written_keys(document) == {"held", "pos"} and panel_only_keys(document) == own


def test_the_key_an_image_writes_its_age_to_is_the_panels_own():
    """HA-170: `age` needs no entity, inside a component neither."""
    image = {"type": "image", "src": "{/cam}", "age": "old", "hidden": "{old > 30}"}
    door = {"type": "door", "id": "d"}
    document = {"components": {"door": {"root": image}}, "root": {"type": "col", "children": [door]}}
    assert state_keys(document) == {"cam", "d.old"} and written_keys(document) == {"d.old"}
    assert dead_parts(document, set(), {"cam"}) == [] and panel_only_keys(document) == {"d.old"}
