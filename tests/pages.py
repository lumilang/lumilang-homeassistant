"""A document as one screen draws one of its pages: its size class's own keys, what is hidden gone, dots settled."""

from __future__ import annotations

import copy
import re
from typing import Any

from custom_components.lumilang.display import Display
from custom_components.lumilang.document import SHAPES, size_class

_PAGED = re.compile(r"^\{[floor()pagest\d\s<>=!&|+?'_:dtn]+\}$")


def shown(screen: dict[str, Any], display: Display, page: int | None = None) -> dict[str, Any]:
    """The document of `screen` (compile_spec's for `display`) at `page`, its own where none is given."""
    shape = size_class(*display.mm, display.shape)
    state = {"page": screen["page"] if page is None else page, "last": screen["pages"] - 1}

    def value(v: Any) -> Any:
        if not (isinstance(v, str) and _PAGED.match(v) and re.search(r"\b(page|last)\b", v)):
            return v
        if m := re.match(r"^\{(.*) \? '([^']*)' : '([^']*)'\}$", v):
            return m[2] if truth(m[1]) else m[3]
        return truth(v[1:-1])

    def truth(text: str) -> bool:
        said = text.replace("||", " or ").replace("&&", " and ")
        return bool(eval(said, {"__builtins__": {}, "floor": int}, dict(state)))  # noqa: S307  our own compiler's

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [x for x in map(walk, node) if x is not None]
        if not isinstance(node, dict):
            return node
        when = node.get("when") if isinstance(node.get("when"), dict) else {}
        out = {k: v for k, v in node.items() if k != "when"} | when.get(shape, {})
        if rest := {k: v for k, v in when.items() if k not in SHAPES}:
            out["when"] = rest
        for key in ("hidden", "class"):
            if key in out:
                out[key] = value(out[key])
        if out.get("hidden") is True:
            return None
        if out.get("hidden") is False:
            del out["hidden"]
        return {k: walk(v) for k, v in out.items()}

    return walk(copy.deepcopy(screen["document"]))
