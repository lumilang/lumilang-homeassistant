"""display-fleet HA-3: the editor's trailing new page is the editor's alone. A full design compiled for a panel holds
exactly the screens its tiles need, on every product board (the 2.4" and the round glasses one tile a screen)."""

from __future__ import annotations

import pytest

from custom_components.lumilang import display as displays, spec as specs
from custom_components.lumilang.tiles import Entity

from .test_spec import CTX

PRODUCTS = [b["id"] for b in displays.catalogue() if displays.BOARDS[b["id"]].touch]
SWITCH = Entity("switch.coffee", "Coffee", None, None, {"friendly_name": "Coffee"})


def _full(board: str) -> int:
    """How many 1x1 tiles fill one screen of `board` (no dots: one screen)."""
    d = displays.BOARDS[board]
    grid = specs.Grid.for_display(d)
    if grid.focus:
        return 1
    return grid.columns * grid.rows


@pytest.mark.parametrize("board", PRODUCTS)
@pytest.mark.parametrize("extra", [0, 1])
def test_a_full_design_compiles_to_no_empty_page(board: str, extra: int) -> None:
    ctx = specs.Context({**CTX.entities, SWITCH.entity_id: SWITCH}, CTX.translations)
    n = _full(board) + extra
    screen = specs.compile_spec(
        {"pages": [{"title": "Full", "tiles": ["switch.coffee"] * n}]}, displays.BOARDS[board], ctx
    )
    assert all(screen["placed"]), f"an empty screen on {board}"
    assert sum(len(p) for p in screen["placed"]) == n
    assert screen["pages"] == (1 if extra == 0 else 2) or specs.Grid.for_display(displays.BOARDS[board]).focus
