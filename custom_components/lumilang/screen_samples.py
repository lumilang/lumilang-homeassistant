"""Made-up values for the Connect sheet's preview, for what no device fills yet: without one a dial stands at its start
and its number is empty, so the screen does not look as it will. Only the preview reads them; a panel never gets one."""

from __future__ import annotations

import re
from typing import Any

from .bindings import numeric_keys
from .lumilang import _instances, _scoped, _walk
from .values import keys_in

ROWS = 3
MOST = 255
_HOLDER = re.compile(r"\{(?:\\.|[^{}\\])*\}")
_DIGITS = {"drum": ("shows",), "figure": ("v",)}  # nodes that show a number in a field other than `text`
_UNITS = (("°F", 70), ("°", 21.5), ("%", 60))


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _words(key: str) -> str:
    return re.split(r"[./]", key)[-1].replace("_", " ").capitalize()


def _middle(low: float, high: float, step: Any) -> float | int:
    value = (low + high) / 2
    if _number(step) and step > 0:
        value = low + round((value - low) / step) * step
    value = round(value, 4)
    return int(value) if value == int(value) else value


def _fields(node: Any) -> dict[str, bool]:
    """{name: read as a number} of a list's row: what its child reads as `.name`."""
    numeric = numeric_keys(node)
    found: dict[str, bool] = {}

    def visit(v: Any) -> None:
        names = keys_in(v) if isinstance(v, str) else []
        if isinstance(v, dict):
            names = [v["$"]] if isinstance(v.get("$"), str) else []
            for x in v.values():
                visit(x)
        elif isinstance(v, list):
            for x in v:
                visit(x)
        for name in names:
            if name.startswith("."):
                found[name[1:]] = name in numeric

    visit(node)
    return found


# @req HA-166
def samples(document: dict[str, Any], unknown: str | None = None) -> dict[str, Any]:
    """{state key: a sample} for the keys a text, a control or a list shows. A key read only elsewhere (a class, a
    picture, `hidden`) gets none: a made-up one could take parts off the screen. `unknown`:
    what stands for a text of which nothing is known; else a word made of its key."""
    numeric = numeric_keys(document)
    ranged: dict[str, Any] = {}
    listed: dict[str, Any] = {}
    united: dict[str, Any] = {}
    flags: set[str] = set()
    alone: set[str] = set()  # a text that is nothing but the value: a name as likely as a number
    shown: dict[str, Any] = {}
    digits: set[str] = set()

    for prefix, tree, params in _instances(document):

        def visit(node: dict[str, Any], prefix: str = prefix, params: frozenset[str] = params) -> None:
            def key_of(name: Any) -> str | None:
                if not isinstance(name, str) or name.startswith((".", "g.")) or name in params:
                    return None
                return _scoped(prefix, name)

            for field in _DIGITS.get(node.get("type"), ()):  # a drum's or a figure's number
                digit = node.get(field)
                for name in keys_in(digit) if isinstance(digit, str) else ():
                    if key := key_of(name):
                        shown.setdefault(key, None)
                        digits.add(key)
            text = node.get("text") if isinstance(node.get("text"), str) else node.get("note")  # a tile's note too
            for holder in _HOLDER.finditer(text) if isinstance(text, str) else ():
                after = text[holder.end() :].lstrip()
                if (
                    holder[0] == text.strip()
                    and len(inner := keys_in(holder[0])) == 1
                    and holder[0][1:-1].strip() == inner[0]
                ):
                    alone.update(k for k in [key_of(inner[0])] if k)
                for name in keys_in(holder[0]):
                    if not (key := key_of(name)):
                        continue
                    shown.setdefault(key, None)
                    for unit, value in _UNITS:
                        if after.startswith(unit):
                            united.setdefault(key, value)
                            break
            for field in ("value", "bind"):
                bound = node.get(field)
                names = keys_in(bound) if isinstance(bound, str) else []
                if isinstance(bound, dict):
                    names = [bound.get("$")]
                for name in names:
                    if not (key := key_of(name)):
                        continue
                    shown.setdefault(key, None)
                    spec = {**node, **bound} if isinstance(bound, dict) else node
                    low, high = spec.get("min", 0), spec.get("max", 100)
                    if _number(low) and _number(high) and (field == "bind" or "min" in spec or "max" in spec):
                        ranged.setdefault(key, _middle(low, high, spec.get("step")))
            if isinstance(checked := node.get("checked"), (str, dict)):
                # A level held against a bound ("{v > 0}") is no on/off: a 1 there would read as 1 %.
                compared = isinstance(checked, str) and ("<" in checked or ">" in checked)
                for name in keys_in(checked) if isinstance(checked, str) else [checked.get("$")]:
                    if key := key_of(name):
                        if not compared:
                            flags.add(key)
                        shown.setdefault(key, None)
            if isinstance(each := node.get("each"), dict) and (key := key_of(each.get("$"))):
                limit = each.get("limit")
                rows = min(ROWS, limit) if isinstance(limit, int) and limit > 0 else ROWS
                fields = _fields(node.get("children"))
                listed[key] = [
                    {n: (i + 1) * 20 if num else f"{_words(n)} {i + 1}" for n, num in fields.items()}
                    for i in range(rows)
                ]
            count, binding = node.get("count"), node.get("binding")
            if node.get("type") == "repeat" and isinstance(count, int) and isinstance(binding, dict):
                for source in binding.values():
                    name = source.get("$") if isinstance(source, dict) else source
                    if key := key_of(name):
                        listed[key] = [(i % 5 + 1) * 15 for i in range(max(0, min(count, MOST)))]

        _walk(tree, visit, skip="set")

    out: dict[str, Any] = {}
    for key in [*shown, *listed]:
        if key in listed:
            out[key] = listed[key]
        elif key in ranged:
            out[key] = ranged[key]
        elif key in united:
            out[key] = united[key]
        elif key in flags:
            out[key] = 1
        elif key in digits:
            out[key] = 20
        else:
            known = key in numeric and not (unknown is not None and key in alone)
            out[key] = 20 if known else (_words(key) if unknown is None else unknown)
    return out
