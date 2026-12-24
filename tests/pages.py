"""A document of every page as the panel draws one of them: what `hidden` on the page key leaves, classes resolved."""

from __future__ import annotations

import copy
import re
from typing import Any

_OTHER = re.compile(r"^\{floor\(page\) != (\d+)\}$")
_DOT = re.compile(r"^\{floor\(page\) == (\d+) \? '([^']*)' : '([^']*)'\}$")


def shown(document: dict[str, Any], page: int) -> dict[str, Any]:
    """`document` drawn at state `page`: other pages' nodes gone, this page's `hidden` and dot classes settled."""

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(x) for x in node if not _hidden(x)]
        if not isinstance(node, dict):
            return node
        out = {k: walk(v) for k, v in node.items() if not (k == "hidden" and _on(v) is not None)}
        cls = node.get("class")
        if isinstance(cls, str) and (m := _DOT.match(cls)):
            out["class"] = m.group(2) if int(m.group(1)) == page else m.group(3)
        return out

    def _hidden(node: Any) -> bool:
        return isinstance(node, dict) and (k := _on(node.get("hidden"))) is not None and k != page

    return walk(copy.deepcopy(document))


def _on(hidden: Any) -> int | None:
    m = isinstance(hidden, str) and _OTHER.match(hidden)
    return int(m.group(1)) if m else None
