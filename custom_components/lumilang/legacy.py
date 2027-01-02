"""The old read forms, from before the value language: a document that still holds one is named by `old_forms` and
refused, for it would be drawn as text. Nothing writes them."""

from __future__ import annotations

from typing import Any

from .lumilang import LumiLangError

FORMS = ("$", "expr")
WRITE_BACK = frozenset({"value", "checked", "src", "selected", "emit", "each", "change"})  # a control writes `$`'s key
KEPT = frozenset({"min", "max", "ease"})  # a form with these stays as written
COMPARE = {"eq": "==", "ne": "!=", "gt": ">", "lt": "<", "ge": ">=", "le": "<="}


def old(v: Any) -> bool:
    return isinstance(v, dict) and ("$" in v) != ("expr" in v) and "type" not in v


def refuse(document: dict[str, Any]) -> None:
    """Raise for a document that still holds one: it would be drawn as text."""
    if left := old_forms(document):
        more = f" and {len(left) - 1} more" if len(left) > 1 else ""
        raise LumiLangError(
            f"the document holds old value forms at {left[0]}{more}: "
            "write them as value strings (LumiLang's valuemigrate tool does)"
        )


def old_forms(doc: Any, path: str = "", key: str | None = None, parent: str | None = None) -> list[str]:
    """Where `doc` still holds an old read form: a `$` that no control writes (or a compare or pick of one), an `expr`,
    a text list. A form that has a value string is named; `$` where a control writes, a binding array's, and a form with
    a range or an ease are no leftovers."""
    found: list[str] = []
    if isinstance(doc, dict):
        if old(doc) and not (
            ("$" in doc and key in WRITE_BACK and not set(doc) & (set(COMPARE) | {"then", "else"}))
            or (parent == "binding" and set(doc) == {"$"})
            or set(doc) & KEPT
        ):
            found.append(path or "/")
        for k, x in doc.items():
            found += old_forms(x, f"{path}/{k}", k, key)
    elif isinstance(doc, list):
        if key == "text" and any(old(p) for p in doc):
            found.append(path)
        for i, x in enumerate(doc):
            found += old_forms(x, f"{path}/{i}", key, parent)
    return found
