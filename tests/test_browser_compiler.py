"""What the editor takes from this integration as files: the tables it lays tiles out by, and the compiled screens its
page tests read (frontend/test/drawn.json), so those tests see what `designs/compile` answers."""

from __future__ import annotations

from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys

from custom_components.lumilang import display as displays, theme as looks
from custom_components.lumilang.spec import SCROLLING, SPEC_SCHEMA, Grid, compile_spec
from custom_components.lumilang.websocket import layout

from .documents import FX, context

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts/browser_compiler.py"
DRAWN = ROOT / "frontend/test/drawn.json"
STATES = [s["entity_id"] for s in FX["states"]]
GRID = "light.hall light.desk sensor.hallway_temp sensor.humidity switch.coffee fan.ceiling light.kitchen_ceiling"


def test_data_json_is_this_trees_tables() -> None:
    run = subprocess.run([sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True, check=False)
    assert run.returncode == 0, run.stderr


def test_board_catalogue_fixture_is_the_boards_a_design_can_target() -> None:
    """frontend/perf/layouts.mjs fills every board of this file; it may not lag the catalogue."""
    assert json.loads((ROOT / "tests/fixtures/board_catalogue.json").read_text("utf-8")) == displays.catalogue()


def _answer(spec: dict, glass: displays.Display, page: int = 0) -> dict:
    full, ctx = SPEC_SCHEMA(spec), context(None)
    screen = compile_spec(full, glass, ctx, None, page, looks.message(None, "dark"))
    return layout(
        screen | {"full": full, "grid": Grid.for_display(glass), "ctx": ctx, "display": glass}, STATES.__contains__
    )


def _boxes(node: object) -> dict[str, list]:
    """A document's band and tiles, by id: [where its centre is, its height]."""
    if isinstance(node, list):
        return {k: v for n in node for k, v in _boxes(n).items()}
    if not isinstance(node, dict):
        return {}
    found = _boxes(list(node.values()))
    name = str(node.get("id"))
    return found | ({name: [node.get("at"), node.get("height")]} if name == "head" or name[1:].isdigit() else {})


def test_the_page_tests_read_what_the_integration_answers() -> None:
    plain = displays.BOARDS["dlc35010r"]
    grids = {}
    for name, glass in {**displays.BOARDS, "square_480": replace(plain, h=480)}.items():
        for title in ({}, {"title": "Workshop printer"}):
            tiles = [{"entity": e} for e in GRID.split()]
            got = _answer({"header": "title", "pages": [{**title, "tiles": tiles}]}, glass)
            document = got.pop("screen")["document"]
            grids[name + ("+title" if title else "")] = {
                "glass": {**glass.as_dict()},
                "titled": got.get("titled"),
                "rows_fit": got.get("rows_fit"),
                "laid": got["layout"][0],
                "boxes": _boxes(document),
            }
    lights = [{"entity": e} for e in STATES if e.startswith("light.")][:2]
    many = [e for e in STATES if e.split(".")[0] in ("switch", "light", "script", "scene")]
    one = {"pages": [{"tiles": [{"entity": "light.kitchen"}]}]}
    five = "light.kitchen_ceiling light.kitchen switch.coffee lock.front_door fan.ceiling"
    screens = {
        "one": ("dlc35010r", one, 0),
        "one small": ("esp32_2432s024", one, 0),
        "empty": ("dlc35010r", {"pages": [{"tiles": []}]}, 0),
        "two": ("dlc35010r", {"pages": [{"tiles": [{"entity": "light.kitchen"}, {"entity": "switch.coffee"}]}]}, 0),
        "many": (
            "esp32_8048s070c",
            {"pages": [{"tiles": [{"entity": many[i % len(many)], "size": "1x1"} for i in range(30)]}]},
            0,
        ),
        "two pages": (
            "dlc35010r",
            {"header": "title", "pages": [{"title": "A", "tiles": lights}, {"title": "B", "tiles": lights}]},
            1,
        ),
        **{
            kind: ("dlc35010r", {"layout": kind, "pages": [{"tiles": [{"entity": e} for e in five.split()]}]}, 0)
            for kind in SCROLLING
        },
    }
    docs = {}
    for name, (board, spec, page) in screens.items():
        got = _answer(spec, displays.BOARDS[board], page)
        screen = got["screen"]
        docs[name] = {
            "board": board,
            "tiles": spec["pages"][0]["tiles"],
            "laid": next(p for p in got["layout"] if p["page"] == screen["page"]),
            "state": screen["state"],
            "document": screen["document"],
        }
    text = json.dumps({"grids": grids, "screens": docs}, ensure_ascii=False, separators=(",", ":")) + "\n"
    if os.environ.get("UPDATE_DRAWN"):
        DRAWN.write_text(text, "utf-8")
    assert DRAWN.read_text("utf-8") == text, "stale: UPDATE_DRAWN=1 python -m pytest tests/test_browser_compiler.py"
