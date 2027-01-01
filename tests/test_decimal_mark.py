"""A thermostat's target is written with the decimal mark of Home Assistant's language.  @req HA-310"""

from __future__ import annotations

import json
from typing import Any

from homeassistant.core import HomeAssistant
import pytest

from custom_components.lumilang import display as displays
from custom_components.lumilang.spec import Context, compile_spec
from custom_components.lumilang.tiles import COMPONENTS, MARK, MARKED, TEXTS, marked
from custom_components.lumilang.values import read, tenths

from .test_card import _opened, home  # noqa: F401  the fixture
from .test_spec import CTX, _ok

GLASSES = {b["id"]: displays.BOARDS[b["id"]] for b in displays.catalogue()}
SPECS = {
    **{size: {"tiles": [{"entity": "climate.living", "size": size}]} for size in ("1x1", "2x1", "2x2")},
    "focus": {"layout": "focus", "tiles": ["climate.living"]},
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
