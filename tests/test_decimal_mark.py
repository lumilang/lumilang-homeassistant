"""A thermostat's target is written with the decimal mark of Home Assistant's language.  @req HA-310"""

from __future__ import annotations

import json
from typing import Any

from homeassistant.core import HomeAssistant
import pytest

from custom_components.lumilang import display as displays
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS
from custom_components.lumilang.spec import Context, compile_spec
from custom_components.lumilang.tiles import COMPONENTS, MARK, MARKED, TEXTS, marked
from custom_components.lumilang.values import read, tenths

from .conftest import published
from .test_card import Card, _opened, home  # noqa: F401  the fixture
from .test_spec import CTX, _ok

GLASSES = {b["id"]: displays.BOARDS[b["id"]] for b in displays.catalogue()}
SPECS = {
    **{size: {"tiles": [{"entity": "climate.living", "size": size}]} for size in ("1x1", "2x1", "2x2")},
    "focus": {"layout": "flow", "tiles": ["climate.living"]},
}


def _document(spec: dict[str, Any], board: str, mark: str) -> dict[str, Any]:
    ctx = Context(CTX.entities, CTX.translations, CTX.temp_unit, {**TEXTS, "decimal": mark})
    screen = compile_spec(spec, GLASSES[board], ctx)
    _ok(screen)
    return screen["document"]


def _texts(v: Any) -> list[str]:
    if isinstance(v, dict):
        own = [v["text"]] if isinstance(v.get("text"), str) else []
        return own + [t for x in v.values() for t in _texts(x)]
    return [t for x in v for t in _texts(x)] if isinstance(v, list) else []


def _targets(document: dict[str, Any]) -> list[str]:
    """The texts that show a target the panel changes: those that read `sp`, `low` or `high`."""
    return [t for t in _texts(document) if any(k in t for k in ("sp}", "sp)", "low)", "high)", "sp,", "low,", "high,"))]


@pytest.mark.parametrize("board", GLASSES)
@pytest.mark.parametrize("shape", SPECS)
def test_every_size_has_the_languages_mark(shape: str, board: str) -> None:
    german = _targets(_document(SPECS[shape], board, ","))
    assert german
    assert all("," in t.replace(", 1)", "") and "fixed(" not in t and "{sp}" not in t for t in german)
    assert not [t for t in german if MARK in t]


@pytest.mark.parametrize("shape", SPECS)
def test_a_language_with_a_point_keeps_the_panels_own_number(shape: str) -> None:
    english = _targets(_document(SPECS[shape], "dlc35010r", "."))
    assert english and all(t.removesuffix(" °C") in (*MARKED, "{t0.sp}", read("t0.sp", 0.5)) for t in english)


def test_a_librarys_tile_keeps_its_own_text() -> None:
    own = {"root": {"type": "label", "text": "{sp}"}}
    got = marked({"components": {"climate": own, "ha.tile": own}}, ",")["components"]
    assert "climate" in COMPONENTS and "ha.tile" not in COMPONENTS
    assert got["ha.tile"] == own and "," in got["climate"]["root"]["text"]


def test_a_step_of_whole_degrees_has_no_mark() -> None:
    assert tenths("sp", ",", 1) == read("sp", 1) and tenths("sp", ".", 0.5) == read("sp", 0.5)


@pytest.mark.parametrize(("language", "marked"), [("de", True), ("en", False)])
async def test_a_dashboard_card_has_the_mark_in_the_target_and_both_ends(
    home: HomeAssistant,  # noqa: F811
    hass_ws_client: Any,
    language: str,
    marked: bool,
) -> None:
    home.config.language = language
    looks = {"hvac_modes": ["heat_cool", "off"], "min_temp": 7, "max_temp": 35, "supported_features": 442}
    looks |= {"friendly_name": "Hall", "temperature": None, "target_temp_low": 20.5, "target_temp_high": 24}
    home.states.async_set("climate.hall", "heat_cool", looks)
    _, document, state = await _opened(home, hass_ws_client, "heating", "climate.hall")
    shown = json.dumps(_targets(document))
    assert ("','" in shown) is marked and ("fixed(sp" in shown) is not marked and ("fixed(low" in shown) is not marked
    assert state["t0.aim"] == ("20,5–24 °C" if marked else "20.5–24 °C")


LAMP = {"supported_color_modes": ["brightness"], "brightness": 153, "friendly_name": "Lamp"}
HEATING = {"hvac_modes": ["heat", "off"], "min_temp": 7, "max_temp": 30, "target_temp_step": 0.5}
HOUSE = {
    "light.lamp": ("on", LAMP),
    "sensor.hall": ("21.5", {"unit_of_measurement": "°C", "friendly_name": "Hall"}),
    "sensor.damp": ("60", {"unit_of_measurement": "%", "friendly_name": "Damp"}),
    "climate.hall": ("heat", HEATING | {"temperature": 21.5, "current_temperature": 20.5, "friendly_name": "Hall"}),
}
HOUSE_TILES = [{"entity": e, "size": "1x1"} for e in HOUSE]


def _house(hass: HomeAssistant, language: str) -> None:
    hass.config.language = language
    for entity_id, (state, attributes) in HOUSE.items():
        hass.states.async_set(entity_id, state, attributes)


def _numbers(document: dict[str, Any], state: dict[str, Any]) -> set[str]:
    """What the glass writes of the house: the readings Home Assistant sends, and how the panel writes its own."""
    grids = [g for g in document["root"]["children"] if str(g.get("id")).startswith("grid")]
    says = [n["say"] for g in grids for n in g["children"] if "lvl" in str(n.get("say"))]
    sent = {v for k, v in state.items() if k.split(".")[-1] in ("num", "cur") and v}
    targets = "," if any("','" in t or "{','}" in t or "}," in t or ",{" in t for t in _targets(document)) else "."
    return sent | {"lamp " + t.split("2.55)}")[1][:2].strip("'") for t in says} | {"target " + targets}


SEEN = {
    "de": {"21,5", "60 %", "20,5", "lamp  %", "target ,"},
    "en": {"21.5", "60%", "20.5", "lamp %", "target ."},
}


@pytest.mark.parametrize("language", SEEN)
async def test_the_panel_and_the_preview_write_numbers_as_home_assistants_language(
    hass: HomeAssistant, mqtt_mock: Any, panel_entry: Any, hass_ws_client: Any, language: str
) -> None:
    """Also of a design saved while Home Assistant spoke the other one."""
    _house(hass, "en" if language == "de" else "de")
    design = {"name": "House", "spec": {"tiles": HOUSE_TILES}}
    saved = await hass.data[DESIGNS].async_create(design)
    _house(hass, language)
    await panel_entry.runtime_data.async_show_design(saved["id"])
    await hass.async_block_till_done()
    sent = {t: json.loads(published(mqtt_mock, t)[-1][0]) for t in ("dn/lumilang/doc", "dn/lumilang/state")}
    assert _numbers(*sent.values()) == SEEN[language]
    client = await hass_ws_client(hass)
    asked = {"design": {"pages": [{"tiles": HOUSE_TILES}]}, "board": "dlc35010r", "preview": True}
    await client.send_json_auto_id({"type": f"{DOMAIN}/designs/compile", **asked})
    screen = (await client.receive_json())["result"]["screen"]
    assert _numbers(screen["document"], {**screen["state"], **screen["values"]}) == SEEN[language]


@pytest.mark.parametrize("language", SEEN)
async def test_a_dashboard_card_writes_numbers_as_home_assistants_language(
    home: HomeAssistant,  # noqa: F811
    hass_ws_client: Any,
    language: str,
) -> None:
    _house(home, "en" if language == "de" else "de")
    saved = await home.data[DESIGNS].async_create({"name": "House", "spec": {"tiles": HOUSE_TILES}})
    _house(home, language)
    card = Card(await hass_ws_client(home))
    await card.open(screen=saved["id"])
    document, state = [await card.leaf(f"dn/lumilang/{k}") for k in ("doc", "state")]
    assert _numbers(document, state) == SEEN[language]
