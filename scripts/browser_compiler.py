"""The integration's tables the editor lays tiles out by (frontend/src/compile/data.json).

    python scripts/browser_compiler.py            # write it
    python scripts/browser_compiler.py --check    # exit 1 unless it is what this tree makes

The editor draws what `designs/compile` answers. By itself it only says where tiles land while a person drags one, and
what an entity can show; both read these tables, so no size is written down twice."""

from __future__ import annotations

import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from custom_components.lumilang import (  # noqa: E402
    display as displays,
    document as documents,
    history,
    icons,
    spec as specs,
    styles,
    theme as looks,
    tile_kinds,
    tiles,
)
from custom_components.lumilang.wiring import offers_table  # noqa: E402

DATA = ROOT / "frontend/src/compile/data.json"
TILES = "ALIASES SIZES MAX_OPTIONS CARD_DOMAINS OPTIONAL_PARTS"


KINDS = [
    "light",
    "sensor",
    "climate",
    "toggle",
    "fan",
    "cover",
    "lock",
    "button",
    "number",
    "select",
    "vacuum",
    "alarm",
]
TEXTS = (
    "percent decimal unavailable unknown target warm neutral cool now position tilt unlock_ask cancel unlock open_lock "
    "disarm arm_home arm_away arm_night"
)
# One tile of each component the kinds draw: their components and classes go to the editor as a document has them.
SAMPLES = (
    ("light", "1x1", {}),
    ("light", "2x1", {"supported_color_modes": ["brightness"]}),
    ("light", "2x1", {"supported_color_modes": ["hs"]}),
    ("climate", "2x1", {"hvac_modes": ["off", "heat"]}),
    ("sensor", "1x1", {}),
    ("sensor", "1x1", {"unit_of_measurement": "W"}),
    ("sensor", "2x1", {"unit_of_measurement": "%"}),
    ("sensor", "2x2", {"unit_of_measurement": "W"}),
    ("binary_sensor", "1x1", {}),
    ("binary_sensor", "1x1", {"unit_of_measurement": "W"}),
    ("sun", "1x1", {}),
    ("switch", "1x1", {}),
    ("lock", "1x1", {"supported_features": 1}),
    ("button", "1x1", {}),
    ("number", "2x1", {}),
    ("select", "1x1", {"options": ["a", "b"]}),
    ("vacuum", "2x1", {}),
    ("alarm_control_panel", "1x1", {"code_format": "number"}),
    ("cover", "2x1", {"current_position": 1, "current_tilt_position": 1, "supported_features": 255}),
    ("cover", "2x2", {"current_position": 1, "current_tilt_position": 1, "supported_features": 255}),
)


def kinds() -> dict:
    ents, page = {}, []
    for n, (domain, size, attributes) in enumerate(SAMPLES):
        e = f"{domain}.s{n}"
        ents[e] = tiles.Entity(e, "S", attributes=attributes)
        page.append({"entity": e, "size": size})
    doc = documents.settle(specs.SPEC_SCHEMA({"pages": [{"tiles": page}]}), specs.Context(ents))["document"]
    return {
        "kinds": KINDS,
        "steps": tile_kinds.DATA,
        "tones": {d: {s: tiles.TONES.index(t) + 1 for s, t in m.items()} for d, m in tiles.TONE.items()},
        "lit": {d: t[0] for d, t in tiles.TOGGLE_DOMAINS.items()},
        "texts": {k: tiles.TEXTS[k] for k in TEXTS.split()},
        "icons": {**icons.DOMAIN_MDI, **{f"{k}.": v for k, v in icons.DEVICE_CLASS_MDI.items()}},
        "components": doc["components"],
        "classes": doc["classes"],
    }


def text() -> str:
    data = {
        "tiles": {k: getattr(tiles, k) for k in TILES.split()} | {"CHARTS": history.CHARTS},
        "wiring": offers_table(),
        "looks": {"TINTED": looks.TINTED},
        "spec": {"SECTIONS": specs.SECTIONS},
        "document": {"SHAPES": documents.SHAPES},
        "styles": {"STANDARD": styles.STANDARD, "STYLES": styles.STYLES, "DIRECTIONS": styles.DIRECTIONS},
        "kinds": kinds(),
        "paper": sorted(displays.PAPER),
    }
    return json.dumps(data, ensure_ascii=True, separators=(",", ":")) + "\n"


def main() -> int:
    if DATA.exists() and DATA.read_text("utf-8") == text():
        print("up to date")
        return 0
    if "--check" in sys.argv:
        print(f"{DATA.relative_to(ROOT)} is stale: run python {Path(__file__).relative_to(ROOT)}", file=sys.stderr)
        return 1
    DATA.write_text(text(), "utf-8")
    print(f"written: {DATA.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
