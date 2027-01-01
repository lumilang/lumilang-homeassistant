"""HA-23: a tap's wait is drawn from `<key>.busy`, never the global `busy`."""  # @req HA-23

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.lumilang.lumilang import state_keys
from custom_components.lumilang.tiles import WHILE_CAP

from .conftest import ANNOUNCE, published
from .test_waits import _after, _busy, _patches, _show, _tap

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def announce() -> dict:
    return {**ANNOUNCE, "caps": [WHILE_CAP, "mdi", "tint_state"]}


async def test_a_tap_writes_the_busy_the_tile_reads(hass, mqtt_mock, panel_entry) -> None:
    hass.states.async_set("switch.fan", "off")
    async_mock_service(hass, "switch", "turn_on")
    await _show(hass, panel_entry, "switch.fan")
    screen = panel_entry.runtime_data.screen
    state = json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])
    await _tap(hass, "t0.tap")
    await _after(hass, 0.2)
    assert _busy(mqtt_mock) == [1] and "t0.busy" in state_keys(screen["document"])
    await _after(hass, 3)
    assert _busy(mqtt_mock)[-1] == 2
    # The screen the wire carried, for lumilang/test_ha_look.py's render of the wait (UPDATE_GOLDEN=1 rewrites it).
    record = {"document": screen["document"], "state": state, "patches": _patches(mqtt_mock)}
    text = json.dumps(record, indent=1, sort_keys=True) + "\n"
    if os.environ.get("UPDATE_GOLDEN"):
        (FIXTURES / "busy_own.json").write_text(text)
    assert (FIXTURES / "busy_own.json").read_text() == text, "run UPDATE_GOLDEN=1 pytest tests/test_busy_scope.py"
