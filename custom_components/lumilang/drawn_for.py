"""The glass an assistant's screen was drawn for, from the name the cloud gave it, and kept with the screen (HA-82)."""

from __future__ import annotations

import re
from typing import Any

from homeassistant.core import HomeAssistant
import voluptuous as vol

from . import display as displays
from .assist_history import HISTORY
from .designs import board_ref
from .files import ScreenFile
from .lumilang import LumiLangError, parse_document

# A size the cloud drew that is no catalogue board (lumilang-mcp's custom board): "WxH", "WxH@dpi", "-round", "-i1".
# A bare size the MCP server offers is first read as the glass it drew it on (display.drawn_name).
_SIZE = re.compile(r"^([1-9]\d{0,4})x([1-9]\d{0,4})(?:@([1-9]\d{0,3}))?(-round)?(?:-(rgb565|i1|l8))?$")
SIZE_DPI = 160  # the cloud's density for a size given without one


def size_ref(named: str) -> dict[str, Any] | None:
    """The glass of a size the cloud names ("1024x600@170"), as a design's own board is stored; None if not one."""
    if not (m := _SIZE.match(named)):
        return None
    glass = {"w": int(m[1]), "h": int(m[2]), "dpi": int(m[3] or SIZE_DPI), "shape": "round" if m[4] else "rect"}
    if m[5] and m[5] != "rgb565":
        glass["color"] = m[5]  # e-paper (display.PAPER)
    try:
        return board_ref(glass)  # type: ignore[return-value]
    except vol.Invalid:
        return None


def _glass_of(key: str) -> tuple[int, int, int, str, bool, str]:
    d = displays.BOARDS[key]
    return (d.w, d.h, d.dpi, d.shape, d.touch, d.color)


def named(board: Any) -> str | dict[str, Any] | None:
    """The board `board` names, as a design's own is stored: the cloud names a catalogue board by its id, and any other
    glass it drew on by its size. None for one that names none."""
    if not (name := displays.drawn_name(board)):
        return None
    try:
        return board_ref(name)
    except vol.Invalid:
        pass
    if isinstance(name, str) and name not in displays.CATALOGUE and (glass := size_ref(name)):
        same = (glass["w"], glass["h"], glass["dpi"], glass["shape"], glass["touch"], glass["color"])
        return next((key for key in displays.CATALOGUE if _glass_of(key) == same), glass)
    return next((k for k, d in displays.BOARDS.items() if k in displays.CATALOGUE and f"{d.w}x{d.h}" == board), None)


def of_entry(entry: dict[str, Any]) -> str | dict[str, Any] | None:
    """The glass an entry of the assistant's history was drawn on, its first picture's where it names none itself."""
    return next((b for e in (entry, *entry.get("renderings", [])[:1]) if (b := named(e.get("board")))), None)


def _holds(entry: dict[str, Any], document: dict[str, Any]) -> bool:
    """Whether an entry of the assistant's history is of this very document."""
    try:
        return parse_document(entry["document"]) == document
    except LumiLangError:
        return False


def colours(hass: HomeAssistant, screen: ScreenFile) -> dict[str, Any] | None:
    """The theme message a kept screen was drawn in, as its preview wore it: as it was kept, else that of the history's
    entry of this very document; None where nothing says it."""
    claim = (screen.sidecar or {}).get("claim")
    if claim is None or screen.document is None:
        return None
    if worn := claim.get("colours"):
        return worn
    entries = reversed(hass.data[HISTORY].entries) if HISTORY in hass.data else ()
    return next((e["theme"] for e in entries if e.get("theme") and _holds(e, screen.document)), None)


def of_screen(hass: HomeAssistant, screen: ScreenFile) -> str | dict[str, Any] | None:
    """The glass a kept screen was drawn for: as it was kept, else that of the history's entry it came from while there
    is one; None where nothing says it."""
    claim = (screen.sidecar or {}).get("claim")
    if claim is None or screen.document is None:
        return None
    if board := named(claim.get("board")):
        return board
    entries = reversed(hass.data[HISTORY].entries) if HISTORY in hass.data else ()
    return next((b for e in entries if (b := of_entry(e)) and _holds(e, screen.document)), None)
