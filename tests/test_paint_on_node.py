"""HA-101: colours and fonts an assistant writes on an element itself are drawn: they reach the panel in its `style`."""

from __future__ import annotations

import json
import re

import pytest

from custom_components.lumilang import write_out
from custom_components.lumilang.write_out import PAINT, SCRIPT, STYLED, WriteOutError, async_write_out, painted

from .conftest import published

LABEL = {"type": "label", "id": "t", "text": "Hi", "color": "accent", "font": "title"}


def screen(node: dict) -> dict:
    return {"lumilang": 1, "id": "s", "root": {"type": "col", "children": [node]}}


def test_the_words_are_the_vendored_checkers():
    """A paint key or an element the library learns fails here until this table has it."""
    import quickjs

    text, found = re.subn(
        r"var (\w+)=\{\$schema", r"var \1=globalThis.SCHEMA={$schema", SCRIPT.read_text("utf-8"), count=1
    )
    assert found == 1
    engine = quickjs.Context()
    engine.eval(text)
    defs = json.loads(engine.eval("JSON.stringify(SCHEMA)"))["$defs"]
    nodes = {k: set(v.get("properties", ())) for k, v in defs.items() if re.match("node_|shape_", k)}
    own = set().union(*nodes.values()) | {"when", "while"}
    assert set(defs["style"]["properties"]) - own == PAINT
    assert {kind.split("_", 1)[1] for kind, keys in nodes.items() if "style" in keys} == STYLED


@pytest.mark.parametrize(
    ("node", "style"),
    [
        (LABEL, {"color": "accent", "font": "title"}),
        ({**LABEL, "style": {"opacity": 0.5}}, {"color": "accent", "font": "title", "opacity": 0.5}),
        ({"type": "box", "background_color": "surface-3"}, {"background-color": "surface-3"}),
        ({"type": "arc", "value": 1, "from": 10, "to": 90}, {"from": 10, "to": 90}),
        ({"type": "spacer", "when": {"small": {"opacity": 0}}}, {"when": {"small": {"opacity": 0}}}),
    ],
)
async def test_paint_on_an_element_goes_into_its_style(hass, node, style):
    written = await async_write_out(hass, screen(node))
    drawn = written["root"]["children"][0]
    assert drawn["style"] == style and not set(drawn) & set(style) - {"when"}


@pytest.mark.parametrize(
    "node",
    [
        {"type": "label", "text": "x", "style": {"color": "accent"}},
        {"type": "slider", "id": "s", "value": 3, "min": 0, "max": 9},
        {"type": "mine", "id": "m", "color": "accent"},  # a component's own parameter
    ],
)
async def test_a_document_without_paint_on_an_element_is_sent_as_it_is(hass, node):
    document = screen(node)
    assert not painted(document) and await async_write_out(hass, document) is document


async def test_a_panel_gets_the_paint_in_the_style(hass, panel_entry, mqtt_mock):
    await panel_entry.runtime_data.async_show(screen(LABEL))
    sent = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    assert sent["root"]["children"][0]["style"] == {"color": "accent", "font": "title"}


async def test_where_the_paint_cannot_be_moved_the_screen_still_goes_and_an_ai_is_told(hass, monkeypatch, caplog):
    """A screen that showed without its colours keeps showing; whoever is writing one now hears why."""

    def broken(_text: str) -> str:
        raise WriteOutError("no engine")

    monkeypatch.setattr(write_out, "written_text", broken)
    document = screen(LABEL)
    assert await async_write_out(hass, document) is document
    assert "not drawn" in caplog.text
    with pytest.raises(WriteOutError):
        await async_write_out(hass, document, strict=True)
