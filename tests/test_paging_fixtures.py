"""Paging cases the editor's own layout must agree with, page for page (frontend/test/paging.test.ts).

The backend is the authority: this writes what spec.py makes for each case into fixtures/paging_cases.json
(UPDATE_GOLDEN=1) and checks the file is current; the editor's test runs its local layout on the same cases.
"""

from __future__ import annotations

from dataclasses import asdict
import json
import os
from pathlib import Path
import random

from custom_components.lumilang import display as displays
from custom_components.lumilang.spec import compile_spec

from .test_spec import CTX, ENTITIES, KITCHEN, MIXED, PROPERTY_TILES

FIXTURE = Path(__file__).parent / "fixtures" / "paging_cases.json"
BOARDS = ["dlc35010r", "esp32_8048s070c", "esp32_2432s024", "gc9a01", "nm-epd-420"]


def _cases() -> list[dict]:
    cases: list[dict] = []

    def add(name: str, pages: list[dict], boards: list[str] = BOARDS, layout: str | None = None) -> None:
        for board in boards:
            cases.append(
                {"name": f"{name} on {board}", "board": board, "pages": pages} | ({"layout": layout} if layout else {})
            )

    add("kitchen", [{"title": "Kitchen", "tiles": KITCHEN}])
    add("mixed", [{"title": "Home", "tiles": MIXED}])
    add("empty page then a split one", [{"title": "Scenes", "tiles": []}, {"title": "Kitchen", "tiles": KITCHEN}])
    add("four colour lights (sheets)", [{"tiles": [{"entity": "light.kitchen", "size": "2x1"}] * 4}])
    add("a tall shade", [{"tiles": [{"entity": "cover.shade", "size": "2x2"}, "switch.coffee"]}])
    for layout in ("scroll", "carousel", "focus"):
        add(f"kitchen as {layout}", [{"title": "Kitchen", "tiles": KITCHEN}], layout=layout)
        add(f"mixed as {layout}", [{"title": "Home", "tiles": MIXED}], layout=layout)
    for layout in ("hero", "list", "split", "sections"):  # HA-7
        add(f"mixed as {layout}", [{"title": "Home", "tiles": MIXED}], layout=layout)
    for layout in ("split", "sections"):
        add(f"kitchen as {layout}", [{"title": "Kitchen", "tiles": KITCHEN}], layout=layout)
        # the 2.4"'s node budget cuts a scroller, and the widget pool fourteen sections tiles with the time's header;
        # once with one player: two compact players' covers and keys take the page past the pool's budget.
        # The editor's own layout leaves the budget to the compile.
        twice = MIXED + [t for t in MIXED if not str(t).startswith("media_player.")]
        twice = twice if layout == "split" else twice[:13]
        add(f"twice mixed as {layout}", [{"title": "Home", "tiles": twice}], BOARDS[:2], layout)
    add(
        "a layout a page",
        [
            {"title": "List", "tiles": KITCHEN, "layout": "list"},
            {"title": "Split", "tiles": MIXED, "layout": "split"},
            {"title": "Sections", "tiles": [*KITCHEN[:3], *MIXED[:4]], "layout": "sections"},
            {"title": "Empty", "tiles": [], "layout": "split"},
            {"title": "Grid", "tiles": KITCHEN},
        ],
    )
    add("many pages (the count)", [{"tiles": ["switch.coffee"] * 12}], ["esp32_2432s024", "dlc35010r"])
    add("mixed as bedside", [{"title": "Home", "tiles": MIXED}], layout="bedside")  # HA-47
    add("bedside beside a grid", [{"tiles": KITCHEN[:2], "layout": "bedside"}, {"tiles": KITCHEN}, {"tiles": []}])
    add(
        "2x1 keys on a focus page",
        [{"tiles": [{"entity": "light.kitchen", "size": "2x1"}, "switch.coffee"]}],
        layout="focus",
    )
    for seed in range(8):
        rng = random.Random(seed)
        tiles = [rng.choice(PROPERTY_TILES) for _ in range(rng.randint(3, 14))]
        add(f"seed {seed}", [{"tiles": tiles}], ["dlc35010r", "esp32_8048s070c", "esp32_2432s024"])
    return cases


def _expected(case: dict) -> dict:
    display = displays.BOARDS[case["board"]]
    spec = {"pages": case["pages"]} | ({"layout": case["layout"]} if "layout" in case else {})
    screen = compile_spec(spec, display, CTX)
    return {
        "pages": [[t["index"] for t in p] for p in screen["placed"]],
        "rows": {str(t["index"]): t["rows"] for p in screen["placed"] for t in p},
        "short": sorted(t["index"] for p in screen["placed"] for t in p if t.get("short")),
        "dots": screen["dots"],
    }


def _document() -> dict:
    boards = {b: asdict(displays.BOARDS[b]) | {"caps": []} for b in BOARDS}
    states = {e: {"entity_id": e, "state": "on", "attributes": dict(x.attributes)} for e, x in ENTITIES.items()}
    return {
        "note": "Written from spec.py by tests/test_paging_fixtures.py (UPDATE_GOLDEN=1); the editor checks it.",
        "boards": boards,
        "states": states,
        "cases": [case | {"expect": _expected(case)} for case in _cases()],
    }


def test_the_paging_fixtures_are_current():
    doc = json.loads(json.dumps(_document()))
    if os.environ.get("UPDATE_GOLDEN"):
        FIXTURE.write_text(json.dumps(doc, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    assert doc == json.loads(FIXTURE.read_text()), "run UPDATE_GOLDEN=1 pytest tests/test_paging_fixtures.py"
