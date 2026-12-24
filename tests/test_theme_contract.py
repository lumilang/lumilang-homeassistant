"""The theme message carries only what the panel's theme contract lets a server set (display-fleet #1440, UI-61)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from custom_components.lumilang import theme as looks

# lumilang-tools packages/lumilangcheck/theme-contract.json at lumilang-tools@11f51bf (v2), byte for byte: refresh by
# copying.
CONTRACT = json.loads((Path(__file__).parent / "fixtures" / "theme-contract.json").read_text())
KEYS = CONTRACT["contracts"]["theme"]["keys"]
COLOURS = {k for k, t in CONTRACT["tokens"].items() if t["type"] == "color"}
SETTABLE = {k for k in COLOURS if CONTRACT["tokens"][k].get("settable")}


def test_mapping_fills_settable_tokens() -> None:
    assert set(looks.MAPPING) <= SETTABLE
    assert set(looks.TINTED) <= COLOURS


@pytest.mark.parametrize("mode", ["dark", "light"])
def test_message_is_the_contracts(mode: str) -> None:
    msg = looks.message(None, mode)
    assert set(msg) <= set(KEYS)
    assert msg["mode"] in KEYS["mode"]
    assert set(msg["colors"]) <= SETTABLE


def test_a_pre_contract_panel_gets_tokens_or_hex() -> None:
    """palette() rewrites a document's colours for a panel that cannot take the message: into a token or #rrggbb."""
    for look in looks.THEMES:
        for value in looks.palette(look, looks.look_message(look, None, looks.message(None))).values():
            got = value["background-color"] if isinstance(value, dict) else value
            assert got in COLOURS or (got.startswith("#") and len(got) == 7), (look, value)
