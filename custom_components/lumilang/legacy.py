"""Documents written before the value language, read once: a stored design's raw tile is taken to value strings on load
(designs.py format 3), and a document that still holds an old read form is named by `old_forms`.

The rules are display-fleet's tools/valuemigrate.py's, with a pick over a class list (a chain) added. Nothing else reads
or writes the old forms."""

from __future__ import annotations

import re
from typing import Any

from .lumilang import LumiLangError
from .values import literal, quote

FORMS = ("$", "expr")
WRITE_BACK = frozenset({"value", "checked", "src", "selected", "emit", "each", "change"})  # a control writes `$`'s key
KEPT = frozenset({"min", "max", "ease"})  # a form with these stays as written
COMPARE = {"eq": "==", "ne": "!=", "gt": ">", "lt": "<", "ge": ">=", "le": "<="}
NAME = re.compile(r"[A-Za-z_./][A-Za-z0-9_.]*")
NAME_MAX = 63
TEMPLATE_PARTS = 8


class _Keep(Exception):
    """A form with no value string: it stays as written."""


def lower(doc: Any) -> Any:
    """`doc` with every old read form rewritten as a value string; what has none stays as written."""
    return _walk(doc, None, None, [])


def _operand(x: Any) -> str:
    if isinstance(x, bool):
        return "1" if x else "0"
    if isinstance(x, (int, float)):
        text = repr(x)
        return text[:-2] if text.endswith(".0") else text
    if isinstance(x, str):
        return quote(x)
    if _old(x):
        return f"({_pick(x)})"
    if isinstance(x, list):
        return f"({_chain(x)})"
    if isinstance(x, dict) and list(x) == ["param"] and isinstance(x["param"], str):
        return x["param"]
    raise _Keep(f"an operand that is no number, text or pick: {x!r}")


def _old(v: Any) -> bool:
    return isinstance(v, dict) and ("$" in v) != ("expr" in v) and "type" not in v


def _source(old: dict[str, Any]) -> tuple[str, bool]:
    """The expression an old form reads (and whether it is a lone key): its key, or its expression."""
    form = "$" if "$" in old else "expr"
    text = old[form]
    if not isinstance(text, str) or not text.strip():
        raise _Keep(f"an empty or non-text {form}")
    if form == "$":
        if not NAME.fullmatch(text) or len(text) > NAME_MAX or text in ("i", "total"):
            raise _Keep(f"a $ key a value cannot name: {text!r}")
        return text, True
    if "{" in text or "'" in text:
        raise _Keep(f"an expression holding a brace or a quote: {text!r}")
    return re.sub(r"(?<![\w.])tick(?![\w.(])", "g.uptime", text), False


def _condition(old: dict[str, Any]) -> tuple[str, bool]:
    text, simple = _source(old)
    ops = [k for k in COMPARE if k in old]
    if len(ops) > 1:
        raise _Keep("two compares in one form")
    if not ops:
        return text, simple
    return f"{text if simple else f'({text})'} {COMPARE[ops[0]]} {_operand(old[ops[0]])}", False


def _pick(old: dict[str, Any]) -> str:
    text = _condition(old)[0]
    return f"{f'({text})' if '?' in text else text} ? {_operand(old.get('then', ''))} : {_operand(old.get('else', ''))}"


def _chain(entries: list[Any]) -> str:
    """Picks on one key, each for a value of its own, as one pick: a class list holds at most 8 entries."""
    keys = {(e.get("$"), e.get("eq")) for e in entries if _old(e) and set(e) == {"$", "eq", "then"}}
    if len(keys) != len(entries) or len({k for k, _ in keys}) != 1:
        raise _Keep("a list of picks that are not one chain")
    out = "''"
    for e in reversed(entries):
        out = f"{_condition(e)[0]} ? {_operand(e['then'])} : {out if out == chr(39) * 2 else f'({out})'}"
    return out


def _decimals(step: Any) -> int | None:
    """The decimals a `step` shows: the first of up to six that leaves it whole."""
    if isinstance(step, bool) or not isinstance(step, (int, float)) or step <= 0:
        return None
    for n in range(7):
        scaled = step * 10**n
        if abs(scaled - round(scaled)) <= 1e-9 * max(scaled, 1.0):
            return n
    return 6


def _text(old: dict[str, Any]) -> str:
    """The expression one old form is, between its braces: a pick, or a read (`step` as fixed, `digits` as pad)."""
    unknown = set(old) - set(FORMS) - set(COMPARE) - {"step", "digits", "then", "else"}
    if unknown:
        raise _Keep(f"options a value has no form for: {sorted(unknown)}")
    if "then" in old or "else" in old:
        return _pick(old)
    text = _condition(old)[0]
    if (decimals := _decimals(old["step"]) if "step" in old else None) is not None:
        text = f"fixed({text}, {decimals})"
    if isinstance(old.get("digits"), int) and not isinstance(old["digits"], bool) and old["digits"] > 0:
        text = f"pad({text}, {old['digits']})"
    return text


def _template(parts: list[Any]) -> str:
    if not 1 <= len(parts) <= TEMPLATE_PARTS:
        raise _Keep(f"a text list of {len(parts)} parts")
    out = ""
    for p in parts:
        if isinstance(p, str):
            out += literal(p)
        elif _old(p):
            out += "{" + _text({k: v for k, v in p.items() if k not in KEPT}) + "}"
        else:
            raise _Keep("a text list part that is no text and no value")
    return out


def _walk(v: Any, key: str | None, parent: str | None, left: list[str]) -> Any:
    if isinstance(v, list):
        if key == "text" and any(_old(p) for p in v):
            try:
                return _template(v)
            except _Keep as why:
                left.append(f"text: {why}")
                return v
        if key == "while":
            return [_look(e, left) for e in v]
        if key == "change":  # a watched change: its `$` or `expr` is what it watches
            return v
        return [_walk(x, key, parent, left) for x in v]
    if not isinstance(v, dict):
        return v
    if _old(v):
        return _form(v, key, parent, left)
    return {n: _walk(x, n, key, left) for n, x in v.items()}


def _form(old: dict[str, Any], key: str | None, parent: str | None, left: list[str]) -> Any:
    """One old form as its value string; the form itself where a control writes its key, or a binding array."""
    if (
        ("$" in old and key in WRITE_BACK and not (set(old) & (set(COMPARE) | {"then", "else"})))
        or key == "change"
        or (parent == "binding" and set(old) == {"$"})
    ):
        return old
    if set(old) & KEPT and not ("then" in old or "else" in old):
        return {n: m if n in FORMS else _walk(m, n, key, left) for n, m in old.items()}
    try:
        return "{" + _text(old) + "}"
    except _Keep as why:
        left.append(f"{key}: {why}")
        return old


def _look(entry: Any, left: list[str]) -> Any:
    """A `while` entry whose condition is a key or an expression: the condition goes in its `state`."""
    if isinstance(entry, dict) and ("$" in entry or "expr" in entry) and "state" not in entry:
        cond = {k: v for k, v in entry.items() if k in FORMS or k in COMPARE}
        try:
            text = _condition(cond)[0]
        except _Keep as why:
            left.append(f"while: {why}")
            return entry
        return {"state": "{" + text + "}", **{k: _walk(v, k, "while", left) for k, v in entry.items() if k not in cond}}
    return _walk(entry, "while", None, left)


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
        if _old(doc) and not (
            ("$" in doc and key in WRITE_BACK and not set(doc) & (set(COMPARE) | {"then", "else"}))
            or (parent == "binding" and set(doc) == {"$"})
            or set(doc) & KEPT
        ):
            found.append(path or "/")
        for k, x in doc.items():
            found += old_forms(x, f"{path}/{k}", k, key)
    elif isinstance(doc, list):
        if key == "text" and any(_old(p) for p in doc):
            found.append(path)
        for i, x in enumerate(doc):
            found += old_forms(x, f"{path}/{i}", key, parent)
    return found
