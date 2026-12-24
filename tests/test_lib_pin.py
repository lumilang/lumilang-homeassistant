"""#157: the pinned `ha` library loads and a panel draws its tile; one that won't load is a repair and a line in
diagnostics.

custom_components/lumilang/vendor holds the pinned file as built from deps/lumilang.json (CI's library-pin job builds
it and checks that copy; scripts/lib_pin_check.py --refresh writes it)."""

from __future__ import annotations

from dataclasses import replace
import hashlib
import json
import logging
from pathlib import Path

from homeassistant.helpers import issue_registry as ir

from custom_components.lumilang import display as displays, library
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.diagnostics import async_get_config_entry_diagnostics
from custom_components.lumilang.library import (
    CAPS,
    ISSUE,
    LIB_HA_SHA256,
    LIB_HA_VERSION,
    LIBRARY,
    Library,
    async_start,
)
from custom_components.lumilang.spec import Context, compile_spec
from custom_components.lumilang.tiles import Entity

COPY = Path(__file__).parent.parent / "custom_components" / "lumilang" / "vendor"
PINNED = COPY / f"ha-{LIB_HA_VERSION}.lib.json"


def pinned() -> Library:
    """The pinned library, parsed as the integration parses it: refused unless it is the pinned bytes."""
    return Library.parse(PINNED.read_bytes())


def test_the_fixture_is_the_pinned_bytes() -> None:
    assert hashlib.sha256(PINNED.read_bytes()).hexdigest() == LIB_HA_SHA256
    assert [p.name for p in COPY.glob("ha-*.lib.json")] == [PINNED.name]  # --refresh keeps only the pinned one


def test_the_pinned_tile_takes_what_our_tiles_need() -> None:
    """library_tile hands it our state text, the name's clamp and the wait; without them every tile stays ours."""
    assert {"name", "icon", "tone", "note", "lines", "busy"} <= set(pinned().components["tile"]["params"])


def test_a_design_on_a_panel_that_draws_the_library_gets_its_tile() -> None:
    board = displays.BOARDS["dlc35010r"]
    ctx = Context({"switch.fan": Entity("switch.fan", "Fan", None, None, {"friendly_name": "Fan"})}, library=pinned())
    screen = compile_spec({"tiles": ["switch.fan"]}, replace(board, caps=board.caps | CAPS), ctx, "panel")
    doc = screen["document"]
    assert '"type": "ha_tile"' in json.dumps(doc["root"]) and "ha_tile" in doc["components"]
    assert {"ha_tile", "ha_ico", "ha_name", "ha_note"} <= set(doc["classes"])


async def test_a_library_that_does_not_load_is_a_repair_and_a_warning(hass, monkeypatch, caplog) -> None:
    async def refused(_hass):
        raise library.LibraryRefused("ha library 9.9.9: its sha256 is 00, pinned 11")

    monkeypatch.setattr(library, "async_load", refused)
    with caplog.at_level(logging.WARNING):
        await async_start(hass)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, ISSUE)
    assert issue is not None and "pinned 11" in issue.translation_placeholders["error"]
    assert "the ha library is not in use" in caplog.text


async def test_a_library_that_loads_clears_the_repair(hass, monkeypatch) -> None:
    severity = ir.IssueSeverity.WARNING
    ir.async_create_issue(hass, DOMAIN, ISSUE, is_fixable=False, severity=severity, translation_key=ISSUE)
    lib = pinned()

    async def ok(_hass):
        return lib

    monkeypatch.setattr(library, "async_load", ok)
    await async_start(hass)
    assert hass.data[LIBRARY] is lib and ir.async_get(hass).async_get_issue(DOMAIN, ISSUE) is None


async def test_diagnostics_say_whether_the_library_is_in_use_and_why_not(hass, mqtt_mock, panel_entry) -> None:
    hass.data.pop(LIBRARY, None)
    hass.data[library.LIBRARY_ERROR] = "ha library 2.4.0: missing"
    diag = await async_get_config_entry_diagnostics(hass, panel_entry)
    assert diag["library"] == {
        "version": LIB_HA_VERSION,
        "sha256": LIB_HA_SHA256,
        "in_use": False,
        "error": "ha library 2.4.0: missing",
    }
