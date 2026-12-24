"""A panel that announces `while` (display-fleet UI-66) gets `while` looks; one that does not keeps `states`.

Firmware with `while` draws a document still carrying `states` but ignores those looks (and names them on
its log), so a screen stays up with no pressed or checked look: the rewrite is what brings the looks back.
"""

from __future__ import annotations

from dataclasses import replace
import json
import logging
from pathlib import Path

import jsonschema
import pytest

from custom_components.lumilang import display as displays
from custom_components.lumilang.spec import compile_spec
from custom_components.lumilang.tiles import BUSY_LOOKS, CLASSES, WHILE_CAP, WHILE_CLASSES, states_as_while, waited

from .conftest import fire, published
from .test_spec import CTX, MIXED

WHILE_SCHEMA = json.loads((Path(__file__).parent / "fixtures" / "lumilang_while.schema.json").read_text())
BOARDS = ["dlc35010r", "esp32_8048s070c", "esp32_2432s024", "gc9a01", "nm-epd-420"]
DOC = {"lumilang": 1, "id": "d", "root": {"type": "col", "children": []}}


def _all(v, key: str) -> list:
    """Every value under `key`, anywhere."""
    if isinstance(v, dict):
        return ([v[key]] if key in v else []) + [x for w in v.values() for x in _all(w, key)]
    if isinstance(v, list):
        return [x for w in v for x in _all(w, key)]
    return []


def _valid(doc: dict) -> None:
    for looks in _all(doc, "while"):
        jsonschema.validate(looks, WHILE_SCHEMA)


def test_states_become_while_entries_lightest_first_dragging_last() -> None:
    states = {"dragging": {"a": 1}, "pressed": {"b": 2}, "disabled": {"c": 3}, "checked": {"d": 4}, "focused": {"e": 5}}
    out = states_as_while({**DOC, "classes": {"k": {"padding": "1mm", "states": states}}})["classes"]["k"]
    assert "states" not in out and out["padding"] == "1mm"
    # LVGL ranks by weight (checked 0x1 < focused 0x2 < pressed 0x20 < disabled 0x80 < dragging, USER_1 0x1000).
    assert [e["state"] for e in out["while"]] == ["checked", "focused", "pressed", "disabled", "dragging"]


def test_only_pressed_keeps_its_motion_the_rest_snap_as_states_did() -> None:
    out = states_as_while({**DOC, "classes": {"k": {"states": {"pressed": {"a": 1}, "checked": {"b": 2}}}}})
    looks = {e["state"]: e for e in out["classes"]["k"]["while"]}
    assert looks["pressed"] == {"state": "pressed", "a": 1}
    assert looks["checked"] == {"state": "checked", "b": 2, "duration": 0}


def test_an_unknown_state_is_dropped_and_named(caplog: pytest.LogCaptureFixture) -> None:
    body = {"states": {"hovered": {"a": 1}, "pressed": None, "checked": {}, "focused": {"b": 2}}}
    with caplog.at_level(logging.WARNING):
        out = states_as_while({**DOC, "classes": {"k": body}})["classes"]["k"]
    assert out["while"] == [{"state": "focused", "b": 2, "duration": 0}]
    assert "states.hovered" in caplog.text


def test_a_state_while_names_too_is_one_entry_its_own_keys_winning() -> None:
    body = {"states": {"pressed": {"a": 1, "b": 1}}, "while": [{"state": "pressed", "b": 2}, {"state": "{x}", "a": 3}]}
    out = states_as_while({**DOC, "classes": {"k": body}})["classes"]["k"]
    assert out["while"] == [{"state": "pressed", "a": 1, "b": 2}, {"state": "{x}", "a": 3}]


def test_looks_from_several_sources_are_ranked_across_them_on_the_node() -> None:
    doc = {
        **DOC,
        "classes": {"key": {"states": {"pressed": {"background-color": "surface-3"}}}},
        "root": {"type": "box", "class": ["key"], "style": {"states": {"checked": {"background-color": "accent"}}}},
    }
    out = states_as_while(doc)
    # The style comes last under `while`, but LVGL let `pressed` beat `checked` from any source.
    assert [e["state"] for e in out["root"]["while"]] == ["checked", "pressed"]
    assert "states" not in out["root"]["style"] and "while" not in out["root"]["style"]
    _valid(out)


def test_a_single_source_stays_where_it_was() -> None:
    doc = {**DOC, "root": {"type": "box", "style": {"background-color": "bg", "states": {"pressed": {"opacity": 50}}}}}
    out = states_as_while(doc)["root"]
    assert "while" not in out and out["style"] == {
        "background-color": "bg",
        "while": [{"state": "pressed", "opacity": 50}],
    }


def test_the_compiler_writes_its_classes_once() -> None:
    assert not _all(WHILE_CLASSES, "states")
    written = states_as_while({**DOC, "classes": CLASSES})["classes"]
    assert written == WHILE_CLASSES  # the wait (waits.py) is no class: `waited` puts it on the node
    assert all(e["state"].startswith("{") for e in BUSY_LOOKS)


def _both(board: str) -> tuple[dict, dict]:
    # Four: with the time's header and the local swipe, five tiles' `while` looks take a C3's 2.4" past its 800 parsed
    # values, where the classes alone fit: one document a page there, a document of every page here.
    old, spec = displays.BOARDS[board], {"tiles": MIXED[:4]}
    return compile_spec(spec, old, CTX), compile_spec(spec, replace(old, caps=old.caps | {WHILE_CAP}), CTX)


@pytest.mark.parametrize("board", BOARDS)
def test_the_cap_changes_looks_only_on_every_board(board: str) -> None:
    before, after = _both(board)
    assert WHILE_CAP not in displays.BOARDS[board].caps
    assert _all(before["document"], "states") and not _all(before["document"], "while")
    assert not _all(after["document"], "states") and _all(after["document"], "while")
    for key in ("placed", "pages", "titles", "actions", "bindings", "state", "tiles", "dots"):
        assert before[key] == after[key], key
    assert {**after["document"], "classes": None, "components": None} == {
        **before["document"],
        "classes": None,
        "components": None,
    }
    assert after["document"]["components"] == waited(before["document"]["components"])
    chips = [c for c in _all(after["document"]["components"], "class") if isinstance(c, list) and c[:1] == ["chip"]]
    assert chips and _all(after["document"]["components"], "while") == [BUSY_LOOKS] * len(chips)  # a wait on each chip
    _valid(after["document"])


def test_e_paper_with_the_cap_snaps_what_it_names() -> None:
    epd = displays.BOARDS["nm-epd-420"]
    before, after = _both("nm-epd-420")
    assert json.dumps(before, sort_keys=True) == json.dumps(
        compile_spec({"tiles": MIXED[:4]}, epd, CTX), sort_keys=True
    )
    states = ("checked", "focused", "disabled", "dragging")
    checked = [e for looks in _all(after["document"], "while") for e in looks if e.get("state") in states]
    assert checked and all(e["duration"] == 0 for e in checked)


async def test_a_document_is_rewritten_for_a_panel_that_announces_while(hass, mqtt_mock, panel_entry, announce):
    panel = panel_entry.runtime_data
    looks = {"k": {"states": {"pressed": {"background-color": "accent"}}}}
    doc = {**DOC, "root": {**DOC["root"], "class": "k"}, "classes": looks}  # a class in use, so it is sent
    await panel.async_show(doc)
    assert _all(json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0]), "states")

    fire(hass, "up/announce", {**announce, "caps": [*announce.get("caps", []), WHILE_CAP]})
    await hass.async_block_till_done()
    sent = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    assert not _all(sent, "states") and sent["classes"]["k"]["while"] == [
        {"state": "pressed", "background-color": "accent"}
    ]
    assert panel.screen["source"] == doc and panel.screen["document"] == sent
    _valid(sent)

    fire(hass, "up/announce", announce)  # the firmware went back: `states` again
    await hass.async_block_till_done()
    assert json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0]) == doc


async def test_a_spec_is_recompiled_when_the_cap_arrives(hass, mqtt_mock, panel_entry, announce):
    hass.states.async_set("light.kitchen", "on", {"friendly_name": "Kitchen"})
    await panel_entry.runtime_data.async_show_spec({"tiles": ["light.kitchen"]})
    assert _all(json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0]), "states")
    fire(hass, "up/announce", {**announce, "caps": [*announce.get("caps", []), WHILE_CAP]})
    await hass.async_block_till_done()
    sent = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    assert not _all(sent, "states") and _all(sent, "while")
    _valid(sent)
