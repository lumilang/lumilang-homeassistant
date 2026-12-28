"""A design's look (styles.py): Standard, Material or Glass over every component, and the colours each derives."""

from __future__ import annotations

import copy
from dataclasses import replace
import json
from pathlib import Path

from homeassistant.setup import async_setup_component
import pytest

from custom_components.lumilang import display as displays, library, styles, theme as looks
from custom_components.lumilang.alerts import LAYER
from custom_components.lumilang.const import CONF_DISPLAY, CONF_LOOK, CONF_THEME, DOMAIN
from custom_components.lumilang.designs import spec_of
from custom_components.lumilang.lumilang import check_document, count_nodes
from custom_components.lumilang.spec import compile_spec
from custom_components.lumilang.themes import THEMES
from custom_components.lumilang.tiles import CLASSES, SHEET_EDGE

from .conftest import published
from .test_spec import CTX

ROOT = Path(__file__).resolve().parent.parent
FX = json.loads((ROOT / "tests/fixtures/browser_compiler.json").read_text())
THEMED = json.loads((ROOT / "tests/fixtures/look_themes.json").read_text())
BOARDS = [*displays.BOARDS]
EVERY = [k for k, d in FX["designs"].items() if not d.get("look")]
LOOKED = ("material", "glass")
DARK = looks.message(None, "dark")


def _ctx():
    import scripts.browser_compiler as bc

    return bc._context(FX, bc._lib())


CTX_FX = _ctx()


def _compile(design: str, look: str | None, board: str, caps: bool = True, colours=DARK, page: int = 0) -> dict:
    d = displays.BOARDS[board]
    if caps:
        d = replace(d, caps=frozenset(library.CAPS | {"mdi"}))
    spec = spec_of({**FX["designs"][design], **({"look": look} if look else {})})
    return compile_spec(spec, d, CTX_FX, None, page, colours)


def _walk(v):
    if isinstance(v, dict):
        yield v
        for x in v.values():
            yield from _walk(x)
    elif isinstance(v, list):
        for x in v:
            yield from _walk(x)


@pytest.mark.parametrize("design", EVERY)
def test_standard_is_the_compilers_output_unchanged(design):
    for board in ("dlc35010r", "esp32_8048s070c"):
        assert _compile(design, "standard", board) == _compile(design, None, board)


@pytest.mark.parametrize("look", LOOKED)
@pytest.mark.parametrize("board", BOARDS)
@pytest.mark.parametrize("caps", [True, False])
def test_every_component_compiles_in_each_look_within_the_panels_budget(look, board, caps):
    for design in ("every_kind", "weather_week", "sensor_history", "layout_bedside", "scripts", "layout_pages"):
        first = _compile(design, look, board, caps)
        for page in range(first["pages"]):
            screen = _compile(design, look, board, caps, page=page)
            doc = screen["document"]
            check_document(doc)
            assert count_nodes(doc["root"], doc.get("components") or {}) <= displays.BOARDS[board].nodes
            if look == "glass" and not displays.BOARDS[board].paper:
                wall = doc["root"]["children"][0]
                assert wall["id"] == "wall" and wall["cache"] is True and styles.GLOW_COMPONENT in doc["components"]


def test_a_look_names_tokens_only():
    allowed = {*looks.TOKENS, "accent_tint"}
    for style in LOOKED:
        for mode in ("dark", "light"):
            paint = [*_walk(styles.patches(style, mode)), *(p for _m, p in styles._inline(style, mode))]
            colours = [v for b in paint for k, v in b.items() if k.endswith("color") or k == "gradient-to"]
            assert set(colours) <= allowed, (style, mode)


def test_material_lights_the_whole_tile_and_recolours_its_text():
    spec = {"look": "material", "tiles": ["switch.coffee"]}
    doc = compile_spec(spec, displays.BOARDS["dlc35010r"], CTX)["document"]
    tile = doc["components"]["tile"]["root"]
    names = [n for n in _walk(tile) if n.get("class") in ("name", "state")]
    assert names and all(n["checked"] == tile["checked"] for n in names)
    assert doc["classes"]["tile"]["states"]["checked"] == {"background-color": "accent-container"}
    assert doc["classes"]["tile"]["border-radius"] == styles.RADIUS


def test_glass_cards_are_drawn_for_the_mode_they_are_worn_in():
    dark = _compile("kitchen", "glass", "dlc35010r", colours=looks.message(None, "dark"))["document"]["classes"]
    light = _compile("kitchen", "glass", "dlc35010r", colours=looks.message(None, "light"))["document"]["classes"]
    assert dark["tile"]["gradient-to"] != light["tile"]["gradient-to"]
    assert dark["tile"]["background-opacity"] < 100 and light["tile"]["border-width"] == 1


def test_a_sheet_keeps_its_edge_and_takes_the_looks_corners():
    for look in LOOKED:
        doc = _compile("every_kind", look, "dlc35010r")["document"]
        sheets = [
            n["style"]
            for n in _walk(doc.get("layers"))
            if isinstance(n.get("style"), dict) and "border-color" in n["style"]
        ]
        assert sheets and all(s["border-width"] == 1 and s["border-radius"] == styles.RADIUS for s in sheets)
        assert {s["border-color"] for s in sheets} == {"#9b9b9b"}  # `muted`, baked: the edge seen in every theme


def test_an_alert_wears_the_look_of_the_panel():
    rules = styles._inline("material", "dark")
    alert = {"root": {"type": "col", "style": {**SHEET_EDGE, "padding": "3mm"}}}
    assert styles.layer(alert, "material", "dark")["root"]["style"]["border-radius"] == styles.RADIUS
    assert styles.layer(alert, "standard", "dark") is alert and rules


def test_a_looks_colours_are_keyed_by_what_they_derive_from():
    key = styles.styled_key("lumen", "#5B8DEF", "dark", {"bg": "#000000", "accent": "#ffffff"})
    assert key == '["lumen","#5b8def","dark",{"accent":"#ffffff","bg":"#000000"}]'


# --- media --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("size", "component"), [("1x1", "media_compact"), ("2x1", "media"), ("2x2", "media_tall")])
def test_a_player_has_its_cover_what_plays_and_its_keys(size, component):
    screen = compile_spec(
        {"tiles": [{"entity": "media_player.speaker", "size": size}]}, displays.BOARDS["esp32_8048s070c"], CTX
    )
    node = next(n for n in _walk(screen["document"]["root"]) if n.get("id") == "t0")
    assert node["type"] == component
    root = screen["document"]["components"][component]["root"]
    ids = {n.get("id") for n in _walk(root)}
    assert "pp" in ids and ({"prev", "next"} <= ids) == (size != "1x1") and ("vol" in ids) == (size == "2x2")
    art = next(n for n in _walk(root) if n.get("type") == "image")
    assert art["src"] == {"$": "art"} and art["hidden"] == "{art_on == 0}"
    assert screen["bindings"]["t0.art"]["camera"] == "media_player.speaker"
    assert screen["actions"]["t0.pp"] == [
        {"action": "media_player.media_play_pause", "target": {"entity_id": "media_player.speaker"}}
    ]
    if size == "2x2":  # the panel holds the volume under the finger and reports it on release
        vol = next(n for n in _walk(root) if n.get("id") == "vol")
        assert vol["drag"]["x"]["set"] == "vol" and vol["on"] == {"drag-end": "vol"}


# --- the colours a look is sent in -----------------------------------------------------------------


async def test_a_look_is_sent_its_directions_colours_once_derived(hass, mqtt_mock, panel_entry, hass_ws_client):
    assert await async_setup_component(hass, "sun", {})
    panel = panel_entry.runtime_data
    hass.config_entries.async_update_entry(
        panel_entry, options={**panel_entry.options, CONF_THEME: "panel", CONF_LOOK: "glass"}
    )
    hass.states.async_set("light.kitchen", "on")
    await panel.async_show_spec({"tiles": ["light.kitchen"]})
    await hass.async_block_till_done()
    store = hass.data[THEMES]
    key = styles.styled_key("lumen", "", "dark")
    assert key in store.wanted  # not derived yet: the panel wears its own until the editor has
    lumen = THEMED["lumen-dark"]
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/themes/styled_wanted"})
    assert key in (await client.receive_json())["result"]["keys"]
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/themes/styled", "key": key, "pin": looks.PIN, "message": lumen, "shown": lumen["colors"]}
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    sent = [json.loads(p) for p, _r in published(mqtt_mock, "dn/lumilang/theme") if p]
    assert sent[-1] == lumen and key not in store.wanted
    doc = panel.screen["document"]
    assert doc["root"]["children"][0]["id"] == "wall"


async def test_a_looks_colours_are_checked_as_a_themes(hass, mqtt_mock, panel_entry, hass_ws_client):
    client = await hass_ws_client(hass)
    bad = copy.deepcopy(THEMED["enamel-dark"])
    del bad["colors"]["fg"]
    key = styles.styled_key("enamel", "", "dark")
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/themes/styled", "key": key, "pin": looks.PIN, "message": bad, "shown": bad["colors"]}
    )
    assert not (await client.receive_json())["success"]
    await client.send_json_auto_id(
        {"type": f"{DOMAIN}/themes/styled", "key": "nope", "pin": looks.PIN, "message": {}, "shown": {}}
    )
    assert not (await client.receive_json())["success"]


async def test_an_alert_on_a_material_panel_has_its_corners(hass, mqtt_mock, panel_entry):
    """On a 7" glass, where the alert is a sheet (a smaller one gives it the whole screen, which has no corners)."""
    panel = panel_entry.runtime_data
    options = {**panel_entry.options, CONF_LOOK: "material", CONF_DISPLAY: "esp32_8048s070c"}
    hass.config_entries.async_update_entry(panel_entry, options=options)
    hass.states.async_set("light.kitchen", "on")
    await panel.async_show_spec({"tiles": ["light.kitchen"]})
    await hass.services.async_call(DOMAIN, "alert", {"device_id": panel.device_id, "title": "Door"}, blocking=True)
    doc = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    layer = next(x for x in doc["layers"] if x["id"] == LAYER)
    assert layer["root"]["children"][0]["style"]["border-radius"] == styles.RADIUS


def test_the_compilers_own_classes_are_patched_in_their_states_form():
    own = styles.own("material", "dark", True)
    assert "states" not in own["tile"] and own["tile"]["while"][0]["state"] == "checked"
    assert styles.own("material", "dark", False)["tile"]["states"]["pressed"] == {"background-color": "surface-3"}
    assert CLASSES["tile"]["border-radius"] != own["tile"]["border-radius"]


def test_glass_on_e_paper_has_no_backdrop_and_no_gradient_where_colour_keeps_both():
    colour = _compile("kitchen", "glass", "dlc35010r")["document"]
    paper = _compile("kitchen", "glass", "nm-epd-420")["document"]
    assert colour["root"]["children"][0]["id"] == "wall" and colour["classes"]["tile"]["gradient-to"]
    assert paper["root"]["style"]["background-color"]
    assert not [n for n in _walk(paper) if n.get("id") == "wall" or n.get("type") == styles.GLOW_COMPONENT]
    assert not [c for c in paper["classes"].values() if "gradient-to" in c or "gradient-direction" in c]
    assert "wall" not in paper["classes"] and styles.GLOW_COMPONENT not in paper.get("components", {})


def test_glass_glows_are_soft_lights_where_the_panel_draws_fills():
    """@req HA-159"""
    board = displays.BOARDS["dlc35010r"]
    soft = replace(board, caps=frozenset({styles.SOFT_CAP}))
    for display, is_soft in ((board, False), (soft, True)):
        document = compile_spec({"tiles": ["light.a"], "look": "glass"}, display, CTX)["document"]
        wall = document["root"]["children"][0]
        assert [g["type"] for g in wall["children"]] == ["box" if is_soft else styles.GLOW_COMPONENT] * 3
        assert (styles.GLOW_COMPONENT in (document.get("components") or {})) is not is_soft
        assert document["classes"]["wall"].get("fill-dither", False) is is_soft
        if is_soft:
            assert {g["style"]["fill-glow"] for g in wall["children"]} == {100}
        check_document(document)
