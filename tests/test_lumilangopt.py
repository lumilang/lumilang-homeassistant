"""The document optimiser (lumilangopt.py): each pass changes what the panel is sent and nothing it draws or emits."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from custom_components.lumilang import lumilangopt
from custom_components.lumilang.const import CONF_OPTIMISE, DN_DOC
from custom_components.lumilang.lumilang import count_nodes, emit_verbs, state_keys

from .conftest import published

FIXTURES = Path(__file__).parent / "fixtures"
PASSES = json.loads((FIXTURES / "lumilangopt" / "passes.json").read_text())


def _corpus() -> dict[str, dict]:
    docs = {
        f.name.removesuffix(".lumi.json.gz"): json.loads(gzip.decompress(f.read_bytes()))
        for f in sorted((FIXTURES / "lumilangopt").glob("*.lumi.json.gz"))
    }
    for f in sorted((Path(__file__).parent / "golden").glob("*.json")):
        if "document" in (g := json.loads(f.read_text())):
            docs[f"golden_{f.stem}"] = g["document"]
    return docs


CORPUS = _corpus()


# --- the mirror against the panel's vectors ---------------------------------------


def _shapes(*kids, classes=None) -> dict:
    return {
        "lumilang": 1,
        "id": "t",
        **({"classes": classes} if classes else {}),
        "root": {"type": "box", "children": [{"type": "shapes", "at": [50, 50], "children": list(kids)}]},
    }


def test_notes_go():
    out, report = lumilangopt.optimise({"lumilang": 1, "_why": "x", "root": {"type": "col", "_n": 1}}, ["notes"])
    assert out == {"lumilang": 1, "root": {"type": "col"}} and report["passes"]["notes"]["bytes"] > 0


def test_a_shape_child_loses_only_the_defaults_nothing_else_could_set():
    classes = {
        "plain": {"background-color": "accent"},
        "narrow": {"width": "30%"},
        "wide_h": {"when": {"wide": {"height": "9mm"}}},
    }
    doc = _shapes(
        {"type": "box", "class": "plain", "width": "100%", "height": "100%", "at": [50, 50]},
        {"type": "box", "class": "narrow", "width": "100%", "height": "100%"},
        {"type": "box", "class": ["plain", "wide_h"], "width": "100%", "height": "100%"},
        {"type": "box", "class": "plain", "style": {"width": "5%"}, "width": "100%"},
        {"type": "box", "class": "plain", "width": "100%", "when": {"compact": {"width": "50%"}}},
        {"type": "box", "class": "plain", "at": [50, 40]},
        {"type": "box", "class": {"param": "look"}, "width": "100%"},
        {"type": "repeat", "count": 2, "children": [{"type": "line", "width": "100%", "points": [[0, 0], [9, 9]]}]},
        classes=classes,
    )
    out, _ = lumilangopt.optimise(doc, ["defaults"])
    kids = out["root"]["children"][0]["children"]
    assert kids[0] == {"type": "box", "class": "plain"}
    assert kids[1] == {"type": "box", "class": "narrow", "width": "100%"}  # its class sets width
    assert kids[2] == {"type": "box", "class": ["plain", "wide_h"], "height": "100%"}  # a class's `when` sets it
    assert kids[3]["width"] == "100%" and kids[4]["width"] == "100%" and kids[5]["at"] == [50, 40]
    assert kids[6]["width"] == "100%"  # a class it cannot read
    assert kids[7]["children"][0] == {"type": "line", "points": [[0, 0], [9, 9]]}
    # Outside a shapes group `100%` is no default.
    flat = {
        "lumilang": 1,
        "id": "t",
        "root": {"type": "box", "children": [{"type": "box", "width": "100%", "at": [50, 50]}]},
    }
    assert lumilangopt.optimise(flat, ["defaults"])[0] == flat


def test_classes_nothing_names_go_and_twins_merge():
    out, report = lumilangopt.optimise(PASSES["classes"], ["classes"])
    assert set(out["classes"]) == {"big", "card", "dim", "lit"}
    assert report["passes"]["classes"] == {"unused": 1, "merged": 3}
    kids = out["root"]["children"]
    assert kids[1]["class"] == ["card", "dim", "lit"]  # panel is card's twin, glow lit's
    assert kids[2]["class"] == ["dim", "{on == 1 ? 'lit' : 'card'}"]
    assert kids[3]["when"]["compact"]["class"] == "lit" and kids[4]["class"] == ["big"]


def test_a_class_named_anywhere_else_is_neither_dropped_nor_renamed():
    doc = {
        "lumilang": 1,
        "id": "t",
        "classes": {"a": {"color": "fg"}, "b": {"color": "fg"}, "c": {"color": "muted"}},
        "components": {"chip": {"params": {"look": "c"}, "root": {"type": "label", "class": {"param": "look"}}}},
        "root": {
            "type": "col",
            "children": [{"type": "chip", "id": "x", "look": "b"}, {"type": "label", "class": "a"}],
        },
    }
    assert lumilangopt.optimise(doc, ["classes"])[0] == doc
    assert lumilangopt.optimise({**doc, "use": {}}, ["classes"])[0] == {**doc, "use": {}}


def test_lines_end_to_end_join():
    out, report = lumilangopt.optimise(PASSES["lines"], ["lines"])
    kids = out["root"]["children"][0]["children"]
    assert report["passes"]["lines"] == {"joined": 4}
    assert kids[0]["points"] == [[5, 10], [30, 40], [60, 15], [90, 45], [95, 20]]
    assert [k["class"] for k in kids] == ["thick", "thin", "faint", "thin", "thick"]  # another class: not joined


def test_a_line_that_moves_or_does_not_meet_is_kept():
    a = {"type": "line", "class": "s", "points": [[0, 0], [10, 10]]}
    moving = {"type": "line", "class": "s", "points": [[10, 10], ["{v}", 20]]}
    apart = {"type": "line", "class": "s", "points": [[11, 10], [20, 20]]}
    long_ = {"type": "line", "class": "s", "points": [[10, 10], *[[i, i] for i in range(11, 27)]]}
    for b in (moving, apart, long_, {**apart, "points": [[10, 10], [5, 5]], "id": "x"}):
        doc = _shapes(a, b)
        assert lumilangopt.optimise(doc, ["lines"])[0] == doc


def test_split_is_an_option_and_off():
    assert "split" not in lumilangopt.PASSES
    run = [{"type": "box", "hidden": "{on == 0}", "class": "c"} for _ in range(4)]
    doc = {
        "lumilang": 1,
        "id": "t",
        "root": {"type": "box", "children": [{"type": "shapes", "at": [50, 50], "children": [{"type": "box"}, *run]}]},
    }
    out, report = lumilangopt.optimise(doc, ["split"])
    groups = out["root"]["children"]
    assert len(groups) == 2 and groups[1]["hidden"] == "{on == 0}"
    assert all("hidden" not in k for k in groups[1]["children"]) and report["passes"]["split"]["groups"] == 1


@pytest.mark.parametrize("name", sorted(CORPUS))
def test_the_corpus_keeps_what_the_panel_and_ha_read(name):
    doc = CORPUS[name]
    before = json.dumps(doc)
    out, report = lumilangopt.optimise(doc)
    assert json.dumps(doc) == before  # the asked-for document is not touched
    assert report["bytes_out"] <= report["bytes_in"] == len(lumilangopt.compact(doc))
    assert lumilangopt.optimise(out)[0] == out  # a fixed point
    ids = lambda d: sorted(n["id"] for _w, n, _p in lumilangopt.all_nodes(d) if "id" in n)  # noqa: E731
    assert ids(out) == ids(doc)
    assert emit_verbs(out) == emit_verbs(doc) and state_keys(out) == state_keys(doc)
    comps = doc.get("components") or {}
    assert count_nodes(out["root"], out.get("components") or {}) == count_nodes(doc["root"], comps)


# --- on the panel ------------------------------------------------------------------------

BIG = {
    "lumilang": 1,
    "id": "d",
    "classes": {"used": {"color": "fg"}, "unused": {"color": "muted"}},
    "root": {"type": "col", "children": [{"type": "label", "class": "used", "text": "Hi"}]},
}


async def test_the_panel_gets_the_optimised_document_and_ha_keeps_the_asked_one(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    await panel.async_show(BIG)
    sent = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    assert sent == {**BIG, "classes": {"used": {"color": "fg"}}} and panel.screen["document"] == BIG
    diag = panel.diagnostics()["optimiser"]
    assert diag["enabled"] and diag["bytes_saved"] == diag["bytes_in"] - diag["bytes_out"] > 0
    assert diag["passes"] == {"classes": {"unused": 1}}
    # A resend sends the same text.
    await panel.async_resend()
    assert published(mqtt_mock, "dn/lumilang/doc")[-1][0] == lumilangopt.compact(sent)


async def test_the_switch_sends_documents_as_written_and_back(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    await panel.async_show(BIG)
    hass.config_entries.async_update_entry(panel_entry, options={**panel_entry.options, CONF_OPTIMISE: False})
    await hass.async_block_till_done()
    assert json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0]) == BIG
    assert panel.diagnostics()["optimiser"] == {"enabled": False, "bytes": len(lumilangopt.compact(BIG))}
    hass.config_entries.async_update_entry(panel_entry, options={**panel_entry.options, CONF_OPTIMISE: True})
    await hass.async_block_till_done()
    assert "unused" not in json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])["classes"]


async def test_the_switch_leaves_an_alert_on_the_glass(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    await panel.async_show(BIG)
    layered = {**BIG, "layers": [{"id": "alert", "root": {"type": "label", "text": "!"}}]}
    await panel.async_send(DN_DOC, await panel.async_doc_payload(layered), retain=True)
    count = len(published(mqtt_mock, "dn/lumilang/doc"))
    hass.config_entries.async_update_entry(panel_entry, options={**panel_entry.options, CONF_OPTIMISE: False})
    await hass.async_block_till_done()
    assert len(published(mqtt_mock, "dn/lumilang/doc")) == count  # the alert stays; the screen goes when it is shown


async def test_a_failing_optimiser_never_keeps_a_screen_off_the_glass(hass, mqtt_mock, panel_entry, monkeypatch):
    def boom(_doc):
        raise RuntimeError("bug")

    monkeypatch.setattr(lumilangopt, "optimise", boom)
    await panel_entry.runtime_data.async_show(BIG)
    assert json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0]) == BIG


# --- the board passes (display-fleet DEV-25's classes) ---------------------------------------

WIDE = frozenset({"regular", "wide", "landscape"})


def test_size_classes_come_from_the_announce_text():
    assert lumilangopt.size_classes("regular,landscape") == {"regular", "landscape"}
    assert lumilangopt.size_classes("") is None and lumilangopt.size_classes(None) is None
    assert lumilangopt.size_classes("round,someday") == {"round"}


def test_when_keeps_only_the_active_patches_and_folds_hidden():
    doc = {
        "lumilang": 1,
        "id": "t",
        "classes": {"k": {"color": "fg", "when": {"compact": {"color": "muted"}, "wide": {"color": "accent"}}}},
        "root": {
            "type": "col",
            "children": [
                {"type": "label", "text": "a", "hidden": True, "when": {"wide": {"hidden": False}}},
                {"type": "label", "text": "b", "when": {"compact": {"hidden": True}, "regular": {"gap": 1}}},
                # The later class wins, whatever order the patches are written in.
                {"type": "label", "text": "c", "when": {"landscape": {"hidden": True}, "wide": {"hidden": False}}},
                {"type": "label", "text": "d", "style": {"color": "fg", "when": {"round": {"color": "warn"}}}},
                {"type": "shapes", "children": [{"type": "box", "when": {"wide": {"hidden": True}, "round": {}}}]},
            ],
        },
    }
    out, report = lumilangopt.optimise(doc, ["notes"], WIDE)
    kids = {k.get("text", k["type"]): k for k in out["root"]["children"]}
    assert kids["a"] == {"type": "label", "text": "a", "hidden": False}
    assert kids["b"] == {"type": "label", "text": "b", "when": {"regular": {"gap": 1}}}
    assert "c" not in kids  # `landscape` comes after `wide`: hidden, so never built, so gone
    assert kids["d"]["style"] == {"color": "fg"}
    assert kids["shapes"]["children"][0] == {"type": "box", "when": {"wide": {"hidden": True}}}  # a group reads it raw
    assert out["classes"]["k"] == {"color": "fg", "when": {"wide": {"color": "accent"}}}
    assert report["passes"]["when"]["hidden_folded"] == 2


def test_an_instance_keeps_an_emptied_when_so_its_root_still_takes_it():
    doc = {
        "lumilang": 1,
        "id": "t",
        "components": {"chip": {"root": {"type": "label", "text": "x", "when": {"wide": {"hidden": True}}}}},
        "root": {"type": "col", "children": [{"type": "chip", "id": "c1", "when": {"compact": {"hidden": True}}}]},
    }
    out, _ = lumilangopt.optimise(doc, [], WIDE)
    assert out["root"]["children"][0]["when"] == {}
    assert out["components"]["chip"]["root"]["when"] == {"wide": {"hidden": True}}


def test_a_node_never_built_goes_unless_something_names_it():
    hidden = {"type": "col", "hidden": True, "children": [{"type": "label", "id": "inner", "text": "x"}]}
    doc = {
        "lumilang": 1,
        "id": "t",
        "root": {
            "type": "col",
            "children": [
                hidden,
                {"type": "label", "text": "y", "hidden": True},
                {"type": "label", "id": "named", "text": "z", "hidden": True},
                {"type": "label", "text": "inner"},  # a string naming the first one's child: it stays
                {"type": "repeat", "count": 2, "hidden": True, "children": [{"type": "label", "text": "r"}]},
                {"type": "shapes", "children": [{"type": "box", "hidden": True}]},
                {"type": "label", "text": "go", "on": {"tap": {"nav": "named"}}},
            ],
        },
    }
    out, report = lumilangopt.optimise(doc, [], WIDE)
    kept = out["root"]["children"]
    assert hidden in kept and {"type": "label", "text": "y", "hidden": True} not in kept
    assert any(k.get("id") == "named" for k in kept) and kept[-3]["type"] == "repeat"
    assert kept[-2]["children"] == [{"type": "box", "hidden": True}] and report["passes"]["hidden"] == {"removed": 1}


def test_no_classes_no_board_pass():
    doc = {"lumilang": 1, "id": "t", "root": {"type": "col", "children": [{"type": "label", "hidden": True}]}}
    out, report = lumilangopt.optimise(doc)
    assert out == doc and "when" not in report["passes"]


ANNOUNCED = {"display": {"w": 480, "h": 320, "dpi": 165, "shape": "rect", "classes": "regular,landscape"}}
BOARDED = {
    "lumilang": 1,
    "id": "d",
    "root": {
        "type": "col",
        "children": [
            {"type": "label", "text": "wide only", "hidden": True, "when": {"wide": {"hidden": False}}},
            {"type": "label", "text": "always"},
        ],
    },
}


async def test_the_board_pass_follows_the_classes_the_panel_announces(hass, mqtt_mock, panel_entry, announce):
    from .conftest import fire

    panel = panel_entry.runtime_data
    await panel.async_show(BOARDED)
    assert json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0]) == BOARDED  # no classes said: every patch goes
    fire(hass, "up/announce", {**announce, **ANNOUNCED})
    await hass.async_block_till_done()
    assert json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])["root"]["children"] == [
        {"type": "label", "text": "always"}
    ]
    assert panel.diagnostics()["optimiser"]["classes"] == ["landscape", "regular"]
    wide = {**ANNOUNCED["display"], "w": 800, "h": 480, "dpi": 133, "classes": "regular,wide,landscape"}
    count = len(published(mqtt_mock, "dn/lumilang/doc"))
    fire(hass, "up/announce", {**announce, "display": wide})
    await hass.async_block_till_done()
    sent = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    assert len(published(mqtt_mock, "dn/lumilang/doc")) == count + 1
    assert sent["root"]["children"][0] == {"type": "label", "text": "wide only", "hidden": False}
    assert panel.screen["document"] == BOARDED


def test_a_list_many_nodes_name_becomes_one_class_read_the_same_way():
    out, report = lumilangopt.optimise(PASSES["lists"], ["lists"])
    kids = out["root"]["children"]
    assert [k["class"] for k in kids[:4]] == ["m0"] * 4 and report["passes"]["lists"] == {"nodes": 4, "classes": 1}
    assert out["classes"]["m0"] == {
        "background-color": "warn",  # warm's, after chip's
        "border-radius": "1.5mm",
        "padding": "1mm",
        "color": "bg",
        "height": "9mm",
        "while": [
            {"state": "pressed", "background-color": "surface-3"},
            {"state": "pressed", "background-color": "accent"},
        ],
    }
    assert kids[4]["class"] == ["warm", "chip"] and kids[5]["class"][0] == "chip"  # named once; a condition


def test_a_list_with_a_class_that_ranks_its_own_patches_is_left():
    classes = {"a": {"color": "fg"}, "b": {"color": "muted", "when": {"wide": {"color": "warn"}}}}
    kids = [{"type": "label", "class": ["a", "b"], "text": str(i)} for i in range(5)]
    doc = {"lumilang": 1, "id": "t", "classes": classes, "root": {"type": "col", "children": kids}}
    assert lumilangopt.optimise(doc, ["lists"])[0] == doc
