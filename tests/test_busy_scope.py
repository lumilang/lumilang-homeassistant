"""HA-23: a tap's wait is drawn from `<key>.busy`, never the global `busy`."""  # @req HA-23

from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.lumilang.library import CAPS, LIBRARY
from custom_components.lumilang.lumilang import state_keys
from custom_components.lumilang.spec import compile_spec
from custom_components.lumilang.tiles import WHILE_CAP

from .conftest import ANNOUNCE, published
from .test_library_tiles import LIB, _glass
from .test_paging_fixtures import _cases
from .test_spec import CTX
from .test_waits import _after, _busy, _patches, _show, _tap

CASES = [c for c in _cases() if c["board"] in ("dlc35010r", "esp32_8048s070c", "esp32_2432s024")]
FIXTURES = Path(__file__).parent / "fixtures"


def _screen(case: dict, library) -> dict:
    glass = _glass(case["board"], CAPS | {WHILE_CAP})
    return compile_spec({"pages": case["pages"]}, glass, replace(CTX, library=library), "panel")


@pytest.mark.parametrize("library", [None, LIB], ids=["own tiles", "library tile"])
@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_document_reads_only_the_state_its_screen_declares(case: dict, library) -> None:
    screen = _screen(case, library)
    declared = set(screen["state"]) | set(screen["bindings"])
    unread = {k for k in state_keys(screen["document"]) - declared if not k.endswith(".busy")}  # a read-only chip's: 0
    assert unread == set()


@pytest.mark.parametrize("library", [None, LIB], ids=["own tiles", "library tile"])
def test_a_switch_tile_reads_its_own_busy(library) -> None:
    screen = _screen({"board": "dlc35010r", "pages": [{"tiles": ["switch.coffee"]}]}, library)
    assert "t0.busy" in state_keys(screen["document"]) and "busy" not in state_keys(screen["document"])


@pytest.fixture
def announce() -> dict:
    return {**ANNOUNCE, "caps": [WHILE_CAP, "mdi", "tint_state"]}


@pytest.mark.parametrize(
    ("library", "verb", "name"),
    [(None, "t0.tap", "busy_own"), (LIB, "t0.toggle", "busy_lib")],
    ids=["own tile", "library tile"],
)
async def test_a_tap_writes_the_busy_the_tile_reads(hass, mqtt_mock, panel_entry, library, verb, name) -> None:
    if library:
        hass.data[LIBRARY] = library
    hass.states.async_set("switch.fan", "off")
    async_mock_service(hass, "switch", "turn_on")
    await _show(hass, panel_entry, "switch.fan")
    screen = panel_entry.runtime_data.screen
    assert ("ha_tile" in screen["document"]["components"]) == bool(library)
    state = json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])
    await _tap(hass, verb)
    await _after(hass, 0.2)
    assert _busy(mqtt_mock) == [1] and "t0.busy" in state_keys(screen["document"])
    await _after(hass, 3)
    assert _busy(mqtt_mock)[-1] == 2
    # The screen the wire carried, for lumilang/test_ha_look.py's render of the wait (UPDATE_GOLDEN=1 rewrites it).
    record = {"document": screen["document"], "state": state, "patches": _patches(mqtt_mock)}
    text = json.dumps(record, indent=1, sort_keys=True) + "\n"
    if os.environ.get("UPDATE_GOLDEN"):
        (FIXTURES / f"{name}.json").write_text(text)
    assert (FIXTURES / f"{name}.json").read_text() == text, "run UPDATE_GOLDEN=1 pytest tests/test_busy_scope.py"
