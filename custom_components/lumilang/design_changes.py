"""What a save of a design changed against the one before it, for the editor's history (HA-312)."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from difflib import SequenceMatcher
from typing import Any

# A design's own fields and its spec's, by what a person calls a change of them; `other`: any field not named here.
SAID = {
    "name": "design_name",
    "board": "size",
    **dict.fromkeys(("layout", "header", "empty"), "layout"),
    **dict.fromkeys(("theme", "look"), "colours"),
}
TILES = ("pages", "tiles", "title")  # compared tile by tile
UNSAID = (*TILES, "library", "document", "parts", "screens")  # the last three are `pages_of`'s own source


def _tiles(pages: list[dict[str, Any]]) -> dict[Any, tuple[int, dict[str, Any]]]:
    """Each tile with its page, by its device (the second tile of one device is another)."""
    seen: Counter[str] = Counter()
    out = {}
    for n, page in enumerate(pages):
        for tile in page.get("tiles") or []:
            key = str(tile.get("uid") or tile.get("entity") or tile.get("tile"))
            seen[key] += 1
            out[key, seen[key]] = (n, tile)
    return out


def changes(
    old: dict[str, Any],
    new: dict[str, Any],
    pages_of: Callable[[dict[str, Any]], list[dict[str, Any]]],
    name_of: Callable[[dict[str, Any]], str],
) -> list[dict[str, Any]]:
    """`[{what, n?, name?}]` from one kept version to the next, tiles first; empty where they are the same."""
    pages = pages_of(old["spec"]), pages_of(new["spec"])
    was, now = _tiles(pages[0]), _tiles(pages[1])
    both = [k for k in now if k in was]
    rest = lambda t: {k: v for k, v in t.items() if k not in ("uid", "entity", "name", "at")}  # noqa: E731
    order = [[(k, tiles[k][0]) for k in tiles if k in both] for tiles in (was, now)]
    blocks = SequenceMatcher(None, *order, False).get_matching_blocks()
    still = {place for b in blocks for place in order[1][b.b : b.b + b.size]}
    found = {
        "added": [now[k][1] for k in now if k not in was],
        "removed": [was[k][1] for k in was if k not in now],
        "renamed": [was[k][1] for k in both if was[k][1].get("name") != now[k][1].get("name")],
        "moved": [
            now[k][1] for k in both if (k, now[k][0]) not in still or was[k][1].get("at") != now[k][1].get("at")
        ],
        "changed": [now[k][1] for k in both if rest(was[k][1]) != rest(now[k][1])],
    }
    out = [{"what": what, "n": len(t), "name": name_of(t[0])} for what, t in found.items() if t]
    if [p.get("title") for p in pages[0]] != [p.get("title") for p in pages[1]]:
        out.append({"what": "pages"})
    fields = [{**v["spec"], "name": v["name"], "board": v["board"]} for v in (old, new)]
    differ = [k for k in {**fields[0], **fields[1]} if fields[0].get(k) != fields[1].get(k)]
    out += [{"what": w} for w in dict.fromkeys(SAID.get(k, "other") for k in differ if k not in UNSAID)]
    if not out and [k for k in differ if k != "library"]:
        out.append({"what": "other"})
    return out
