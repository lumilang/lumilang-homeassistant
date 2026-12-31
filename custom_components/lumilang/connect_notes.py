"""What a design's file says about itself beside the design: `_start`, the value each key starts with, and `_parts`, the
name, description and group of its values and buttons. The website writes them for a design made there. Every version
drops keys that begin with `_` (lumilang.strip_notes), so an older one opens the same file. They are words from outside:
plain text, cut to size, and an entry that is wrong is skipped, never the design."""  # @req HA-145

from __future__ import annotations

import json
import math
from typing import Any

START, PARTS = "_start", "_parts"
MOST = 256  # entries read of each
TEXT = 200
FIELDS = (("name", "name_hint", 80), ("description", "description", 160), ("group", "group", 40))


def _raw(text: str) -> dict[str, Any]:
    if text.lstrip().startswith("<"):
        return {}
    try:
        raw = json.loads(text)
    except ValueError:
        return {}
    return raw if isinstance(raw, dict) else {}


def _plain(text: Any, most: int) -> str | None:
    """One line of printable text, or None for anything else."""
    if not isinstance(text, str) or not (line := " ".join(text.split())) or not line.isprintable():
        return None
    return line[:most]


def start(text: str) -> dict[str, Any]:
    """{key: the value it starts with}: numbers, short texts and yes or no."""
    given = _raw(text).get(START)
    out: dict[str, Any] = {}
    for key, value in list(given.items())[:MOST] if isinstance(given, dict) else []:
        if (isinstance(value, float) and not math.isfinite(value)) or not isinstance(value, (bool, int, float, str)):
            continue
        if isinstance(value, str) and (len(value) > TEXT or (value and not value.isprintable())):
            continue
        out[key] = value
    return out


def parts(text: str) -> dict[str, dict[str, str]]:
    """{key or verb: {name_hint, description, group}}, each only where it was written."""
    given = _raw(text).get(PARTS)
    out: dict[str, dict[str, str]] = {}
    for entry in given[:MOST] if isinstance(given, list) else []:
        if not isinstance(entry, dict) or not isinstance(key := entry.get("key"), str) or key in out:
            continue
        said = {to: words for of, to, most in FIELDS if (words := _plain(entry.get(of), most))}
        if said:
            out[key] = said
    return out
