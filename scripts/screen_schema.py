"""Write schema/screen.schema.json, the JSON Schema of a screen spec file, from the compiler's own constants.

python scripts/screen_schema.py [--check]   (needs Home Assistant installed; --check fails if the file is stale)
Point an editor's YAML schema setting at it for /config/lumilang/screens/*.yaml.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from custom_components.lumilang.camera_feed import FITS  # noqa: E402
from custom_components.lumilang.energy import SIZES as ENERGY_SIZES  # noqa: E402
from custom_components.lumilang.history import CHARTS  # noqa: E402
from custom_components.lumilang.spec import FEATURES, HOLDS, LAYOUTS, TAPS, WHILE_CONDITIONS  # noqa: E402
from custom_components.lumilang.styles import STYLES  # noqa: E402
from custom_components.lumilang.theme import CUSTOM_LOOK, THEMES  # noqa: E402
from custom_components.lumilang.tiles import ALIASES, KINDS, SIZES  # noqa: E402

OUT = ROOT / "schema" / "screen.schema.json"
ENTITY = {"type": "string", "pattern": r"^[a-z0-9_]+\.[a-z0-9_]+$"}


def schema() -> dict:
    tile = {
        "oneOf": [
            {**ENTITY, "description": "An entity id: its domain's tile."},
            {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "entity": ENTITY,
                    "tile": {"enum": sorted([*KINDS, *ALIASES])},
                    "size": {"enum": list(dict.fromkeys((*SIZES, *ENERGY_SIZES)))},
                    "name": {"type": "string"},
                    "icon": {"type": "string", "description": "mdi:<name>"},
                    "tap": {"oneOf": [{"enum": list(TAPS)}, {"type": "array", "items": {"type": "object"}}]},
                    "hold": {
                        "oneOf": [
                            {"enum": list(HOLDS)},
                            {"type": "array", "items": {"type": "object"}},
                            {"type": "object", "required": ["page"], "properties": {"page": {"type": "integer"}}},
                        ]
                    },
                    "features": {
                        "type": "array",
                        "items": {"enum": list(FEATURES)},
                        "description": "what the tile shows of what the entity offers; left out, all it has",
                    },
                    "while": {
                        "type": "array",
                        "description": "looks, as display-fleet UI-66 writes them",
                        "items": {"type": "object", "oneOf": [{"required": [c]} for c in WHILE_CONDITIONS]},
                    },
                    "page": {"type": "integer", "minimum": 1, "description": "tile: page: the spec page it shows"},
                    "fit": {
                        "enum": list(FITS),
                        "description": "a camera's or a player's picture: CSS object-fit; left out, cover",
                    },
                    "object-position": {
                        "type": "string",
                        "description": "CSS object-position: what cover keeps, such as top or 50% 0%",
                    },
                    "min": {"type": "number", "description": "a sensor's trend: its bottom"},
                    "max": {"type": "number", "description": "a sensor's trend: its top"},
                    "chart": {"enum": list(CHARTS), "description": "a sensor's history card: how it draws its hours"},
                    "uid": {
                        "type": "string",
                        "description": "the entity's registry unique id, platform:unique_id: renamed, the tile follows",
                    },
                    "override": {
                        "type": "boolean",
                        "description": "an expert's switch: the entity drives this tile although it does not fit it",
                    },
                    "field": {"type": "string", "description": "a script: the field its control drives (HA-25)"},
                    "data": {"type": "object", "description": "a script: its other fields' constants"},
                    "node": {"type": "object", "description": "tile: lumilang: a raw LumiLang node"},
                    "bindings": {"type": "object"},
                    "actions": {"type": "object"},
                    "made": {
                        "type": "object",
                        "description": "a tile of a screen an AI drew: the drawn screen it came from (HA-174)",
                        "required": ["draft"],
                        "additionalProperties": False,
                        "properties": {
                            "draft": {"type": "string", "pattern": "^d[0-9a-f]{16}$"},
                            "at": {"type": "string"},
                        },
                    },
                },
            },
        ]
    }
    tiles = {"type": "array", "items": tile}
    layout = {
        "enum": list(LAYOUTS),
        "description": "How the tiles lay out: grid (default, pages), scroll, carousel, focus, hero (a 2x2 first tile"
        " across the glass), list (one scrolling column), split (the first tile as tall as the page beside a grid) or"
        " sections (one scrolling grid in groups under headings); a page's own wins",
    }
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "title": "LumiLang screen spec",
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "title": {"type": "string"},
            # A look, or a custom theme built in the editor (`custom:<id>`).
            "theme": {"anyOf": [{"enum": list(THEMES)}, {"type": "string", "pattern": CUSTOM_LOOK.pattern}]},
            "look": {
                "enum": list(STYLES),
                "description": "How every tile, sheet and alert is drawn: standard, material or glass",
            },
            "layout": layout,
            "tiles": tiles,
            "pages": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["tiles"],
                    "properties": {
                        "title": {"type": "string"},
                        "layout": layout,
                        "fill": {
                            "type": "boolean",
                            "description": "a grid page's tiles grow over the cells it leaves free",
                        },
                        "keys": {
                            "type": "boolean",
                            "description": "its 1x1 tiles are keys in a row, as under a bedside page's clock",
                        },
                        "tiles": tiles,
                    },
                },
            },
            "area": {"type": "string", "description": "`this` (the panel's room) or an area id"},
            "empty": {"type": "string", "description": "Shown when there are no tiles"},
            "pictures": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Somebody else made these tiles: the only web addresses their pictures may use",
            },
            "exposed_to": {
                "type": ["string", "null"],
                "description": "With area: only the room's entities exposed to this assistant (e.g. conversation)",
            },
        },
        "oneOf": [{"required": [k]} for k in ("tiles", "pages", "area")],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if the committed schema differs")
    text = json.dumps(schema(), indent=2) + "\n"
    if ap.parse_args().check:
        return 0 if OUT.exists() and OUT.read_text() == text else 1
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
