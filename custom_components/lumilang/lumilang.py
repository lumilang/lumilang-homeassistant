"""LumiLang documents: parse JSON or XML, and refuse what the panel certainly would.

The full checker (lumilangcheck) is JavaScript and needs the target's manifest;
it stays in display-fleet's tools. Here a document is held to the structure
every panel refuses outright, and the panel's own render report
(up/lumilang/report) is surfaced for everything else.

The XML form is display-fleet's tools/lumilang-xml/SPEC.md, read into the same
JSON that lumilangxml.js's xmlToJson produces (tests/test_lumilang.py holds pairs).
"""

from __future__ import annotations

from collections.abc import Container, Mapping
import json
import re
from typing import Any
from xml.etree import ElementTree as ET

from .own_picture import rewritten
from .values import keys_in

NODE_TYPES = frozenset(
    {
        "box",
        "row",
        "col",
        "spacer",
        "label",
        "image",  # display-fleet UI-60
        "button",
        "arc",
        "bar",
        "slider",
        "toggle",
        "scale",
        "line",
        "polygon",
        "repeat",
        "shapes",
        "input",  # a text, password or PIN field (HA-191)
    }
)
SWIPES = frozenset({"left", "right", "up"})
KEY_MAX = 15  # bytes: a longer key the panel writes (a drag's, a `set`'s), scoped, is refused


class LumiLangError(ValueError):
    """A document the panel would refuse."""


def strip_notes(v: Any) -> Any:
    """`v` without its `_` members at every depth: notes the panel drops on parse, so they are never sent."""
    if isinstance(v, dict):
        return {k: strip_notes(x) for k, x in v.items() if not (isinstance(k, str) and k.startswith("_"))}
    return [strip_notes(x) for x in v] if isinstance(v, list) else v


DEEPEST = 200  # nested objects and lists; what reads a document here calls itself once or twice per level


def _deeper_than(value: Any, limit: int) -> bool:
    level = [value]
    for _ in range(limit):
        parts = [v.values() if isinstance(v, dict) else v for v in level if isinstance(v, (dict, list))]
        if not (level := [inner for part in parts for inner in part]):
            return False
    return True


# Lists and objects ending together, at most, in what comes from outside. orjson, which writes what Home Assistant sends
# and saves, writes past its buffer when 32 of them do (GHSA-x24x-6cph-g679); the rest is for what is written around
# it. @req HA-111
MOST_ENDS = 24


def ends_together(value: Any) -> int:
    """How many lists and objects end at one place in `value`, at most: each is the last thing in the one around it."""
    most, level = 0, [(value, 1)]
    while level:
        inner: list[tuple[Any, int]] = []
        for part, ends in level:
            if isinstance(part, dict):
                part = list(part.values())
            elif not isinstance(part, list):
                continue
            most = max(most, ends)
            inner += [(x, 1) for x in part[:-1]]
            inner += [(x, ends + 1) for x in part[-1:]]
        level = inner
    return most


def parse_outside(value: Any) -> dict[str, Any]:
    """`parse_document` for a document somebody else wrote."""
    document = parse_document(value)
    if ends_together(document) > MOST_ENDS:
        raise LumiLangError(f"more than {MOST_ENDS} lists and objects end together")
    return document


def parse_document(value: Any, bindings: Mapping[str, Any] | None = None, given: Container[str] = ()) -> dict[str, Any]:
    """A document from a mapping, JSON text or XML text, checked and without its notes. A picture that names a camera
    reads its picture (own_picture.py), unless `bindings` or `given`, the keys of its values, fill that name."""
    try:
        document, _ = rewritten(_parsed(value), bindings, given)
        return document
    except (AttributeError, TypeError, RecursionError) as err:  # a list where an object belongs, a text without end
        raise LumiLangError(f"not a document: {err}") from err


def _parsed(value: Any) -> dict[str, Any]:
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("<"):
            doc = xml_to_json(text)
        else:
            try:
                doc = json.loads(text)
            except json.JSONDecodeError as err:
                raise LumiLangError(f"not JSON: {err}") from err
    else:
        doc = value
    if _deeper_than(doc, DEEPEST):
        raise LumiLangError(f"nested more than {DEEPEST} deep")
    doc = strip_notes(doc)
    check_document(doc)
    return doc


# A document's components written out: how deep one may hold another, and how many instances in all.
# What components write out: how deep they nest, how often one stands, and how many values their copies hold together
# (a long text counting as one per 64 characters). Every walk over a written-out document costs as much.
NESTED_COMPONENTS, INSTANCES, WRITTEN = 8, 2000, 200_000


def bound_components(doc: dict[str, Any], times: int = 1) -> None:
    """Refuse components that nest too deep, one inside itself among them, or write out too much: `times` the limits."""
    comps = {k: c for k, c in (doc.get("components") or {}).items() if isinstance(c, dict)}
    # A component: (the instances it writes out, the values they and it hold, how deep they nest)
    sizes: dict[str, tuple[int, int, int]] = {}

    def size(value: Any, depth: int) -> tuple[int, int, int, int]:
        count = written = own = height = 0
        waiting = [value]
        while waiting:
            x = waiting.pop()
            own += 1 + (len(x) // 64 if isinstance(x, str) else 0)
            if isinstance(x, dict):
                name = x.get("type")
                if isinstance(name, str) and name in comps:
                    if name not in sizes and depth < NESTED_COMPONENTS:
                        n, held, more, deep = size(comps[name].get("root"), depth + 1)
                        sizes[name] = (n, held + more, deep)
                    inner, held, deep = sizes.get(name, (0, 0, NESTED_COMPONENTS))
                    count, written, height = count + 1 + inner, written + held, max(height, 1 + deep)
                    if height > NESTED_COMPONENTS:
                        raise LumiLangError(f"components: they nest deeper than {NESTED_COMPONENTS}")
                    if count > times * INSTANCES:
                        raise LumiLangError(f"components: written out more than {times * INSTANCES} times")
                    if written > times * WRITTEN:
                        raise LumiLangError("components: written out, they are too large")
                waiting.extend(x.values())
            elif isinstance(x, list):
                waiting.extend(x)
        return count, own, written, height

    size({k: v for k, v in doc.items() if k != "components"}, 0)


def check_document(doc: Any) -> None:
    """Refuse a document whose structure no panel accepts."""
    if not isinstance(doc, dict):
        raise LumiLangError("a document is an object")
    if doc.get("lumilang") != 1:
        raise LumiLangError("'lumilang' must be 1 (the only version a panel knows)")
    if not isinstance(doc.get("id"), str) or not doc["id"]:
        raise LumiLangError("'id' names the document")
    if not isinstance(doc.get("root"), dict):
        raise LumiLangError("'root' is the node tree")
    swipe = (doc.get("on") or {}).get("swipe") or {}
    for direction, action in swipe.items():
        if direction not in SWIPES:
            raise LumiLangError(f"on.swipe.{direction}: only left, right and up exist")
        # A `set` turns it on the panel (display-fleet #1447); firmware from before it only emits.
        local = isinstance(action, dict) and action and set(action) <= {"emit", "set"}
        if not (isinstance(action, str) or (local and isinstance(action.get("set", {}), dict))):
            raise LumiLangError(f"on.swipe.{direction}: a swipe emits, sets local state, or both")
    components = set(doc.get("components") or {})
    parts = bool(doc.get("use"))  # a type may be a library's part: checked once written out (write_out.py)
    ids: set[str] = set()
    roots = [("root", doc["root"])]
    layers = [x for x in doc.get("layers") or [] if isinstance(x, dict)]
    comps = {k: c for k, c in (doc.get("components") or {}).items() if isinstance(c, dict)}
    roots += [(f"layers/{n}/root", x.get("root")) for n, x in enumerate(layers)]
    roots += [(f"components/{k}/root", c.get("root")) for k, c in comps.items()]
    bound_components(doc)
    for path, node in roots:
        # A component's ids are scoped by each instance's, so they are unique within its body only.
        in_component = path.startswith("components/")
        _check_node(node, path, set() if in_component else ids, components, parts, 0, in_component)


def _check_node(
    node: Any,
    path: str,
    ids: set[str],
    components: set[str],
    parts: bool,
    depth: int,
    component_root: bool = False,
    drawn: bool = False,
) -> None:
    """`drawn`: inside a `shapes` node, whose children are shapes (a path, a face), the renderer's to judge."""
    if depth > 32:
        raise LumiLangError(f"{path}: nested deeper than 32")
    if not isinstance(node, dict):
        raise LumiLangError(f"{path}: a node is an object")
    kind = node.get("type")
    if kind not in NODE_TYPES and kind not in components and not parts and not (drawn and isinstance(kind, str)):
        raise LumiLangError(f"{path}: unknown node type {kind!r}")
    nid = node.get("id")
    if (node.get("on") or node.get("drag")) and not isinstance(nid, str) and not component_root:
        raise LumiLangError(f"{path}: an interactive node needs an id, or its events cannot be attributed")
    if isinstance(nid, str):
        if nid in ids:
            raise LumiLangError(f"{path}: id {nid!r} is used twice")
        ids.add(nid)
    children = node.get("children", [])
    if not isinstance(children, list):
        raise LumiLangError(f"{path}.children: a list of nodes")
    for n, child in enumerate(children):
        inner = drawn or kind == "shapes"
        _check_node(child, f"{path}/children/{n}", ids, components, parts, depth + 1, drawn=inner)


def _instances(doc: dict[str, Any]) -> list[tuple[str, Any, frozenset[str]]]:
    """(scope prefix, subtree, the parameters it is given) for the document and, written out, every component
    instance in it."""
    comps = {k: c for k, c in (doc.get("components") or {}).items() if isinstance(c, dict)}
    top = {k: v for k, v in doc.items() if k != "components"}
    out: list[tuple[str, Any, frozenset[str]]] = []

    def walk(v: Any, prefix: str, depth: int, params: frozenset[str] = frozenset()) -> None:
        out.append((prefix, v, params))
        if depth > 8:
            return

        def find(x: Any) -> None:
            if isinstance(x, dict):
                if x.get("type") in comps and isinstance(x.get("id"), str):
                    own = comps[x["type"]].get("params") or {}
                    used: list[Any] = []  # a default it is not given reads the instance's own keys
                    _walk(comps[x["type"]].get("root"), lambda n: used.append(n.get("param")))
                    given = {k: v for k, v in own.items() if k in used and k not in x} if isinstance(own, dict) else {}
                    out.append((f"{prefix}{x['id']}.", given, frozenset()))
                    walk(comps[x["type"]].get("root"), f"{prefix}{x['id']}.", depth + 1, frozenset(own))
                for y in x.values():
                    find(y)
            elif isinstance(x, list):
                for y in x:
                    find(y)

        find(v)

    walk(top, "", 0)
    return out


def _scoped(prefix: str, name: str) -> str:
    return name[1:] if name.startswith("/") else prefix + name


def _walk(v: Any, visit: Any, skip: str | None = None) -> None:
    if isinstance(v, dict):
        visit(v)
        for k, x in v.items():
            if k != skip:
                _walk(x, visit, skip)
    elif isinstance(v, list):
        for x in v:
            _walk(x, visit, skip)


def state_keys(doc: dict[str, Any]) -> set[str]:
    """Every state key the document binds, with {"$": key} or in a value string, scoped by component instance; a name
    a `repeat`'s `binding` or `as` gives its children or a component's parameters is that one's own, not a key; so are
    `w` and `h`, a drawing group's size, in its `binding` and its shapes' `at` (UI-31); and a global (`g.`, UI-89) is
    the panel's."""
    keys: set[str] = set()

    def visit(
        v: Any, prefix: str, own: frozenset[str], local: frozenset[str] = frozenset(), drawn: bool = False
    ) -> None:
        if isinstance(v, list):
            for x in v:
                visit(x, prefix, own, local, drawn)
            return
        if isinstance(v, str):
            names = keys_in(v)
        elif isinstance(v, dict):
            names = [v["$"]] if isinstance(v.get("$"), str) else []
        else:
            return
        keys.update(_scoped(prefix, n) for n in names if not n.startswith((".", "g.")) and n not in local | own)
        if not isinstance(v, dict):
            return
        named, index = v.get("binding"), v.get("as")
        inner = local | set(named) if isinstance(named, dict) else local
        if isinstance(index, str):  # a repeat's own name for its index, and its count's
            inner |= {index, f"{index}_total"}
        group = v.get("type") == "shapes"
        for k, x in v.items():
            names_known = local if k == "binding" else inner
            if (group and k == "binding") or (drawn and k == "at"):
                names_known |= {"w", "h"}
            visit(x, prefix, own, names_known, drawn or group)

    for prefix, tree, params in _instances(doc):
        visit(tree, prefix, params)
    return keys


def written_keys(doc: dict[str, Any]) -> set[str]:
    """Every state key the panel writes itself (a `set` action's, a drag part's, the one a drag holds while a finger is
    down, an image's `age`), scoped by component instance."""
    keys: set[str] = set()
    for prefix, tree, _ in _instances(doc):

        def visit(v: dict[str, Any], prefix: str = prefix) -> None:
            written = v.get("set")
            names = list(written) if isinstance(written, dict) else [written]
            names.append(drag.get("pressed") if isinstance(drag := v.get("drag"), dict) else None)
            names.append(v.get("age") if v.get("type") == "image" else None)
            keys.update(_scoped(prefix, k) for k in names if isinstance(k, str))

        _walk(tree, visit)
    return keys


def panel_only_keys(doc: dict[str, Any]) -> set[str]:
    """The written keys no control reports: a view switch, an open drawer. A key an action writes and emits, or a drag
    writes on a node that emits, stands for something of the home: a blind's position, a setpoint."""  # @req HA-76
    reported: set[str] = set()
    for prefix, tree, _ in _instances(doc):

        def visit(node: dict[str, Any], prefix: str = prefix) -> None:
            if "emit" in node and "set" in node:
                reported.update(_scoped(prefix, key) for key in written_keys({"set": node["set"]}))
            if isinstance(node.get("drag"), dict) and emit_verbs({"on": node.get("on")}):
                ways = {part: way for part, way in node["drag"].items() if part != "pressed"}
                reported.update(_scoped(prefix, key) for key in written_keys({"drag": ways}))

        _walk(tree, visit, skip="set")
    return written_keys(doc) - reported


def emit_verbs(doc: dict[str, Any]) -> set[str]:
    """Every literal verb the document can emit, scoped by component instance."""
    verbs: set[str] = set()
    for prefix, tree, _ in _instances(doc):

        def action(a: Any, prefix: str = prefix) -> None:
            if isinstance(a, str):
                verbs.add(_scoped(prefix, a))
            elif isinstance(a, dict) and isinstance(a.get("emit"), str):
                verbs.add(_scoped(prefix, a["emit"]))

        def visit(v: dict[str, Any], action: Any = action) -> None:
            on = v.get("on")
            if isinstance(on, dict):
                for k, a in on.items():
                    for x in a.values() if k == "swipe" and isinstance(a, dict) else [a]:
                        action(x)

        _walk(tree, visit, skip="set")  # a `set` of a key named `on` is state, not events
    return verbs


def declared_verbs(doc: dict[str, Any]) -> set[str] | None:
    """The verbs a panel showing `doc` may emit: its literal ones; None when an `emit` is bound to state, whose verbs
    come with the items and are not known before they arrive (HA-26)."""
    bound = False

    def visit(v: dict[str, Any]) -> None:
        nonlocal bound
        bound = bound or isinstance(v.get("emit"), dict)

    _walk(doc, visit, skip="set")
    return None if bound else emit_verbs(doc)


def dead_parts(doc: dict[str, Any], handled: set[str], sent: set[str]) -> list[dict[str, str]]:
    """A control whose verb its producer does not answer, and a display bound to a key it never sends nor the panel
    writes: `{"part": "control"|"display", "name": verb or key}`. The producer says what it handles and sends."""
    # @req HA-12
    dead = [{"part": "control", "name": v} for v in sorted(emit_verbs(doc) - handled)]
    return dead + [{"part": "display", "name": k} for k in sorted(state_keys(doc) - sent - written_keys(doc))]


def count_nodes(node: Any, components: dict[str, Any]) -> int:
    """Widgets a node builds, its component instances written out, as the panel's cost_walk counts them."""
    if not isinstance(node, dict):
        return 0
    if node.get("type") == "repeat":  # no widget: its children, `count` times (lumilang_budget.inc cost_repeat)
        return int(node.get("count", 0)) * sum(count_nodes(c, components) for c in node.get("children") or [])
    comp = components.get(node.get("type"))
    own = count_nodes(comp["root"], components) if isinstance(comp, dict) else 1
    if node.get("type") in ("button", "arc") and "text" in node:
        own += 1  # the label it centres is a widget of its own
    if node.get("type") == "shapes":  # draws its children itself (UI-59)
        return own
    return own + sum(count_nodes(c, components) for c in node.get("children") or [])


# --- XML -> JSON (tools/lumilang-xml/SPEC.md) ----------------------------------

_NUMBER = re.compile(r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?$")
_TYPE = re.compile(r"^[a-z][a-z0-9_-]*$")
_STOP = " \t\r\n{}[]'=;"
_SPACE = " \t\r\n"
_RESERVED = frozenset({"lumilang", "classes", "class", "components", "component", "layer"})
_TEXT_CONTENT = frozenset({"label", "button"})
_SHAPES = frozenset({"line", "polygon"})
_POINT_TAGS = frozenset({"point", "points", "repeat"})
# A value that opens with `{` is an object when its first member is `name=value` (or it is `{}`); any other is a value
# string (FMT-29), a string as it is written.
_OBJECT_START = re.compile(r"^\{\s*(\}|(?:'(?:[^']|'')*'|[A-Za-z_$][A-Za-z0-9_$.-]*)\s*=(?!=))")


def _is_object(s: str) -> bool:
    return _OBJECT_START.match(s) is not None


def _quoted_end(s: str, i: int) -> int:
    """An XML-quoted text `'...'` (`''` is a quote in it) from the quote at `i`: the index past its closing quote."""
    i += 1
    while i < len(s):
        if s[i] == "'":
            if s[i + 1 : i + 2] != "'":
                return i + 1
            i += 1
        i += 1
    return len(s)


def _template_end(s: str, i: int, term: str) -> int:
    """A value string's template from `i` up to `term`: `\\` makes the next character literal."""
    while i < len(s) and s[i] != term:
        i = i + 2 if s[i] == "\\" else _expr_end(s, i + 1) if s[i] == "{" else i + 1
    return i


def _expr_end(s: str, i: int) -> int:
    """An expression of a value string from `i`, past its `{`: the index past the matching `}`."""
    while i < len(s) and s[i] != "}":
        i = _template_end(s, i + 1, "'") + 1 if s[i] == "'" else i + 1
    return min(i + 1, len(s))


def _object_end(s: str, i: int) -> int:
    """An object from its `{` at `i`: the index past its `}`; its quotes are XML's."""
    i += 1
    while i < len(s) and s[i] != "}":
        i = _quoted_end(s, i) if s[i] == "'" else _group_end(s, i) if s[i] == "{" else i + 1
    return min(i + 1, len(s))


def _group_end(s: str, i: int) -> int:
    """The index past the `{...}` group at `i`, an object or a value string, whichever it is."""
    return _object_end(s, i) if _is_object(s[i:]) else _expr_end(s, i + 1)


def _literal(tok: str) -> Any:
    if _NUMBER.match(tok):
        return float(tok) if any(c in tok for c in ".eE") else int(tok)
    return {"true": True, "false": False, "null": None}.get(tok, tok)


class _Values:
    """The attribute value syntax: plain, 'quoted', {key=value} object, {value string}, [list]."""

    def __init__(self, s: str) -> None:
        self.s, self.i = s, 0

    def fail(self, why: str) -> None:
        raise LumiLangError(f"{why} at {self.i} in {self.s!r}")

    def peek(self) -> str:
        return self.s[self.i] if self.i < len(self.s) else ""

    def spaces(self) -> None:
        while self.i < len(self.s) and self.s[self.i] in _SPACE:
            self.i += 1

    def item(self) -> Any:
        ch = self.peek()
        if ch == "{":
            return self.obj() if _is_object(self.s[self.i :]) else self.braced()
        if ch == "[":
            return self.lst()
        if ch == "'":
            v = self.raw()
            self.i += 1
            return v
        if not ch or ch in _STOP:
            self.fail(f"unexpected {ch}" if ch else "expected a value")
        a = self.i
        while self.i < len(self.s) and self.s[self.i] not in _STOP:
            self.i += 1
        tok = self.s[a : self.i]
        comma = tok.find(",")
        if comma > 0 and _NUMBER.match(tok[:comma]) and _NUMBER.match(tok[comma + 1 :]):
            return [_literal(tok[:comma]), _literal(tok[comma + 1 :])]
        return _literal(tok)

    def raw(self) -> str:
        """A quoted string; leaves i on the closing quote."""
        self.i += 1
        out = []
        while True:
            if self.i >= len(self.s):
                self.fail("unterminated '")
            if self.s[self.i] == "'" and self.s[self.i + 1 : self.i + 2] != "'":
                return "".join(out)
            out.append(self.s[self.i])
            self.i += 2 if self.s[self.i] == "'" else 1

    def word(self) -> str:
        if self.peek() == "'":
            v = self.raw()
            self.i += 1
            return v
        a = self.i
        while self.i < len(self.s) and self.s[self.i] not in _STOP:
            self.i += 1
        if a == self.i:
            self.fail("expected a name")
        return self.s[a : self.i]

    def separated(self, close: str | None = None) -> None:
        if self.i < len(self.s) and self.s[self.i] not in _SPACE and self.s[self.i] != close:
            self.fail("expected a space")
        self.spaces()

    def braced(self) -> str:
        """A `{...}` that is no object is a value string: the text from its `{` to its closing `}`, as written."""
        start, end = self.i, _group_end(self.s, self.i)
        if self.s[end - 1 : end] != "}" or end - start < 2:
            self.fail("unterminated {")
        self.i = end
        return self.s[start:end]

    def obj(self) -> dict[str, Any]:
        self.i += 1
        out: dict[str, Any] = {}
        self.spaces()
        while self.peek() != "}":
            if self.i >= len(self.s):
                self.fail("unterminated {")
            name = self.word()
            self.spaces()
            if self.peek() != "=":
                self.fail(f"expected = after {name}")
            self.i += 1
            self.spaces()
            if name in out:
                self.fail(f"{name} is given twice")
            out[name] = self.item()
            self.separated("}")
        self.i += 1
        return out

    def lst(self) -> list[Any]:
        self.i += 1
        out = []
        self.spaces()
        while self.peek() != "]":
            if self.i >= len(self.s):
                self.fail("unterminated [")
            out.append(self.item())
            self.separated("]")
        self.i += 1
        return out

    def top(self, tokens: bool) -> Any:
        if tokens:
            self.spaces()
            items = []
            while self.i < len(self.s):
                items.append(self.item())
                self.separated()
            if len(items) != 1:
                return items if items else ""
            self.i = 0
            self.spaces()
        elif self.s[:1] == "{" and not _is_object(self.s):
            return self.s  # a value string: the whole attribute, as written
        elif (self.s[:1] or " ") not in "{['":
            return _literal(self.s)
        v = self.item()
        self.spaces()
        if self.i < len(self.s):
            self.fail("text after the value")
        return v


def _css_form(v: str) -> bool:
    return not v.strip() or (v.lstrip()[0] not in "{['" and ":" in v)


def _value_end(s: str, i: int) -> int:
    """Where a declaration's value ends: the next `;` outside quotes, brackets and braces."""
    lists = 0
    while i < len(s) and (lists or s[i] != ";"):
        if s[i] == "{":
            i = _group_end(s, i)
        elif s[i] == "'":
            i = _quoted_end(s, i)
        else:
            lists += 1 if s[i] == "[" else -1 if s[i] == "]" else 0
            i += 1
    return i


def _declarations(s: str) -> list[tuple[str, str]]:
    out, i = [], 0
    while i < len(s):
        while i < len(s) and (s[i] in _SPACE or s[i] == ";"):
            i += 1
        if i >= len(s):
            break
        n0 = i
        while i < len(s) and s[i] not in ":;":
            i += 1
        name = s[n0:i].rstrip(_SPACE)
        if i >= len(s) or s[i] != ":":
            raise LumiLangError(f"expected : after {name}")
        i += 1
        while i < len(s) and s[i] in _SPACE:
            i += 1
        v0 = i
        i = _value_end(s, i)
        out.append((name, s[v0:i].rstrip(_SPACE)))
    return out


def _read_attrs(attrs: list[tuple[str, str]], obj: dict[str, Any], rename: dict[str, str] | None = None) -> None:
    rename = rename or {}
    dotted: set[int] = set()
    for name, value in attrs:
        segs = name.split(".")
        if "" in segs:
            raise LumiLangError(f"{name} has an empty name part")
        target = obj
        for seg in segs[:-1]:
            if seg not in target:
                target[seg] = {}
                dotted.add(id(target[seg]))
            elif id(target[seg]) not in dotted:
                raise LumiLangError(f"{seg} is given twice")
            target = target[seg]
        renamed = rename.get(name) if len(segs) == 1 else None
        last = renamed or segs[-1]
        if last in target:
            raise LumiLangError(f"{last} is given twice")
        target[last] = _Values(value).top(renamed == "class")


def _put(obj: dict[str, Any], key: str, value: Any) -> None:
    if key in obj:
        raise LumiLangError(f"{key} is given twice")
    obj[key] = value


def _text(el: ET.Element, allowed: bool) -> str | None:
    parts = [el.text or ""] + [k.tail or "" for k in el]
    if not any(p.strip() for p in parts):
        return None
    if not allowed:
        raise LumiLangError(f"text belongs in a <label> or a <button>, not in <{el.tag}>")
    return "".join(parts)


def _read_point(el: ET.Element) -> dict[str, Any]:
    _text(el, False)
    if len(el):
        raise LumiLangError("a <point> holds no elements")
    out: dict[str, Any] = {}
    _read_attrs(list(el.attrib.items()), out)
    return out


def _read_points(els: list[ET.Element], node: dict[str, Any]) -> None:
    pts: list[Any] = []
    _put(node, "points", pts)
    for el in els:
        if el.tag == "point":
            pts.append(_read_point(el))
        elif el.tag == "repeat":
            _text(el, False)
            body: dict[str, Any] = {}
            _read_attrs(list(el.attrib.items()), body)
            if len(el) > 1 or any(k.tag != "point" for k in el):
                raise LumiLangError("a points <repeat> holds one <point>")
            if len(el):
                _read_attrs(list(el[0].attrib.items()), body)
            pts.append({"repeat": body})
        else:
            if len(el):
                raise LumiLangError("<points> holds no elements")
            kind = el.attrib.get("kind")
            if set(el.attrib) - {"kind"}:
                raise LumiLangError("<points> takes only kind")
            if kind not in (None, "polar"):
                raise LumiLangError('kind is "polar" or absent')
            for tok in (el.text or "").split():
                a, _, b = tok.partition(",")
                if not (_ and _NUMBER.match(a) and _NUMBER.match(b)):
                    raise LumiLangError(f"{tok} is not a number pair")
                x, y = _literal(a), _literal(b)
                pts.append({"radius": x, "angle": y} if kind else [x, y])


def _read_node(el: ET.Element) -> dict[str, Any]:
    if el.tag in _RESERVED or not _TYPE.match(el.tag):
        raise LumiLangError(f"<{el.tag}> is not a node element")
    node: dict[str, Any] = {"type": el.tag}
    shape = el.tag in _SHAPES
    if shape and "points" in el.attrib:
        raise LumiLangError("a shape's points are elements, not an attribute")
    attrs = []
    for name, value in el.attrib.items():
        if name == "style" and _css_form(value):
            style: dict[str, Any] = {}
            _put(node, "style", style)
            _read_attrs(_declarations(value), style)
        else:
            attrs.append((name, value))
    _read_attrs(attrs, node, {"class": "class"})
    body = _text(el, el.tag in _TEXT_CONTENT)
    if body is not None:
        _put(node, "text", body)
    point_els = [k for k in el if shape and k.tag in _POINT_TAGS]
    if point_els:
        _read_points(point_els, node)
    kids = [k for k in el if k not in point_els]
    if kids:
        _put(node, "children", [_read_node(k) for k in kids])
    return node


def _read_classes(el: ET.Element, holder: dict[str, Any]) -> None:
    """A `<classes>` element: one `<class name="...">` each, its other attributes the class."""
    classes: dict[str, Any] = {}
    _put(holder, "classes", classes)
    for c in el:
        if c.tag != "class" or "name" not in c.attrib:
            raise LumiLangError('<classes> holds <class name="..."> elements')
        body: dict[str, Any] = {}
        _put(classes, c.attrib["name"], body)
        _read_attrs([(k, v) for k, v in c.attrib.items() if k != "name"], body)


def xml_to_json(xml: str) -> dict[str, Any]:
    """LumiLang XML to the LumiLang JSON document it spells."""
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as err:
        raise LumiLangError(f"not XML: {err}") from err
    if root.tag != "lumilang":
        raise LumiLangError("the document element is <lumilang>")
    doc: dict[str, Any] = {}
    _read_attrs(list(root.attrib.items()), doc, {"version": "lumilang"})
    _text(root, False)
    for el in root:
        if el.tag == "classes":
            _read_classes(el, doc)
        elif el.tag == "components":
            comps: dict[str, Any] = {}
            _put(doc, "components", comps)
            for c in el:
                if c.tag != "component" or "name" not in c.attrib:
                    raise LumiLangError('<components> holds <component name="..."> elements')
                own, *kids = list(c) if len(c) and c[0].tag == "classes" else [None, *c]
                if len(kids) != 1:
                    raise LumiLangError("a <component> holds an optional <classes>, then one root element")
                d: dict[str, Any] = {}
                _put(comps, c.attrib["name"], d)
                _read_attrs([(k, v) for k, v in c.attrib.items() if k != "name"], d)
                if own is not None:
                    _read_classes(own, d)
                d["root"] = _read_node(kids[0])
        elif el.tag == "layer":
            layer: dict[str, Any] = {}
            doc.setdefault("layers", []).append(layer)
            _read_attrs(list(el.attrib.items()), layer)
            if len(el) > 1:
                raise LumiLangError("a <layer> holds one root element")
            if len(el):
                layer["root"] = _read_node(el[0])
        else:
            _put(doc, "root", _read_node(el))
    return doc
