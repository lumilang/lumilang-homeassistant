"""The editor's own compiler (frontend/src/compile) against this integration's: its tables, and the parity goldens.

    python scripts/browser_compiler.py                 # write frontend/src/compile/data.json
    python scripts/browser_compiler.py --check         # exit 1 unless data.json is what this tree's compiler makes
    python scripts/browser_compiler.py --parity DIR    # write DIR/<design>.json: what designs/compile answers

The editor builds a page's document in the browser so an edit reaches the glass without a round trip (display-fleet
HA-1); the Python compiler stays the authority for saves, panels and live values. data.json is the Python compiler's
tables (components, classes, icons, looks, texts), so only its logic is ported. The goldens are what `designs/compile`
answers for every fixture design (tests/fixtures/browser_compiler.json) on every board, page by page, for each glass:
CI's `parity` job has frontend/test/parity.test.ts require the browser's answer to equal them, the document byte for
byte as the editor sends it (JSON.stringify of the parsed answer). They are made in CI, not kept: ~16 MB.
"""

from __future__ import annotations

import argparse
from dataclasses import replace
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from custom_components.lumilang import (  # noqa: E402
    agenda,
    alarm_panel,
    daylight,
    display as displays,
    document as documents,
    forecast,
    history,
    icons,
    library,
    robot,
    spec as specs,
    styles,
    theme as looks,
    tiles,
    todo,
    vector_icons,
)
from custom_components.lumilang.bindings import SOURCES, convert, parse_bindings  # noqa: E402
from custom_components.lumilang.designs import spec_of  # noqa: E402
from custom_components.lumilang.websocket import layout  # noqa: E402
from custom_components.lumilang.wiring import offers_table  # noqa: E402

DATA = ROOT / "frontend/src/compile/data.json"
FIXTURES = ROOT / "tests/fixtures/browser_compiler.json"
LIB_FIXTURE = ROOT / f"custom_components/lumilang/vendor/ha-{library.LIB_HA_VERSION}.lib.json"  # the pinned one


def data() -> dict[str, Any]:
    """The Python compiler's tables, as the browser's reads them."""
    return {
        "tiles": {
            "KINDS": tiles.KINDS,
            "ALIASES": tiles.ALIASES,
            "SIZES": tiles.SIZES,
            "NO_ENTITY": tiles.NO_ENTITY,
            "TOGGLE_DOMAINS": tiles.TOGGLE_DOMAINS,
            "BUTTON_DOMAINS": tiles.BUTTON_DOMAINS,
            "OWN_KIND": tiles.OWN_KIND,
            "TONES": tiles.TONES,
            "TONE": tiles.TONE,
            "CODE_DIGITS": tiles.CODE_DIGITS,
            "ROBOT_KEYS": {d: [list(k[:3]) for k in v] for d, v in robot.KEYS.items()},
            "ROBOT_PARTS": list(robot.PARTS),
            "ALARM_VERBS": [list(v) for v in (*tiles.ALARM_VERBS, tiles.ALARM_DISARM)],
            "ALARM_PARTS": list(alarm_panel.PARTS),
            "DASH": forecast.DASH,
            "MAX_OPTIONS": tiles.MAX_OPTIONS,
            "KELVIN": tiles.KELVIN,
            "HUES": tiles.HUES,
            "TEXTS": tiles.TEXTS,
            "CLASSES": tiles.CLASSES,
            "WHILE_CLASSES": tiles.WHILE_CLASSES,
            "BUSY_LOOKS": tiles.BUSY_LOOKS,
            "RUN_LOOKS": tiles.RUN_LOOKS,
            "RUN_COMPONENTS": sorted(tiles.RUN_COMPONENTS),
            "WAIT_KINDS": tiles.WAIT_KINDS,
            "COMPONENTS": tiles.COMPONENTS,
            "MARKED": tiles.MARKED,
            "MARK": tiles.MARK,
            "ROWS": tiles.ROWS,
            "ROUNDS": tiles.ROUNDS,
            "BESIDE_MM": tiles.BESIDE_MM,
            "MEDIA_KEYS": tiles.MEDIA_KEYS,
            "TIMER_KEYS": tiles.TIMER_KEYS,
            "SLIDER_SHARE": tiles.SLIDER_SHARE,
            "NAME_MIN_MM": tiles.NAME_MIN_MM,
            "CHIP_MM": tiles.CHIP_MM,
            "NAME_TWO_LINES_PX": tiles.NAME_TWO_LINES_PX,
            "LABEL_PX": tiles.LABEL_PX,
            "ROW_INNER_MM": tiles.ROW_INNER_MM,
            "READING_PX": tiles.READING_PX,
            "GLYPH_EM": tiles.GLYPH_EM,
            "NAME_EM": tiles.NAME_EM,
            "WEEK": tiles.WEEK,
            "FORECAST_PARTS": forecast.PARTS,
            "MAX_DAYS": forecast.MAX_DAYS,
            "HISTORY_PARTS": history.CARD,
            "HISTORY_HALF": history.HALF,
            "HISTORY_NEXT": history.NEXT,
            "CHARTS": history.CHARTS,
            "CHART_PARTS": history.CHART_PARTS,
            "CHART_CLASSES": tiles.CHART_CLASSES,
            "CHART_COMPONENTS": tiles.CHART_COMPONENTS,
            "CARD_DOMAINS": tiles.CARD_DOMAINS,
            "SUN_SLOTS": daylight.SLOTS,
            "TODO_ROWS": list(tiles.TODO_ROWS),
            "TODO_PARTS": list(todo.PARTS),
            "TODO_UPDATE_ITEM": todo.UPDATE_ITEM,
            "CARDS": specs.CARDS,
            "SOURCE_KEYS": list(SOURCES),
            "AGENDA_HOURS": agenda.DEFAULT_HOURS,
            "MODE_KEY_MM": tiles.MODE_KEY_MM,
            "WHILE_CAP": tiles.WHILE_CAP,
            "COVER_RAILS": tiles._COVER_RAILS,
            "UNIT_LADDERS": tiles.UNIT_LADDERS,
            "LEVELS": tiles.LEVELS,
            "OPTIONAL_PARTS": tiles.OPTIONAL_PARTS,
            "LOCK_OPEN": tiles.LOCK_OPEN,
            "LEVEL_TEXT": tiles.LEVEL_TEXT,
            "THERMOSTATS": tiles.THERMOSTATS,
            "FIT_BIG": tiles.FIT_BIG,
            "FIT_SMALL": tiles.FIT_SMALL,
            "ARM": tiles._ARM,
            "SHEET_EDGE": tiles.SHEET_EDGE,
            "SHEET_FILL": tiles.SHEET_FILL,
            "CAMERA": {
                "PACE": tiles.CAMERA_PACE,
                "FULL_PACE": tiles.CAMERA_FULL_PACE,
                "STAND": tiles.PICTURE_STAND_SECONDS,
                "LINE_PX": tiles.CAMERA_LINE_PX,
                "WIDE_MM": tiles.CAMERA_WIDE_MM,
                "TILE_PAD_MM": tiles.TILE_PAD_MM,
                "COMPONENTS": tiles.CAMERA_COMPONENTS,
                "STILL": tiles.STILL,
                "SHAPE": tiles.CAMERA_SHAPE,
                "LARGER": tiles.CAMERA_LARGER,
                "CUT": tiles.CAMERA_CUT,
                "SHEET_PAD_MM": tiles.SHEET_PAD_MM,
                "SHEET_GAP_MM": tiles.SHEET_GAP_MM,
                "SHEET_KEY_MM": tiles.SHEET_KEY_MM,
            },
        },
        "wiring": offers_table(),
        "icons": {
            "FACE": icons.FACE,
            "GAP_LEFT": icons.GAP_LEFT,
            "GLYPHS": icons.GLYPHS,
            "MDI": icons.MDI,
            "DOMAIN_ICON": icons.DOMAIN_ICON,
            "DEVICE_CLASS_ICON": icons.DEVICE_CLASS_ICON,
            "WEATHER_ICON": icons.WEATHER_ICON,
            "MDI_SUBSET": sorted(icons.MDI_SUBSET),
            "MDI_NEAR": icons.MDI_NEAR,
            "DOMAIN_MDI": icons.DOMAIN_MDI,
            "DEVICE_CLASS_MDI": icons.DEVICE_CLASS_MDI,
            "WEATHER_MDI": icons.WEATHER_MDI,
            "PH_MDI": icons._PH_MDI,
        },
        "vector": {
            "NATIVE": vector_icons.NATIVE,
            "VIEW": vector_icons.VIEW,
            "PLACE": sorted(vector_icons._PLACE),
            "BACK": sorted(vector_icons._BACK),
            "TAKEN": sorted(vector_icons._TAKEN),
            "PAINT": sorted(vector_icons._PAINT),
            "HEAP_FEW": vector_icons.HEAP_MOST[False],
            "HEAP_MANY": vector_icons.HEAP_MOST[True],
        },
        "looks": {
            "THEMES": looks.THEMES,
            "DEFAULT_THEME": looks.DEFAULT_THEME,
            "HA_LOOKS": looks.HA_LOOKS,
            "BUILTIN": looks._BUILTIN,
            "BUILTIN_MODE": looks._BUILTIN_MODE,
            "MAPPING": looks.MAPPING,
            "TINTED": looks.TINTED,
            "TINT_OPACITY": looks.TINT_OPACITY,
            "HAIRLINE": looks._HAIRLINE,
        },
        "spec": {
            k: getattr(specs, k)
            for k in (
                "FEATURES",
                "PAD",
                "GAP",
                "ROW_H",
                "HEADERS",
                "BAND_INSET",
                "HEAD_FONTS",
                "TITLE_AIRS",
                "SCROLL_LANE",
                "HEADER_CLASS",
                "CHROME",
                "STATUS",
                "TILE_PAD",
                "EDGE_ZONE",
                "TILE_MIN_W",
                "FOCUS_W",
                "MAX_COLUMNS",
                "MAX_DOTS",
                "CAPTION_PX",
                "PAGE_DOTS",
                "PAGE_VERBS",
                "ROTATE_S",
                "MAX_SHEETS",
                "LAYER_WIDGETS",
                "LAYOUTS",
                "SCROLLING",
                "SECTIONS",
                "SECTION_H",
                "HEAD_RESERVE",
                "GRID_ROWS",
                "FILLS",
                "KEYS",
                "READS",
                "BEDSIDE_KEYS",
                "KEY_MM",
                "CLOCK_ASPECT",
                "PAIR_ASPECT",
                "CLOCK",
                "HOURS",
                "MINUTES",
                "CLOCK_GLOBALS",
                "SEG_CLASSES",
            )
        },
        "document": {"SHAPES": documents.SHAPES},
        "library": {"CAPS": sorted(library.CAPS), "PREFIX": library.PREFIX},
        "styles": styles.tables(),
        "boards": {k: d.as_dict() for k, d in displays.BOARDS.items()},
        "paper": sorted(displays.PAPER),
    }


def _lib() -> library.Library:
    blob = LIB_FIXTURE.read_bytes()
    return library.Library.parse(blob)


def _context(fx: dict[str, Any], lib: library.Library | None, design: str = "") -> specs.Context:
    entities = {
        s["entity_id"]: tiles.Entity(
            s["entity_id"],
            s["attributes"].get("friendly_name") or s["entity_id"],
            s["attributes"].get("icon"),
            s["attributes"].get("device_class"),
            dict(s["attributes"]),
        )
        for s in fx["states"]
    }
    for entity_id, at in fx.get("registry", {}).get("entities", {}).items():  # its device, as spec.py `_devices_of`
        device = fx["registry"]["devices"][at["device_id"]]
        entities[entity_id].device_id = at["device_id"]
        entities[entity_id].device = device.get("name_by_user") or device["name"]
    return specs.Context(
        entities,
        fx["translations"],
        fx["temp_unit"],
        tiles.TEXTS | fx["texts"] | fx["design_texts"].get(design, {}),
        lib,
        fx.get("scripts", {}),
        outlines=fx.get("outlines", {}),
    )


def _values(screen: dict[str, Any], states: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The entity bindings' values as HA gives them (async_values without a hass); a template's is HA's alone, and a
    picture's (a camera, a player's artwork) none: its image shows its placeholder."""
    out = {}
    plain = {k: v for k, v in screen["bindings"].items() if "template" not in v and "camera" not in v}
    for b in parse_bindings(None, plain):  # type: ignore[arg-type]
        st = states.get(b.entity_id or "")
        raw = None if st is None else (st["attributes"].get(b.attribute) if b.attribute else st["state"])
        out[b.key] = b.default if st is None else convert(b, raw)
    return out


def cases() -> dict[str, list[dict[str, Any]]]:
    """Every fixture design on every board (and a panel announcing the library's caps), every compiled page, each
    look's colours or none: {design name: [case]}."""
    fx = json.loads(FIXTURES.read_text("utf-8"))
    lib = _lib()
    states = {s["entity_id"]: s for s in fx["states"]}
    boards = [*(b["id"] for b in displays.catalogue()), "dlc35010r+caps"]
    out: dict[str, list[dict[str, Any]]] = {}
    for name, design in fx["designs"].items():
        runs = []
        for board in boards:
            display = displays.BOARDS[board.split("+")[0]]
            if board.endswith("+caps"):
                display = replace(display, caps=frozenset(library.CAPS | {"mdi", styles.SOFT_CAP}))
            ctx = _context(fx, lib, name)
            full = specs.SPEC_SCHEMA(spec_of(design))
            for glass in fx["glasses"].get(name, [None]):
                colours = GLASSES[glass]
                page, pages, screens, answer = 0, 1, [], {}
                while page < pages:
                    screen = specs.compile_spec(full, display, ctx, None, page, colours)
                    screen |= {"full": full, "grid": specs.Grid.for_display(display), "ctx": ctx, "display": display}
                    answer = layout(screen, lambda e: e in states)
                    answer["screen"]["values"] = _values(answer["screen"], states)
                    screens.append(answer.pop("screen"))
                    pages = answer["pages"]
                    page += 1
                # The layout is the same for every page asked for: once, with each page's screen.
                runs.append({"board": board, "glass": glass, "answer": answer, "screens": screens})
        out[name] = runs
    return out


# The editor's `glass`: an HA look worn dark or light (websocket.py `_theme`), the seed look's message, or none.
GLASSES = {
    "dark": looks.message(None, "dark"),
    "light": looks.message(None, "light"),
    "seed": {"seed": "#009ac7"},
    None: None,
}


def _text(v: Any) -> str:
    return json.dumps(v, ensure_ascii=True, separators=(",", ":")) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="fail unless data.json is what this tree makes")
    ap.add_argument("--parity", type=Path, metavar="DIR", help="write the parity goldens to DIR")
    args = ap.parse_args()
    if args.parity:
        args.parity.mkdir(parents=True, exist_ok=True)
        for name, runs in cases().items():
            (args.parity / f"{name}.json").write_text(_text(runs), "utf-8")
        print(f"goldens in {args.parity}")
        return 0
    text = _text(data())
    if DATA.exists() and DATA.read_text("utf-8") == text:
        print("up to date")
        return 0
    if args.check:
        print(f"{DATA.relative_to(ROOT)} is stale: run python {Path(__file__).relative_to(ROOT)}", file=sys.stderr)
        return 1
    DATA.write_text(text, "utf-8")
    print(f"written: {DATA.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
