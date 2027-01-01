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
Tiles = list[tuple[int, dict[str, Any]]]  # each tile with the number of its page
UNSAID = (
    *TILES,
    "library",
    "document",
    "parts",
    "screens",
    "places",
    "grouped",
    "frame",
    "language",
)  # from "document" on: `pages_of`'s own source


def _device(tile: dict[str, Any], uid: bool) -> Any:
    return (uid and tile.get("uid")) or tile.get("entity") or tile.get("tile")


def _pairs(was: Tiles, now: Tiles) -> dict[int, int]:
    """Each new tile with the old one it is: one that is just the same first, else the next of the same device."""
    left, pairs = dict(enumerate(was)), {}
    for same in (True, False):
        for j, (_, new) in enumerate(now):
            for i, (_, old) in left.items() if j not in pairs else ():
                uid = bool(old.get("uid") and new.get("uid"))  # a version kept before tiles had one names the entity
                if _device(old, uid) == _device(new, uid) and (not same or {**old, "at": 0} == {**new, "at": 0}):
                    pairs[j] = i
                    del left[i]
                    break
    return pairs


def _still(was: Tiles, now: Tiles, pairs: dict[int, int]) -> tuple[set[int], bool]:
    """The new tiles that kept their place on their page, and whether the pages changed their order. A page is the one
    it shares most tiles with: one added or removed before it moves no tile."""
    page: dict[int, int] = {}
    for (a, b), _ in Counter((was[i][0], now[j][0]) for j, i in pairs.items()).most_common():
        if a not in page and b not in page.values():
            page[a] = b
    still = set()
    for a, b in page.items():
        old = [j for j, i in sorted(pairs.items(), key=lambda pair: pair[1]) if was[i][0] == a]
        new = [j for j in sorted(pairs) if now[j][0] == b]
        for block in SequenceMatcher(None, old, new, False).get_matching_blocks():
            still |= set(new[block.b : block.b + block.size])
    order = [page[a] for a in sorted(page)]
    return still, order != sorted(order)


def changes(
    old: dict[str, Any],
    new: dict[str, Any],
    pages_of: Callable[[dict[str, Any]], list[dict[str, Any]]],
    name_of: Callable[[dict[str, Any]], str],
) -> list[dict[str, Any]]:
    """`[{what, n?, name?}]` from one kept version to the next, tiles first; empty where they are the same."""
    pages = pages_of(old["spec"]), pages_of(new["spec"])
    was, now = ([(n, t) for n, p in enumerate(ps) for t in p.get("tiles") or []] for ps in pages)
    pairs = _pairs(was, now)
    still, turned = _still(was, now, pairs)
    both = [(j, was[i][1], now[j][1]) for j, i in sorted(pairs.items())]
    rest = lambda t: {k: v for k, v in t.items() if k not in ("uid", "entity", "name", "at")}  # noqa: E731
    found = {
        "added": [t for j, (_, t) in enumerate(now) if j not in pairs],
        "removed": [t for i, (_, t) in enumerate(was) if i not in pairs.values()],
        "renamed": [a for _, a, b in both if a.get("name") != b.get("name")],
        "moved": [b for j, a, b in both if j not in still or a.get("at") != b.get("at")],
        "changed": [b for _, a, b in both if rest(a) != rest(b)],
    }
    out = [{"what": what, "n": len(t), "name": name_of(t[0])} for what, t in found.items() if t]
    if turned or [p.get("title") for p in pages[0]] != [p.get("title") for p in pages[1]]:
        out.append({"what": "pages"})
    fields = [{**v["spec"], "name": v["name"], "board": v["board"]} for v in (old, new)]
    differ = [k for k in {**fields[0], **fields[1]} if fields[0].get(k) != fields[1].get(k)]
    out += [{"what": w} for w in dict.fromkeys(SAID.get(k, "other") for k in differ if k not in UNSAID)]
    if not out and [k for k in differ if k != "library"]:
        out.append({"what": "other"})
    return out
