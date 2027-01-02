#!/usr/bin/env python3
"""Every screen a round board can get, for frontend/perf/roundfit.mjs to draw and hold inside the glass, and full pages
of the others, whose tiles are as low as they get: no text there is cut.  @req HA-99 @req HA-211

    python scripts/round_fit.py OUT && node frontend/perf/roundfit.mjs OUT

Each round board of display.py's table, and the 2.1" one a panel announces itself, gets each test entity
(tests/test_spec.py's) as a tile of each size with a LONG name, the clock in each of its sizes, and the dots of 2 to 12
pages. The panel's time is set. Every binding reads its default, but a blank text reads SAMPLE and a forecast a week of
days, so what a screen shows when it has data is drawn. OUT holds the
documents and screens.json, one entry per screen: name, document, size, dpi, state.
"""

from __future__ import annotations

import argparse
from datetime import date, timedelta
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from custom_components.lumilang import asking, display, forecast  # noqa: E402
from custom_components.lumilang.spec import compile_spec  # noqa: E402
from custom_components.lumilang.tiles import SIZES  # noqa: E402
from tests.test_spec import CTX, ENTITIES  # noqa: E402

TRANSLATIONS = ROOT / "custom_components" / "lumilang" / "translations"
SAMPLE = "21.5"
LONG = "Garden house front door lamp"  # longer than any glass here is wide
BOARDS = {k: b for k, b in display.BOARDS.items() if b.shape == "round"}
BOARDS |= {"round_21": display.Display(480, 480, 229, "round", nodes=200)}
FLAT = {k: b for k, b in display.BOARDS.items() if b.shape != "round"}
FLAT |= {"wall_96": display.Display(1280, 800, 96), "wall_149": display.Display(1280, 800, 149)}
FLAT |= {"card": display.Display(331, 376, 119, nodes=200, card="pages")}  # a dashboard card of six rows
TWO_LINES = "Temperature upstairs"  # a name that takes a second line on a narrow tile
TIME = {"g.time.valid": 1, "g.time.hour": 20, "g.time.minute": 48}
DRAWN = {"type": "box", "width": "fill", "height": "fill", "style": {"background-color": "accent"}}  # somebody's own
TODAY = date(2026, 10, 5)
WEEK = [
    {"datetime": f"{TODAY + timedelta(days=day)}T10:00:00+00:00", "condition": "rainy", "temperature": 12 + day}
    | {"templow": 4 + day % 3}
    for day in range(forecast.MAX_DAYS)
]


def state_of(bindings: dict) -> dict:
    """What the screen draws with data: the defaults, a blank text SAMPLE, a forecast WEEK."""
    state = {}
    for key, binding in bindings.items():
        if "forecast" in binding and "part" in binding:
            days = forecast.parts(WEEK, binding["days"], TODAY, binding.get("names"), binding.get("map"))
            state[key] = days[binding["part"]]
        elif "default" in binding:
            state[key] = SAMPLE if binding["default"] in ("", forecast.DASH) else binding["default"]
    return state


def timed(document: dict) -> str:
    """The document on a panel that has the time."""
    return json.dumps(document | ({"globals": {**document["globals"], **TIME}} if "globals" in document else {}))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    out = parser.parse_args().out
    out.mkdir(parents=True, exist_ok=True)
    screens = []
    for board_id, board in BOARDS.items():
        for pages in (2, 4, 5, 6, 7, 8, 9, 12):
            tile = {"entity": "switch.coffee", "name": LONG}
            screen = compile_spec({"pages": [{"tiles": [tile]}] * pages}, board, CTX)
            (out / f"{board_id}.pages.{pages}.lumi.json").write_text(timed(screen["document"]))
            for shown in {0, 1, pages // 2, pages - 1}:
                state = state_of(screen["bindings"]) | screen["state"] | {"page": shown}
                about = {
                    "name": f"{board_id}.page {shown + 1} of {pages}",
                    "doc": f"{board_id}.pages.{pages}.lumi.json",
                }
                screens.append({**about, "size": f"{board.w}x{board.h}", "dpi": board.dpi, "state": state})
        for shown in ({"tile": "clock"}, *({"entity": entity_id} for entity_id in ENTITIES)):
            for size in SIZES:
                name = f"{board_id}.{shown.get('entity', 'clock')}.{size}"
                screen = compile_spec(
                    {"tiles": [{**shown, "size": size} | ({"name": LONG} if "entity" in shown else {})]}, board, CTX
                )
                (out / f"{name}.lumi.json").write_text(timed(screen["document"]))
                size_px = f"{board.w}x{board.h}"
                state = state_of(screen["bindings"]) | screen["state"]
                screens.append(
                    {"name": name, "doc": f"{name}.lumi.json", "size": size_px, "dpi": board.dpi, "state": state}
                )
        drawn = {"tile": "lumilang", "node": DRAWN, "size": "2x2"}
        for name, spec in {
            "title": {"header": "title", "pages": [{"title": LONG, "tiles": [{"entity": "switch.coffee"}]}]},
            "drawing": {"tiles": [drawn]},
            "drawing without a header": {"header": "none", "tiles": [drawn]},
        }.items():
            screen = compile_spec(spec, board, CTX)
            (out / f"{board_id}.{name}.lumi.json").write_text(timed(screen["document"]))
            about = {
                "name": f"{board_id}.{name}",
                "doc": f"{board_id}.{name}.lumi.json",
                "state": state_of(screen["bindings"]),
            }
            screens.append({**about, "size": f"{board.w}x{board.h}", "dpi": board.dpi})
        for language in ("en", "de"):  # Home Assistant's own question before a door opens (HA-103), and its refusals
            said = json.loads((TRANSLATIONS / f"{language}.json").read_text("utf-8"))["config_panel"]["text"]
            name, more = "The front door of the garden house", said["ask_reaches"].replace("{names}", "Garage, Gate")
            for kind, words in {
                "short": asking.Words("Garage", "", said["ask_open"], said["ask_cancel"], said["ask_head"]),
                "name": asking.Words(name, "", said["ask_unlock"], said["ask_cancel"], said["ask_head"]),
                "more": asking.Words(name, more, said["ask_disarm"], said["ask_cancel"], said["ask_head"]),
                "remote": asking.Words(name, said["ask_remote"], "", said["ask_close"]),
                "outside": asking.Words(name, said["ask_outside"], "", said["ask_close"]),
            }.items():
                called = f"{board_id}.question.{kind}.{language}"
                (out / f"{called}.lumi.json").write_text(json.dumps(asking.document(words, board, "0" * 16)))
                size_px = f"{board.w}x{board.h}"
                screens.append(
                    {"name": called, "doc": f"{called}.lumi.json", "size": size_px, "dpi": board.dpi, "state": {}}
                )
    for board_id, board in FLAT.items():
        for size in SIZES:
            tiles = [{"entity": entity_id, "size": size, "name": TWO_LINES} for entity_id in ENTITIES]
            n, pages = 0, 1
            while n < pages:
                screen = compile_spec({"layout": "flow", "pages": [{"tiles": tiles}]}, board, CTX, page=n)
                name, pages = f"{board_id}.full.{size}.{n}", screen["pages"]
                (out / f"{name}.lumi.json").write_text(timed(screen["document"]))
                about = {"name": name, "doc": f"{name}.lumi.json", "shape": "rect", "dpi": board.dpi}
                state = state_of(screen["bindings"]) | screen["state"]
                screens.append({**about, "size": f"{board.w}x{board.h}", "state": state})
                n += 1
    (out / "screens.json").write_text(json.dumps(screens))
    print(f"{len(screens)} screens in {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
