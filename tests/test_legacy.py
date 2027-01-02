"""A document or a new raw tile that still holds a read form from before the value language is refused, with where,
never drawn as text. What a saved design held of it is test_from_0_4_11.py's."""

from __future__ import annotations

import json

import pytest
import voluptuous as vol

from custom_components.lumilang import draft
from custom_components.lumilang.lumilang import LumiLangError
from custom_components.lumilang.spec import SPEC_SCHEMA

from .conftest import published


def test_a_new_raw_tile_with_old_forms_is_refused_where_it_is() -> None:
    node = {"type": "col", "children": [{"type": "label", "text": {"$": "k"}}]}
    tile = {"tile": "lumilang", "node": node, "bindings": {"k": "sensor.outside"}, "actions": {}}
    with pytest.raises(vol.Invalid, match=r"old value forms at /children/0/text.*valuemigrate"):
        SPEC_SCHEMA({"tiles": [tile]})
    SPEC_SCHEMA({"tiles": [{**tile, "node": node | {"children": [{"type": "label", "text": "{k}"}]}}]})


async def test_a_document_with_old_forms_is_refused_not_drawn_as_text(hass, mqtt_mock, panel_entry) -> None:
    panel = panel_entry.runtime_data
    doc = {"lumilang": 1, "id": "d", "root": {"type": "label", "text": {"$": "t"}, "hidden": {"expr": "a > 1"}}}
    with pytest.raises(LumiLangError, match=r"old value forms at /root/text and 1 more.*valuemigrate"):
        await panel.async_show(doc)
    assert not published(mqtt_mock, "dn/lumilang/doc")
    await panel.async_show({**doc, "root": {"type": "label", "text": "{t}", "hidden": "{a > 1}"}})
    assert json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])["root"]["text"] == "{t}"


def test_an_ais_rule_in_an_old_form_stays_beside_the_one_for_a_row_without_an_entry():
    """An AI may still write an old form in an answer.  @req HA-112"""
    assert draft._hidden_too({"expr": "l == 'Mill'"}, "i >= n_count") == "{i >= n_count || (l == 'Mill')}"
    assert draft._hidden_too({"$": "busy"}, "i >= n_count") == "{i >= n_count || (busy)}"
