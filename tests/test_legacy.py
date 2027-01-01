"""Designs and documents written before the value language: a stored design's raw tile is taken to value strings once,
on load; a document or a new raw tile that still holds an old read form is refused, with where, never drawn as text."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
import voluptuous as vol

from custom_components.lumilang import draft, legacy
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import BASE_FORMAT, FIELDS, DesignStore, pages_of
from custom_components.lumilang.lumilang import LumiLangError
from custom_components.lumilang.spec import SPEC_SCHEMA

from .conftest import published

CORPUS = sorted((Path(__file__).parent / "fixtures").glob("designs_v[12].json"))
DESIGN = "d0a1b2c3d"


def _raw(spec: dict) -> list[dict]:
    return [
        t for p in pages_of(spec) for t in p.get("tiles") or [] if isinstance(t, dict) and t.get("tile") == "lumilang"
    ]


@pytest.mark.parametrize("corpus", CORPUS, ids=[p.stem for p in CORPUS])
async def test_a_stored_designs_raw_tile_is_taken_to_value_strings_on_load(hass, hass_storage, corpus) -> None:
    stored = json.loads(corpus.read_text("utf-8"))
    assert legacy.old_forms(stored["data"])  # the release wrote the old forms
    hass_storage[stored["key"]] = copy.deepcopy(stored)
    store = DesignStore(hass)
    await store.async_load()
    await hass.async_block_till_done()
    design = store.get(DESIGN)
    assert design["format"] == BASE_FORMAT
    assert [t["node"] for t in _raw(design["spec"])] == [{"type": "label", "text": "{k}"}]
    assert legacy.old_forms(design["spec"]) == []
    assert hass_storage[stored["key"]]["data"]["designs"][DESIGN]["format"] == BASE_FORMAT  # kept, so it is done once


async def test_a_saved_version_is_taken_to_value_strings_too(hass, hass_storage) -> None:
    stored = json.loads(CORPUS[-1].read_text("utf-8"))
    design = stored["data"]["designs"][DESIGN]
    hass_storage[stored["key"]] = copy.deepcopy(stored)
    old = {"rev": 1, "saved": "2026-01-01T00:00:00+00:00", **copy.deepcopy({k: design[k] for k in FIELDS})}
    key = f"{DOMAIN}.design_history"
    hass_storage[key] = {
        "version": 1,
        "minor_version": 1,
        "key": key,
        "data": {"designs": {DESIGN: {"versions": [old], "saves": 1}}},
    }
    store = DesignStore(hass)
    await store.async_load()
    version = await store.async_version(DESIGN, 1)
    assert legacy.old_forms(version["spec"]) == []
    assert [t["node"] for t in _raw(version["spec"])] == [{"type": "label", "text": "{k}"}]


def test_a_new_raw_tile_with_old_forms_is_refused_where_it_is() -> None:
    node = {"type": "col", "children": [{"type": "label", "text": {"$": "k"}}]}
    tile = {"tile": "lumilang", "node": node, "bindings": {"k": "sensor.outside"}, "actions": {}}
    with pytest.raises(vol.Invalid, match=r"old value forms at /children/0/text.*valuemigrate"):
        SPEC_SCHEMA({"tiles": [tile]})
    SPEC_SCHEMA({"tiles": [{**tile, "node": legacy.lower(tile["node"])}]})


async def test_a_document_with_old_forms_is_refused_not_drawn_as_text(hass, mqtt_mock, panel_entry) -> None:
    panel = panel_entry.runtime_data
    doc = {"lumilang": 1, "id": "d", "root": {"type": "label", "text": {"$": "t"}, "hidden": {"expr": "a > 1"}}}
    with pytest.raises(LumiLangError, match=r"old value forms at /root/text and 1 more.*valuemigrate"):
        await panel.async_show(doc)
    assert not published(mqtt_mock, "dn/lumilang/doc")
    await panel.async_show(legacy.lower(doc))
    assert json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])["root"]["text"] == "{t}"


def test_the_rewrite_is_the_migrators_and_holds_once_done() -> None:
    node = {
        "type": "col",
        "class": ["a", {"$": "tone", "gt": 0, "then": "lit"}],
        "checked": {"$": "on", "eq": 1},
        "hidden": {"$": "open", "eq": 0},
        "children": [
            {"type": "label", "text": [{"$": "temp", "step": 0.1}, " C"]},
            {"type": "slider", "id": "v", "value": {"$": "vol"}},
            {"type": "repeat", "count": 2, "binding": {"x": {"$": "levels"}}, "children": []},
            {"type": "arc", "value": {"$": "sp", "min": 5, "max": 30}},
        ],
    }
    out = legacy.lower(node)
    assert out["class"] == ["a", "{tone > 0 ? 'lit' : ''}"]
    assert out["checked"] == "{on == 1}" and out["hidden"] == "{open == 0}"
    assert out["children"][0]["text"] == "{fixed(temp, 1)} C"
    assert out["children"][1]["value"] == {"$": "vol"}  # a control writes it
    assert out["children"][2]["binding"] == {"x": {"$": "levels"}}
    assert out["children"][3]["value"] == {"$": "sp", "min": 5, "max": 30}  # a range stays as the engine reads it
    assert legacy.old_forms(out) == [] and legacy.lower(out) == out


def test_an_ais_rule_in_an_old_form_stays_beside_the_one_for_a_row_without_an_entry():
    """An AI may still write an old form in an answer.  @req HA-112"""
    assert draft._hidden_too({"expr": "l == 'Mill'"}, "i >= n_count") == "{i >= n_count || (l == 'Mill')}"
    assert draft._hidden_too({"$": "busy"}, "i >= n_count") == "{i >= n_count || (busy)}"
