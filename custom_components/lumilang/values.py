"""LumiLang values as the panel reads them (display-fleet FMT-29, V5.1): text outside braces, an expression inside.

The emitters write a value through these: `read` a state key, `calc` an expression, `check` a compare, `pick` between
two names. `keys_in` is the reverse, the state keys a value string reads (the key scans, the store's ports)."""

from __future__ import annotations

import base64
from functools import lru_cache
import hashlib
import re
from typing import Any

NAME = re.compile(r"[A-Za-z_./][A-Za-z0-9_.]*")
NAME_MAX = 63
_OWN = frozenset(
    {"i", "total", "g.uptime", "tick", "mm", "px", "deg"}
)  # an expression reads these itself: no state key


class Expr(str):
    """Expression text a `pick` branch is as it stands, not a name to quote."""


def quote(text: str) -> str:
    return "'" + text.replace("\\", "\\\\").replace("'", "\\'").replace("{", "\\{") + "'"


def literal(text: str) -> str:
    """A run of a template's plain text: braces and backslashes as letters."""
    return text.replace("\\", "\\\\").replace("{", "\\{")


def _operand(x: Any) -> str:
    if isinstance(x, Expr):
        return f"({x})"
    if isinstance(x, bool):
        return "1" if x else "0"
    if isinstance(x, (int, float)):
        text = repr(x)
        return text[:-2] if text.endswith(".0") else text
    return quote(str(x))


def _decimals(step: Any) -> int | None:
    """The decimals a `step` shows: the first of up to six that leaves it whole."""
    if isinstance(step, bool) or not isinstance(step, (int, float)) or step <= 0:
        return None
    for n in range(7):
        scaled = step * 10**n
        if abs(scaled - round(scaled)) <= 1e-9 * max(scaled, 1.0):
            return n
    return 6


def _key(key: str) -> str:
    if not NAME.fullmatch(key) or len(key) > NAME_MAX or key in ("i", "total"):
        raise ValueError(f"a value cannot read the key {key!r}")
    return key


def _shown(text: str, step: Any, digits: Any) -> str:
    if (n := _decimals(step)) is not None:
        text = f"fixed({text}, {n})"
    if isinstance(digits, int) and not isinstance(digits, bool) and digits > 0:
        text = f"pad({text}, {digits})"
    return text


def read(key: str, step: Any = None, digits: Any = None) -> str:
    """The value that reads a state key (`step` decimals as fixed, `digits` as pad)."""
    return "{" + _shown(_key(key), step, digits) + "}"


def tenths(key: str, mark: str, step: Any = None) -> str:
    """`read` of a number the panel itself changes, with the language's decimal mark: its whole part, `mark`, its
    decimals. The panel writes a point, and no text from Home Assistant follows a tap at once.  @req HA-310"""
    if mark == "." or not (n := _decimals(step)):
        return read(key, step)
    ten = 10**n
    size = f"round(abs({_key(key)}) * {ten})"  # rounded before it is split: 20.9999 is 21,0
    part = f"{size} % {ten}"
    sign = f"{{{key} < 0 ? '-' : ''}}"
    return f"{sign}{{floor({size} / {ten})}}{literal(mark)}{{{f'pad({part}, {n})' if n > 1 else part}}}"


def calc(expression: str, step: Any = None, digits: Any = None) -> str:
    """The value that is an expression."""
    if any(c in expression for c in "{}'"):
        raise ValueError(f"an expression holding a brace or a quote: {expression!r}")
    return "{" + _shown(expression, step, digits) + "}"


def cmp(left: str, op: str, right: Any) -> Expr:
    """`left op right` as expression text; `left` a key or an expression."""
    return Expr(f"{left if NAME.fullmatch(left) else f'({left})'} {op} {_operand(right)}")


def check(left: str, op: str, right: Any) -> str:
    """The value that compares a key or an expression."""
    return "{" + cmp(_key(left) if NAME.fullmatch(left) else left, op, right) + "}"


def pick(condition: str, then: Any, otherwise: Any = "") -> str:
    """The value that is `then` while `condition` (key or expression text) holds, else `otherwise`."""
    cond = str(condition)
    return "{" + f"{f'({cond})' if '?' in cond else cond} ? {_operand(then)} : {_operand(otherwise)}" + "}"


def chain(key: str, names: list[str], first: int = 1) -> Expr:
    """One of `names` for the key's value `first`, `first` + 1, ...; none else: a class list holds 8 entries."""
    out = "''"
    for n in range(first + len(names) - 1, first - 1, -1):
        out = f"{cmp(key, '==', n)} ? {quote(names[n - first])} : {out if out == chr(39) * 2 else f'({out})'}"
    return Expr(out)


# --- the reverse: what a value string reads --------------------------------------------------------------------


def _scan(s: str, at: int, quoted: bool, found: list[tuple[int, int, str]], texts: list[tuple[int, int]]) -> int:
    """The index after the template starting at `at` (at its closing quote when `quoted`); the names it reads go in
    `found` as (start, end, name), its quoted texts in `texts`."""
    while at < len(s):
        c = s[at]
        if c == "\\":
            at += 2
        elif quoted and c == "'":
            return at
        elif c == "{":
            at = _expression(s, at + 1, found, texts) + 1
        else:
            at += 1
    return at


def _expression(s: str, at: int, found: list[tuple[int, int, str]], texts: list[tuple[int, int]]) -> int:
    parens, operand = 0, True  # `operand`: an operand is next, so `/` or `.` starts a name, not an operator
    while at < len(s):
        c = s[at]
        if c == "'":
            end = _scan(s, at + 1, True, found, texts)
            texts.append((at + 1, end))
            at, operand = end + 1, False
            continue
        if c == "(":
            parens, operand = parens + 1, True
        elif c == ")":
            parens, operand = parens - 1, False
        elif c == "}" and not parens:
            return at
        elif (c.isalpha() or c == "_" or (operand and c in "./")) and (m := NAME.match(s, at)):
            if s[m.end() : m.end() + 1] != "(" and m.group(0) not in _OWN and not m.group(0).startswith("g."):
                found.append((at, m.end(), m.group(0)))
            at, operand = m.end(), False
            continue
        elif c.isdigit():
            while at < len(s) and (s[at].isdigit() or s[at] == "."):
                at += 1
            operand = False
            continue
        elif not c.isspace():
            operand = True
        at += 1
    return at


def _read(value: str) -> tuple[list[tuple[int, int, str]], list[tuple[int, int]]]:
    found: list[tuple[int, int, str]] = []
    texts: list[tuple[int, int]] = []
    if "{" in value:
        _scan(value, 0, False, found, texts)
    return found, texts


def lone_key(value: Any) -> str | None:
    """The key a value that is just one read names (`"{icon}"`), else None: a `src` binds a key as `{"$": key}`."""
    if isinstance(value, str) and value[:1] == "{" and value[-1:] == "}" and NAME.fullmatch(value[1:-1]):
        return None if value[1:-1] in _OWN else value[1:-1]
    return None


KEY_LEN = 32  # characters of a state key (the document language's)
SHORT = re.compile(r"e\.[a-z2-7]{6}")  # an entity's short name; no Home Assistant domain is `e`


@lru_cache(maxsize=65536)  # each look-up goes through every entity of the home
def short_name(entity_id: str) -> str:
    """The name that stands for an entity where a state key or a verb has no room for its id: always the same one."""
    digest = hashlib.sha256(entity_id.encode()).digest()
    return f"e.{base64.b32encode(digest[:5]).decode().lower()[:6]}"


def keys_in(value: str) -> list[str]:
    """The names a value string reads, in order (a leading `/` is a global's, kept); none for plain text."""
    return [name for _, _, name in _read(value)[0]]


_AFTER = re.compile(r"\s*(\S?)")
_WITH_TEXT = re.compile(r"\s*[!=]=\s*'")


def numeric_keys_in(value: str) -> set[str]:
    """The names a value string reads as numbers: those in an expression that does more than read them or compare them
    with a text (`{level > 5}`, `{fixed(sp, 1)}`), not a lone read (`{mode}`, `{mode == 'heat'}`)."""
    found, _ = _read(value)
    out = set()
    for start, end, name in found:
        # Only what stands beside the name is looked at: a text may name thousands.
        at = start - 1
        while at >= 0 and value[at].isspace():
            at -= 1
        before = value[at] if at >= 0 else ""
        after = _AFTER.match(value, end)[1]
        if before == "{" and after == "}":
            continue  # a lone read: text or number, as the state is
        if _WITH_TEXT.match(value, end):
            continue
        if before in ("?", ":") and after in (":", "}"):
            continue  # one side of a choice, shown as it is: `{on == 0 ? 'Off' : phase}`
        out.add(name)
    return out


def rename_keys(value: str, keys: dict[str, str]) -> str:
    """`value` with the keys it reads renamed by `keys`."""
    found, _ = _read(value)
    for start, end, name in reversed(found):
        if name in keys:
            value = value[:start] + keys[name] + value[end:]
    return value


def map_names(value: str, fn: Any) -> str:
    """`value` with each quoted text in its braces replaced by `fn(text)`: the names a pick chooses between."""
    _, texts = _read(value)
    for start, end in sorted(texts, reverse=True):
        value = value[:start] + fn(value[start:end]) + value[end:]
    return value


def quoted_names(value: str) -> list[str]:
    """The quoted texts in a value string's braces: the names a pick chooses between."""
    return [value[a:b] for a, b in _read(value)[1]]


def texts_named(value: str) -> tuple[int, int]:
    """How many keys a value reads and how many texts it names: its keys, each quoted text, and the value itself if it
    is more than one brace. The panel has room for a few of each (its VALUE_LIMITS)."""
    found, texts = _read(value)
    keys = len({name for _, _, name in found})
    lone = value.startswith("{") and _expression(value, 1, [], []) == len(value) - 1
    return keys, keys + len(texts) + (not lone)
