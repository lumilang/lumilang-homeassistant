"""What a tile's text reads on the glass: a value string (`{on == 1 ? '{lvl}%' : word}`) worked out as the panel does,
for the forms our tiles use. The panel's own answers are in the page and renderer tests."""

from __future__ import annotations

import math
import re
from typing import Any

_TOKEN = re.compile(r"\s*(\d+(?:\.\d+)?|[A-Za-z_][\w.]*|==|!=|<=|>=|&&|\|\||[-+*/%<>?:(),])")
_RANKS = (("||",), ("&&",), ("==", "!="), ("<", ">", "<=", ">="), ("+", "-"), ("*", "/", "%"))
_FUNCS = {
    "round": lambda x: math.floor(x + 0.5),
    "fixed": lambda x, n: f"{x:.{int(n)}f}",
    "pad": lambda x, n: str(int(x)).zfill(int(n)),
    "floor": math.floor,
    "abs": abs,
}


def _plain(x: Any) -> str:
    return f"{x:.6f}".rstrip("0").rstrip(".") if isinstance(x, float) else "" if x is None else str(x)


def _end(s: str, i: int) -> int:
    """The index after the quoted text or the braces that open at `i`, either of which holds the other."""
    close, i = {"'": "'", "{": "}"}[s[i]], i + 1
    while s[i] != close:
        i = _end(s, i) if s[i] == "{" or (s[i] == "'" and close == "}") else i + 1
    return i + 1


class _Expr:
    def __init__(self, s: str, read: Any) -> None:
        self.read, self.all, i = read, [], 0
        while s[i:].strip():
            i += len(s[i:]) - len(s[i:].lstrip())
            j = _end(s, i) if s[i] == "'" else _TOKEN.match(s, i).end()
            self.all.append(s[i:j].strip())
            i = j

    def take(self, *wanted: str) -> str | None:
        return self.all.pop(0) if self.all and (not wanted or self.all[0] in wanted) else None

    def choice(self) -> Any:
        found = self.rank(0)
        if not self.take("?"):
            return found
        yes, _, no = self.choice(), self.take(":"), self.choice()
        return yes if found else no

    def rank(self, k: int) -> Any:
        if k == len(_RANKS):
            return self.one()
        a = self.rank(k + 1)
        while op := self.take(*_RANKS[k]):
            a = self.join(op, a, self.rank(k + 1))
        return a

    def join(self, op: str, a: Any, b: Any) -> Any:
        if op in ("==", "!="):
            return (a == b) == (op == "==")
        if op in ("||", "&&"):
            return bool(a or b) if op == "||" else bool(a and b)
        a, b = (x if isinstance(x, int | float) else 0 for x in (a, b))
        return {"<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b, "+": a + b, "-": a - b, "*": a * b}.get(
            op, b and (a / b if op == "/" else math.fmod(a, b))
        )

    def one(self) -> Any:
        t = self.take()
        if t in ("(", "-"):
            x = self.choice() if t == "(" else -self.one()
            return x if t == "-" or self.take(")") else None
        if t[0] == "'":
            return value(t[1:-1], self.read)
        if t[0].isdigit():
            return float(t) if "." in t else int(t)
        if not self.take("("):
            return self.read(t)
        args = [self.choice()]
        while self.take(","):
            args.append(self.choice())
        self.take(")")
        return _FUNCS[t](*args)


def value(text: Any, read: Any) -> str:
    """`text` with each `{...}` in it worked out; `read` gives a state key's value."""
    out, i, text = "", 0, str(text)
    while i < len(text):
        j = _end(text, i) if text[i] == "{" else i + 1
        out += _plain(_Expr(text[i + 1 : j - 1], read).choice()) if text[i] == "{" else text[i]
        i = j
    return out


def node_of(v: Any, tid: str) -> dict[str, Any] | None:
    if isinstance(v, dict) and v.get("id") == tid:
        return v
    kids = v.values() if isinstance(v, dict) else v if isinstance(v, list) else ()
    return next((found for kid in kids if (found := node_of(kid, tid))), None)


def said(document: dict[str, Any], state: dict[str, Any], tid: str = "t0") -> str:
    """A tile's text as a person reads it: a number beside its unit, a heating's mode before its reading."""
    node = node_of(document["root"], tid)
    if node["type"] == "climate":
        now = value(node["now"], state.get).removesuffix(" ·")
        return " · ".join(x for x in (state[f"{tid}.mode"], now) if x)
    if "num" in node:
        gone = value(node["none"], state.get) == "True"
        return f"{'' if gone else value(node['num'], state.get)} {value(node['unit'], state.get)}".strip()
    return value(node["say"], state.get).strip() if "say" in node else str(state.get(f"{tid}.txt", ""))
