"""A panel's glass: size, density and shape, from its announce or the board table."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any

SHAPES = ("rect", "round")


PAPER = frozenset({"bw", "bwr", "bwy", "grey", "i1", "l8"})  # the colour formats of e-paper glass (paper.ts)


@dataclass(frozen=True)
class Display:
    """Pixels, dots per inch, shape, input, colour, how many widgets a screen may take, and its LumiLang features."""

    w: int
    h: int
    dpi: int
    shape: str = "rect"
    nodes: int = 100  # a document's widget budget; the panel's report is the truth
    touch: bool = True
    color: str = "rgb565"
    caps: frozenset[str] = frozenset()  # up/announce's `caps` (display-fleet DEV-18); none announced is none
    card: str = ""  # a dashboard card (HA-110), no panel's glass: "one" screen, or "pages" with the dots' band

    @property
    def paper(self) -> bool:
        """E-paper: a few inks, where a gradient comes out as black blobs (paper.ts `isPaper`)."""
        return self.color in PAPER

    @property
    def mm(self) -> tuple[float, float]:
        return self.w / self.dpi * 25.4, self.h / self.dpi * 25.4

    def as_dict(self) -> dict[str, Any]:
        glass = {k: v for k, v in asdict(self).items() if k != "card"}  # never a board's: no board is a card
        return {**glass, "caps": sorted(self.caps)}


# TOUCH.md §13's panels by board id, and DEV-18's chip targets (what `model` says today).
BOARDS: dict[str, Display] = {
    "esp32_2432s024": Display(320, 240, 167),
    "dlc35010r": Display(480, 320, 165, nodes=200),
    "esp32_8048s070c": Display(800, 480, 133, nodes=200),
    "gc9a01": Display(240, 240, 188, "round"),
    "amoled_143": Display(466, 466, 326, "round", nodes=200),
    "esp32c3": Display(320, 240, 167),
    "esp32": Display(320, 240, 167),
    "esp32s3": Display(480, 320, 165, nodes=200),
    "nm-epd-420": Display(400, 300, 119, touch=False, color="bwr"),
}
DEFAULT = BOARDS["esp32_2432s024"]


@dataclass(frozen=True)
class BoardInfo:
    """What a buyer compares: a board of BOARDS by name, maker, size and kind of glass (display-fleet's boards/)."""

    name: str
    vendor: str
    diagonal_in: float
    kind: str = "lcd"  # lcd, amoled, epaper
    price_usd: float | None = None
    note: str | None = None
    experimental: bool = False  # a design can target it, but its support is still being proven


# The boards a design can target by name; the chip-target ids above stand for an announcing panel's model only.
CATALOGUE: dict[str, BoardInfo] = {
    "esp32_2432s024": BoardInfo('ESP32-2432S024 2.4" touch', "Sunton", 2.4),
    "dlc35010r": BoardInfo('CrowPanel ESP32 Terminal 3.5"', "Elecrow", 3.5, price_usd=27.12),
    "esp32_8048s070c": BoardInfo('ESP32-8048S070C 7" touch', "Elecrow", 7.0),
    "gc9a01": BoardInfo('GC9A01 1.28" round', "generic", 1.28),
    "amoled_143": BoardInfo('1.43" round AMOLED', "generic", 1.43, kind="amoled"),
    "nm-epd-420": BoardInfo(
        'NM-EPD-420 4.2" e-paper',
        "RockBase",
        4.2,
        kind="epaper",
        note="no touch; e-paper support is experimental",
        experimental=True,
    ),
}


# The glass each size the MCP server offers is drawn on (lumilang-mcp vendor/lumilang/boards.json and its 1280x720, the
# Tab5's): its renders before it named the density sent the size alone, and a size drawn at another density changes
# every length in mm (R73: a 1280x720 screen came out at 160 dpi, its dial at 54 % of what the assistant saw). Frozen:
# only entries filed before the server named the density need it; a new board's renders carry theirs in the name.
MCP_GLASS: dict[str, tuple[int, str]] = {
    "320x240": (167, "rect"),
    "480x320": (165, "rect"),
    "800x480": (133, "rect"),
    "480x480": (170, "rect"),
    "240x240": (188, "round"),
    "466x466": (326, "round"),
    "1280x720": (294, "rect"),
}


def drawn_name(named: Any) -> Any:
    """A size the MCP server named alone ("1280x720") as the glass it drew it on ("1280x720@294"); anything else as
    it is. @req HA-81"""
    if not isinstance(named, str) or (glass := MCP_GLASS.get(named)) is None:
        return named
    return f"{named}@{glass[0]}{'-round' if glass[1] == 'round' else ''}"


RECOMMENDED = "dlc35010r"  # the board a new design starts on: mid-sized, touch, cheap


def catalogue() -> list[dict[str, Any]]:
    """Every board a design can target, largest glass first, with its glass: for the editor's board picker."""
    boards = sorted(CATALOGUE.items(), key=lambda kv: -kv[1].diagonal_in)
    return [
        {
            "id": board,
            **{
                k: v for k, v in asdict(info).items() if k != "experimental"
            },  # the install list's flag, not the editor's
            **BOARDS[board].as_dict(),
            "mm": [round(v, 1) for v in BOARDS[board].mm],
            "recommended": board == RECOMMENDED,
        }
        for board, info in boards
    ]


def from_dict(d: Any) -> Display | None:
    """A display from DEV-18's {w, h, dpi, shape, touch, color} (+ `nodes`), or None if it is not one."""
    if not isinstance(d, dict):
        return None
    try:
        w, h, dpi = int(d["w"]), int(d["h"]), int(d["dpi"])
    except (KeyError, TypeError, ValueError):
        return None
    shape = d.get("shape", "rect")
    if min(w, h, dpi) <= 0 or shape not in SHAPES:
        return None
    nodes = d.get("nodes")
    return Display(
        w,
        h,
        dpi,
        shape,
        nodes if isinstance(nodes, int) and nodes > 0 else 100,
        d.get("touch") is not False,
        d["color"] if isinstance(d.get("color"), str) else "rgb565",
        frozenset(c for c in d["caps"] if isinstance(c, str)) if isinstance(d.get("caps"), list) else frozenset(),
    )


def resolve(announce: dict[str, Any], override: str | dict[str, Any] | None = None) -> Display:
    """The glass (`known`, else the bench), with the features the panel announces whatever the glass came from."""
    caps = announce.get("caps")
    caps = frozenset(c for c in caps if isinstance(c, str)) if isinstance(caps, list) else frozenset()
    glass = known(announce, override) or DEFAULT
    # A size stored without a budget is drawn with the one the panel names (a browser panel, HA-306).
    if isinstance(override, dict) and not override.get("nodes") and (shown := from_dict(announce.get("display"))):
        glass = replace(glass, nodes=shown.nodes)
    return replace(glass, caps=caps)


def known(announce: dict[str, Any], override: str | dict[str, Any] | None) -> Display | None:
    """The options' override, else what the panel announces, else its board's or model's entry; None before any."""
    if isinstance(override, dict) and (d := from_dict(override)):
        # A device's own screen (HA-154): held upright, the browser announces it the other way round, which is the
        # same screen turned, not another size.
        shown = from_dict(announce.get("display"))
        if override.get("turns") and shown and (shown.w, shown.h) == (d.h, d.w):
            return replace(d, w=d.h, h=d.w)
        return d
    if isinstance(override, str) and override in BOARDS:
        return BOARDS[override]
    board = BOARDS.get(str(announce.get("board") or "").lower()) or BOARDS.get(str(announce.get("model") or "").lower())
    if d := from_dict(announce.get("display")):
        # The announce says the glass, the table what the board's RAM can take.
        return replace(d, nodes=board.nodes) if board else d
    return board
