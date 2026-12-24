"""LumiLang expressions as the panel reads them: parse, print, evaluate, fold (display-fleet
panel/main/lumilang_expr.inc).

A mirror for the document optimiser (lumilangopt.py), held to the panel by tests/fixtures/lumiexpr_vectors.json, which
the panel's own lumiexpr_compile()/lumiexpr_eval() produced. Grammar and precedence as lumiexpr_compile(): ternary
(right-assoc) < `== !=` < `< > <= >=` < `+ -` < `* / %` < unary `- +` < primary. A literal is a float32 (`(float) val`),
evaluation is double, `/` and `%` by zero give 0, `round` is floor(x + 0.5), and a ternary evaluates every operand.

A tree is a tuple: ("num", f32, unit, text) with unit "", "mm" or "%"; ("name", n); ("neg", a); ("bin", op, a, b);
("call", f, (args,)); ("tern", c, a, b).
"""

from __future__ import annotations

import math
import struct
from typing import Any

FUNCS = {
    "cos": 1,
    "sin": 1,
    "min": 2,
    "max": 2,
    "clamp": 3,
    "floor": 1,
    "ceil": 1,
    "round": 1,
    "abs": 1,
    "pow": 2,
    "rand": 1,
}
# The panel's compile limits (lumilang_expr.h): past them it refuses the expression, so the optimiser leaves it as
# written.
MAX_INSTR, MAX_NAMES, NAME_LEN = 64, 8, 16
# Exactly rounded in IEEE double on every libm: a constant of these alone folds to what the panel computes.
EXACT_FUNCS = frozenset({"min", "max", "clamp", "floor", "ceil", "round", "abs"})
POINT_UNITS = (("mm", "mm"), ("vw", "vw"), ("vh", "vh"), ("%", "pct"))
PI = 3.14159265358979323846
# The panel's uptime in ms, read per frame and never a state key; `tick` is its deprecated alias (display-fleet UI-89).
CLOCK = frozenset({"g.uptime", "tick"})

Tree = tuple[Any, ...]


class ExprSyntax(ValueError):
    """Text lumiexpr_compile() refuses."""


def f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", x))[0]


def _alpha(c: str) -> bool:
    return c.isascii() and (c.isalpha() or c == "_")


def _alnum(c: str) -> bool:
    return c.isascii() and (c.isalnum() or c == "_")


def _digit(c: str) -> bool:
    return "0" <= c <= "9"


def accum(s: str) -> float:
    """lumiexpr_accum(): whole + frac / scale in double, then (float)."""
    whole, frac, scale, p = 0.0, 0.0, 1.0, 0
    while p < len(s) and _digit(s[p]):
        whole = whole * 10 + (ord(s[p]) - 48)
        p += 1
    if p < len(s) and s[p] == ".":
        p += 1
        while p < len(s) and _digit(s[p]):
            frac = frac * 10 + (ord(s[p]) - 48)
            scale *= 10
            p += 1
    return f32(whole + frac / scale)


def _name_end(s: str, i: int) -> int:
    """lumiexpr_name_end(): letters, digits, `_`, and a `.` before a letter."""
    while i < len(s) and (_alnum(s[i]) or (s[i] == "." and i + 1 < len(s) and _alpha(s[i + 1]))):
        i += 1
    return i


_LEVELS = (("==", "!="), ("<=", ">=", "<", ">"), ("+", "-"), ("*", "/", "%"))


class _Parser:
    def __init__(self, s: str) -> None:
        self.s, self.i = s, 0

    def peek(self) -> str:
        while self.i < len(self.s) and self.s[self.i] in " \t\r\n":
            self.i += 1
        return self.s[self.i] if self.i < len(self.s) else ""

    def number(self) -> Tree:
        s, st = self.s, self.i
        while self.i < len(s) and _digit(s[self.i]):
            self.i += 1
        if self.i < len(s) and s[self.i] == ".":
            self.i += 1
            if not (self.i < len(s) and _digit(s[self.i])):
                raise ExprSyntax("a dot with no digit after it")
            while self.i < len(s) and _digit(s[self.i]):
                self.i += 1
        text = s[st : self.i]
        unit = ""
        if s.startswith("mm", self.i):
            unit, self.i = "mm", self.i + 2
        elif s.startswith("%", self.i):
            unit, self.i = "%", self.i + 1
        elif self.i < len(s) and _alpha(s[self.i]):
            raise ExprSyntax("an unknown unit")
        return ("num", accum(text), unit, text)

    def ident(self, st: int) -> Tree:
        self.i = _name_end(self.s, self.i)
        name = self.s[st : self.i]
        if self.peek() == "(" and not name.startswith("/"):
            if name not in FUNCS:
                raise ExprSyntax(f"no function {name}")
            self.i += 1
            args: list[Tree] = []
            if self.peek() != ")":
                while True:
                    args.append(self.ternary())
                    if self.peek() == ",":
                        self.i += 1
                        continue
                    break
            if self.peek() != ")":
                raise ExprSyntax("a call without its )")
            self.i += 1
            if len(args) != FUNCS[name]:
                raise ExprSyntax(f"{name} takes {FUNCS[name]}")
            return ("call", name, tuple(args))
        return ("name", name)

    def primary(self) -> Tree:
        c = self.peek()
        if c == "(":
            self.i += 1
            e = self.ternary()
            if self.peek() != ")":
                raise ExprSyntax("a ( without its )")
            self.i += 1
            return e
        if _digit(c):
            return self.number()
        if _alpha(c):
            return self.ident(self.i)
        if c == "/" and self.i + 1 < len(self.s) and _alpha(self.s[self.i + 1]):  # `/key`, a component's global
            st = self.i
            self.i += 1
            self.i = _name_end(self.s, self.i)
            return ("name", self.s[st : self.i])
        raise ExprSyntax(f"unexpected {c!r}")

    def unary(self) -> Tree:
        c = self.peek()
        if c == "-":
            self.i += 1
            return ("neg", self.unary())
        if c == "+":
            self.i += 1
            return self.unary()
        return self.primary()

    def level(self, k: int) -> Tree:
        nxt = (lambda: self.level(k + 1)) if k + 1 < len(_LEVELS) else self.unary
        a = nxt()
        while True:
            self.peek()
            op = next((t for t in _LEVELS[k] if self.s.startswith(t, self.i)), None)
            if op is None:
                return a
            self.i += len(op)
            a = ("bin", op, a, nxt())

    def ternary(self) -> Tree:
        c = self.level(0)
        if self.peek() == "?":
            self.i += 1
            a = self.ternary()
            if self.peek() != ":":
                raise ExprSyntax("a ? without its :")
            self.i += 1
            return ("tern", c, a, self.ternary())
        return c


def parse(src: str) -> Tree:
    p = _Parser(src)
    if p.peek() == "":
        raise ExprSyntax("empty")
    e = p.ternary()
    if p.peek() != "":
        raise ExprSyntax("trailing text")
    return e


def desugar_points(src: str) -> str:
    """points_expr_desugar() (lumilang_line_expr.inc): `5mm` is `(5*mm)`, and `vw`, `vh`, `%` (`pct`) alike."""
    out, i, n = [], 0, len(src)
    while i < n:
        c = src[i]
        if _alpha(c):
            j = i
            while j < n and _alnum(src[j]):
                j += 1
            out.append(src[i:j])
            i = j
        elif _digit(c):
            j = i
            while j < n and _digit(src[j]):
                j += 1
            if j < n and src[j] == ".":
                j += 1
                while j < n and _digit(src[j]):
                    j += 1
            num = src[i:j]
            for suf, ident in POINT_UNITS:
                if src.startswith(suf, j):
                    out.append(f"({num}*{ident})")
                    j += len(suf)
                    break
            else:
                out.append(num)
            i = j
        else:
            out.append(c)
            i += 1
    return "".join(out)


# --- analysis ----------------------------------------------------------------


def names(e: Tree, acc: set[str] | None = None) -> set[str]:
    """The named bindings `e` reads (not `i`, `total`, `g.uptime` or its alias `tick`)."""
    acc = set() if acc is None else acc
    if e[0] == "name":
        if e[1] not in CLOCK and e[1] not in ("i", "total"):
            acc.add(e[1])
    else:
        for k in _kids(e):
            names(k, acc)
    return acc


def _kids(e: Tree) -> tuple[Tree, ...]:
    t = e[0]
    if t == "neg":
        return (e[1],)
    if t == "bin":
        return (e[2], e[3])
    if t == "call":
        return e[2]
    if t == "tern":
        return (e[1], e[2], e[3])
    return ()


def count(e: Tree) -> int:
    """Compiled instructions: one per node; parentheses and unary + emit none."""
    return 1 + sum(count(k) for k in _kids(e))


def is_const(e: Tree) -> bool:
    """lumiexpr_is_const(): no name, `i`, `total`, `g.uptime` or `rand`, and no `mm` or `%` literal."""
    t = e[0]
    if t == "num":
        return e[2] == ""
    if t == "name":
        return False
    if t == "call" and e[1] == "rand":
        return False
    return all(is_const(k) for k in _kids(e))


def compiles(e: Tree) -> bool:
    """Within the panel's compile limits."""
    ns = names(e)
    return count(e) <= MAX_INSTR and len(ns) <= MAX_NAMES and all(len(n) < NAME_LEN for n in ns)


# --- evaluation ----------------------------------------------------------------


def evaluate(e: Tree, env: dict[str, float] | None = None) -> float:
    """lumiexpr_eval() of `e` (a named binding missing from `env` reads 0). Raises on what the panel would not
    compute exactly here (`rand`, a unit literal, a libm domain error)."""
    env = env or {}
    t = e[0]
    if t == "num":
        if e[2]:
            raise ValueError("a unit literal needs the glass")
        return float(e[1])
    if t == "name":
        return float(env.get("tick" if e[1] in CLOCK else e[1], 0.0))
    if t == "neg":
        return -evaluate(e[1], env)
    if t == "tern":
        c, a, b = evaluate(e[1], env), evaluate(e[2], env), evaluate(e[3], env)
        return a if c != 0.0 else b
    if t == "bin":
        return _binop(e[1], evaluate(e[2], env), evaluate(e[3], env))
    v = [evaluate(a, env) for a in e[2]]
    return _call(e[1], v)


def _binop(op: str, a: float, b: float) -> float:
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if op == "/":
        return a / b if b != 0.0 else 0.0
    if op == "%":
        return _libm(math.fmod, a, b) if b != 0.0 else 0.0
    return float({"==": a == b, "!=": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op])


def _floor(x: float, up: bool = False) -> float:
    """C's floor()/ceil(): a zero keeps the sign of `x` (ceil(-0.5) is -0), and inf or NaN is itself."""
    if not math.isfinite(x):
        return x
    r = float(math.ceil(x) if up else math.floor(x))
    return math.copysign(0.0, x) if r == 0 else r


def _libm(fn: Any, *a: float) -> float:
    """A libm call as C makes it: a domain error is NaN, an overflow infinity."""
    try:
        return fn(*a)
    except ValueError:
        return math.nan
    except OverflowError:
        neg = a[0] < 0 and len(a) == 2 and a[1] == int(a[1]) and int(a[1]) % 2 == 1
        return -math.inf if neg else math.inf


def _call(f: str, v: list[float]) -> float:
    if f == "cos":
        return _libm(math.cos, v[0] * (PI / 180.0))
    if f == "sin":
        return _libm(math.sin, v[0] * (PI / 180.0))
    if f == "min":
        return v[0] if v[0] < v[1] else v[1]
    if f == "max":
        return v[0] if v[0] > v[1] else v[1]
    if f == "clamp":
        x = v[0]
        if x < v[1]:
            x = v[1]
        if x > v[2]:
            x = v[2]
        return x
    if f == "floor":
        return _floor(v[0])
    if f == "ceil":
        return _floor(v[0], up=True)
    if f == "round":
        return _floor(v[0] + 0.5)
    if f == "abs":
        return abs(v[0])
    if f == "pow":
        if v[0] == 0.0 and v[1] < 0:  # a pole: C's pow gives infinity, signed by an odd integer power of -0
            odd = v[1] == int(v[1]) and int(v[1]) % 2 == 1 if math.isfinite(v[1]) else False
            return math.copysign(math.inf, v[0]) if odd else math.inf
        return _libm(math.pow, v[0], v[1])
    raise ValueError(f"{f} is not computed here")


# --- printing --------------------------------------------------------------------

_PREC = {"==": 1, "!=": 1, "<": 2, ">": 2, "<=": 2, ">=": 2, "+": 3, "-": 3, "*": 4, "/": 4, "%": 4}


def num_text(x: float) -> str | None:
    """The shortest decimal whose lumiexpr_accum() is the float32 `x` (x >= 0, finite), or None."""
    want = f32(x)
    if want == int(want) and want < 1e15:
        return str(int(want))
    for places in range(1, 40):
        s = (f"{want:.{places}f}").rstrip("0").rstrip(".")
        if accum(s) == want:
            return s
    return None


def _prec(e: Tree, points: bool) -> int:
    t = e[0]
    if t == "bin":
        return 6 if points and _sugared(e) else _PREC[e[1]]
    if t == "tern":
        return 0
    if t == "neg":
        return 5
    return 6


def _sugared(e: Tree) -> str | None:
    """`5mm` in a points expression: the (5*mm) a unit suffix desugars to."""
    if e[0] == "bin" and e[1] == "*" and e[2][0] == "num" and e[2][2] == "" and e[3][0] == "name":
        for suf, ident in POINT_UNITS:
            if e[3][1] == ident:
                return e[2][3] + suf
    return None


def to_text(e: Tree, points: bool = False) -> str:
    """Compact text that parses back to `e` (`points`: through points_expr_desugar() first)."""
    t = e[0]
    if t == "num":
        return e[3] + e[2]
    if t == "name":
        return e[1]
    if points and (s := _sugared(e)):
        return s
    if t == "neg":
        inner = to_text(e[1], points)
        return "-" + (f"({inner})" if _prec(e[1], points) < 5 or inner.startswith(("-", "+")) else inner)
    if t == "call":
        return f"{e[1]}({','.join(to_text(a, points) for a in e[2])})"
    if t == "tern":
        c = to_text(e[1], points)
        return f"{f'({c})' if _prec(e[1], points) == 0 else c}?{to_text(e[2], points)}:{to_text(e[3], points)}"
    op, a, b = e[1], e[2], e[3]
    p = _PREC[op]
    la, lb = to_text(a, points), to_text(b, points)
    if _prec(a, points) < p:
        la = f"({la})"
    if _prec(b, points) <= p:  # left-associative: an equal-precedence right operand keeps its parentheses
        lb = f"({lb})"
    if op == "%" and la[-1:].isdigit():  # `50%3` would read as a percent literal
        return f"{la} %{lb}"
    return la + op + lb


def canonical_literals(e: Tree) -> Tree:
    """Every literal written in its shortest text for the same float32."""
    t = e[0]
    if t == "num":
        text = num_text(e[1])
        return e if text is None or len(text) >= len(e[3]) else ("num", e[1], e[2], text)
    if t == "name":
        return e
    if t == "neg":
        return ("neg", canonical_literals(e[1]))
    if t == "bin":
        return ("bin", e[1], canonical_literals(e[2]), canonical_literals(e[3]))
    if t == "call":
        return ("call", e[1], tuple(canonical_literals(a) for a in e[2]))
    return ("tern", canonical_literals(e[1]), canonical_literals(e[2]), canonical_literals(e[3]))


# --- folding ---------------------------------------------------------------------


def _foldable(e: Tree) -> bool:
    """A constant whose value this host computes bit for bit as the panel does."""
    if not is_const(e):
        return False
    stack = [e]
    while stack:
        x = stack.pop()
        if x[0] == "call" and x[1] not in EXACT_FUNCS:
            return False
        stack.extend(_kids(x))
    return True


def _literal(v: float) -> Tree | None:
    """A literal (or -literal) the panel reads back as exactly `v`, or None."""
    if not math.isfinite(v):
        return None
    neg = v < 0 or (v == 0 and math.copysign(1.0, v) < 0)
    a = -v if neg else v
    text = num_text(a)
    if f32(a) != a or text is None:
        return None
    lit: Tree = ("num", a, "", text)
    return ("neg", lit) if neg else lit


def fold(e: Tree) -> Tree:
    """Each maximal constant subtree as the one literal the panel would compute it to. Exact: a subtree folds only
    when its double is a float32 (a literal's only values) and every operation in it is exactly rounded; a ternary
    with a constant condition keeps the chosen branch only when the other names nothing, so what the expression
    reads, and whether it compiles, never change."""
    t = e[0]
    if t in ("num", "name"):
        return e
    if t == "neg":
        e = ("neg", fold(e[1]))
    elif t == "bin":
        e = ("bin", e[1], fold(e[2]), fold(e[3]))
    elif t == "call":
        e = ("call", e[1], tuple(fold(a) for a in e[2]))
    else:
        c = fold(e[1])
        a, b = fold(e[2]), fold(e[3])
        if _foldable(c):
            pick, drop = (a, b) if evaluate(c) != 0.0 else (b, a)
            if is_const(drop):
                return pick
        e = ("tern", c, a, b)
    if e[0] == "neg" and e[1][0] == "num":
        return e
    if _foldable(e):
        try:
            lit = _literal(evaluate(e))
        except (ValueError, OverflowError, ZeroDivisionError):
            lit = None
        if lit is not None and count(lit) < count(e):
            return lit
    return e


def rewrite(src: str, points: bool = False) -> str | None:
    """`src` folded and printed compactly, when that is shorter and compiles to the same program; else None."""
    try:
        tree = parse(desugar_points(src) if points else src)
    except ExprSyntax:
        return None
    if not compiles(tree):
        return None
    new = canonical_literals(fold(tree))
    text = to_text(new, points)
    if len(text) >= len(src):
        return None
    try:
        again = parse(desugar_points(text) if points else text)
    except ExprSyntax:
        return None
    if _strip_text(again) != _strip_text(new):
        return None
    return text


def _strip_text(e: Tree) -> Tree:
    """A tree compared as the compiler sees it: a literal's float32 and unit, not its digits."""
    t = e[0]
    if t == "num":
        return ("num", e[1], e[2])
    if t == "name":
        return e
    if t == "neg":
        return ("neg", _strip_text(e[1]))
    if t == "bin":
        return ("bin", e[1], _strip_text(e[2]), _strip_text(e[3]))
    if t == "call":
        return ("call", e[1], tuple(_strip_text(a) for a in e[2]))
    return ("tern", _strip_text(e[1]), _strip_text(e[2]), _strip_text(e[3]))
