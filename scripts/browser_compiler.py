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
    spec as specs,
    styles,
    theme as looks,
    tiles,
)
from custom_components.lumilang.wiring import offers_table  # noqa: E402

DATA = ROOT / "frontend/src/compile/data.json"
TILES = (
    "ALIASES SIZES MAX_OPTIONS BESIDE_MM SLIDER_SHARE NAME_MIN_MM CHIP_MM NAME_TWO_LINES_PX CARD_DOMAINS OPTIONAL_PARTS"
)
SPEC = (
    "GAP TILE_PAD BAND_INSET HEAD_FONTS TITLE_AIRS FOCUS_W LAYOUTS SCROLLING SECTIONS SECTION_H GRID_ROWS KEYS"
    " BEDSIDE_KEYS KEY_MM FEATURES"
)


def text() -> str:
    data = {
        "tiles": {k: getattr(tiles, k) for k in TILES.split()} | {"CHARTS": history.CHARTS},
        "wiring": offers_table(),
        "looks": {"TINTED": looks.TINTED},
        "spec": {k: getattr(specs, k) for k in SPEC.split()},
        "document": {"SHAPES": documents.SHAPES},
        "styles": {"STANDARD": styles.STANDARD, "STYLES": styles.STYLES, "DIRECTIONS": styles.DIRECTIONS},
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
