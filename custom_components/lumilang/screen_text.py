"""Changes to a screen's text that leave the rest of it as it was written. @req HA-150

A screen somebody imported is theirs: keys the editor does not know, their spacing, their order. So a change is spliced
into the JSON or XML text at the one part it is about; nothing is parsed and written out again.

A part is a node, named by where it stands: `r` is the root, `l0` the first layer's root, `r/1/0` the first child of
the root's second child (a shape's points are no parts).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
import json
from json.decoder import scanstring  # type: ignore[attr-defined]
import re
from typing import Any
from xml.parsers import expat
from xml.sax.saxutils import escape

from .lumilang import _POINT_TAGS, _SHAPES, xml_to_json


class TextError(ValueError):
    """The change cannot be made to this text: `no_part`, `no_text`, `cannot_add`."""


def is_xml(text: str) -> bool:
    return text.lstrip("\ufeff \t\r\n").startswith("<")


def raw(text: str) -> dict[str, Any]:
    """The document as written, its notes and unknown keys kept."""
    return xml_to_json(text) if is_xml(text) else json.loads(text)


def walk(doc: dict[str, Any]) -> list[tuple[str, int, dict[str, Any]]]:
    """(path, depth, node) of every part, in the order it is written."""
    out: list[tuple[str, int, dict[str, Any]]] = []

    def visit(node: Any, path: str, depth: int) -> None:
        if not isinstance(node, dict):
            return
        out.append((path, depth, node))
        children = node.get("children")
        for i, child in enumerate(children if isinstance(children, list) else []):
            visit(child, f"{path}/{i}", depth + 1)

    visit(doc.get("root"), "r", 0)
    layers = doc.get("layers")
    for i, layer in enumerate(layers if isinstance(layers, list) else []):
        visit(layer.get("root") if isinstance(layer, dict) else None, f"l{i}", 0)
    return out


# --- JSON: where each value stands ---

_SPACE = re.compile(r"[ \t\r\n]*")
_DECODER = json.JSONDecoder()


@dataclass
class _Value:
    start: int
    end: int
    members: dict[str, _Value] = field(default_factory=dict)
    items: list[_Value] = field(default_factory=list)


def _skip(text: str, i: int) -> int:
    return _SPACE.match(text, i).end()  # type: ignore[union-attr]


def _scan(text: str, i: int) -> _Value:
    """The value at `i` of a text already known to parse."""
    opener = text[i]
    if opener not in "{[":
        return _Value(i, _DECODER.raw_decode(text, i)[1])
    out, i = _Value(i, 0), _skip(text, i + 1)
    while text[i] not in "}]":
        if opener == "{":
            name, i = scanstring(text, i + 1)
            i = _skip(text, _skip(text, i) + 1)  # past the colon
        value = _scan(text, i)
        if opener == "{":
            out.members[name] = value
        else:
            out.items.append(value)
        i = _skip(text, value.end)
        if text[i] == ",":
            i = _skip(text, i + 1)
    out.end = i + 1
    return out


def _tree(text: str) -> _Value:
    return _scan(text, _skip(text, 1 if text.startswith("\ufeff") else 0))


def _json_node(tree: _Value, path: str) -> tuple[_Value, _Value | None, int]:
    """(the node, its parent's `children` array, its place in it) at `path`."""
    head, *steps = path.split("/")
    try:
        node = tree.members["root"] if head == "r" else tree.members["layers"].items[int(head[1:])].members["root"]
        array, at = None, 0
        for step in steps:
            array, at = node.members["children"], int(step)
            node = array.items[at]
    except (KeyError, IndexError, ValueError) as err:
        raise TextError("no_part") from err
    return node, array, at


def _cut(text: str, array: _Value, at: int) -> str:
    item = array.items[at]
    if len(array.items) == 1:
        return text[: array.start + 1] + text[array.end - 1 :]
    if at + 1 < len(array.items):
        return text[: item.start] + text[array.items[at + 1].start :]
    return text[: array.items[at - 1].end] + text[item.end :]


def _indent(text: str, at: int) -> str | None:
    """The blank before `at` on its line; None where something else stands before it."""
    line = text[text.rfind("\n", 0, at) + 1 : at]
    return line if not line.strip() and "\n" in text[:at] else None


def _dumped(value: Any, indent: str | None, step: str) -> str:
    if indent is None:
        return json.dumps(value, ensure_ascii=False)
    return json.dumps(value, ensure_ascii=False, indent=step).replace("\n", "\n" + indent)


def _step(text: str) -> str:
    """One level of this text's own indentation."""
    found = re.search(r"\n([ \t]+)", text)
    return found[1] if found else " "


def _eol(text: str) -> str:
    return "\r\n" if "\r\n" in text else "\n"


def _append_json(text: str, value: _Value, what: Any) -> str:
    """`what` after the last item of the array `value`."""
    if not value.items:
        return text[: value.start + 1] + json.dumps(what, ensure_ascii=False) + text[value.end - 1 :]
    last = value.items[-1]
    indent = _indent(text, last.start)
    join = ", " if indent is None else ",\n" + indent
    new = (join + _dumped(what, indent, _step(text))).replace("\n", _eol(text))
    return text[: last.end] + new + text[last.end :]


# --- XML: where each element stands ---


@dataclass
class _Element:
    tag: str
    start: int  # of `<`
    inner: int  # past the start tag
    close: int = 0  # of `</tag>`; `inner` for an element that closes itself
    end: int = 0
    attrs: dict[str, str] = field(default_factory=dict)
    kids: list[_Element] = field(default_factory=list)


_TAG = re.compile(rb"<(?:[^>\"']|\"[^\"]*\"|'[^']*')*>")


def _elements(data: bytes) -> _Element:
    parser, stack = expat.ParserCreate(), [_Element("", 0, 0)]

    def start(tag: str, attrs: dict[str, str]) -> None:
        at = parser.CurrentByteIndex
        element = _Element(tag, at, _TAG.match(data, at).end(), attrs=attrs)  # type: ignore[union-attr]
        stack[-1].kids.append(element)
        stack.append(element)

    def end(_tag: str) -> None:
        element = stack.pop()
        if data[element.inner - 2 : element.inner] == b"/>":
            element.close = element.end = element.inner
        else:
            element.close = parser.CurrentByteIndex
            element.end = data.index(b">", element.close) + 1

    parser.StartElementHandler, parser.EndElementHandler = start, end
    try:
        parser.Parse(data, True)
    except expat.ExpatError as err:  # a declared encoding the text is not in
        raise TextError("no_part") from err
    return stack[0].kids[0]


def _parts(element: _Element) -> list[_Element]:
    return [k for k in element.kids if not (element.tag in _SHAPES and k.tag in _POINT_TAGS)]


def _xml_node(data: bytes, path: str) -> tuple[_Element, _Element]:
    """(the node, its parent) at `path`."""
    top = _elements(data)
    head, *steps = path.split("/")
    try:
        if head == "r":
            parent = top
            node = next(k for k in top.kids if k.tag not in ("classes", "components", "layer"))
        else:
            parent = [k for k in top.kids if k.tag == "layer"][int(head[1:])]
            node = parent.kids[0]
        for step in steps:
            parent, node = node, _parts(node)[int(step)]
    except (IndexError, ValueError) as err:
        raise TextError("no_part") from err
    return node, parent


def _element(node: dict[str, Any]) -> str:
    """A new part as XML: a dotted attribute for what is nested, its text as its body."""

    def attrs(value: dict[str, Any], prefix: str) -> str:
        return "".join(
            attrs(v, f"{prefix}{k}.")
            if isinstance(v, dict)
            else f' {prefix}{k}="{escape(str(v), {chr(34): "&quot;"})}"'
            for k, v in value.items()
            if k not in ("type", "text") or prefix
        )

    tag, body = node["type"], node.get("text")
    return f"<{tag}{attrs(node, '')}" + ("/>" if body is None else f">{escape(body)}</{tag}>")


def _bytes_splice(data: bytes, start: int, end: int, new: str) -> str:
    return (data[:start] + new.encode() + data[end:]).decode()


# --- the changes ---


def remove(text: str, path: str) -> str:
    if "/" not in path:
        raise TextError("no_part")  # a screen keeps its root
    if not is_xml(text):
        _, array, at = _json_node(_tree(text), path)
        assert array is not None
        return _cut(text, array, at)
    data = text.encode()
    node, _ = _xml_node(data, path)
    start = node.start
    line = data.rfind(b"\n", 0, start)
    if line >= 0 and not data[line:start].strip():  # its own line goes with it
        start = line - (data[line - 1 : line] == b"\r")
    return _bytes_splice(data, start, node.end, "")


def set_text(text: str, path: str, value: str) -> str:
    """The text a part shows, replaced; only a part that has one."""
    if not is_xml(text):
        node, _, _ = _json_node(_tree(text), path)
        if (old := node.members.get("text")) is None or text[old.start] != '"':
            raise TextError("no_text")
        return text[: old.start] + json.dumps(value, ensure_ascii=False) + text[old.end :]
    data = text.encode()
    node, _ = _xml_node(data, path)
    if "text" in node.attrs:
        tag = data[node.start : node.inner].decode()
        quoted = '"' + escape(value, {'"': "&quot;"}) + '"'
        tag = re.sub(r"(\stext\s*=\s*)(\"[^\"]*\"|'[^']*')", lambda m: m[1] + quoted, tag, count=1)
        return _bytes_splice(data, node.start, node.inner, tag)
    body = data[node.inner : node.close]
    if node.kids or b"<!--" in body or not body.strip():
        raise TextError("no_text")
    return _bytes_splice(data, node.inner, node.close, escape(value))


def container(doc: dict[str, Any]) -> str:
    """Where a new part goes: the screen's first row or column, the root first."""
    for path, _, node in walk(doc):
        if isinstance(node.get("children"), list) or node.get("type") in ("col", "row"):
            return path
    raise TextError("cannot_add")


def append(text: str, path: str, child: dict[str, Any]) -> str:
    """`child` as the last part of the one at `path`."""
    if not is_xml(text):
        tree = _tree(text)
        node, _, _ = _json_node(tree, path)
        if (array := node.members.get("children")) is not None:
            return _append_json(text, array, child)
        last = max((v.end for v in node.members.values()), default=node.start + 1)
        comma = ", " if node.members else ""
        return text[:last] + f'{comma}"children": {json.dumps([child], ensure_ascii=False)}' + text[last:]
    data = text.encode()
    node, _ = _xml_node(data, path)
    new = _element(child)
    if node.close == node.end:  # <col/>
        tag = data[node.start : node.inner - 2].decode().rstrip()
        return _bytes_splice(data, node.start, node.end, f"{tag}>{new}</{node.tag}>")
    if node.kids:
        last = node.kids[-1]
        line = data.rfind(b"\n", 0, last.start)
        line -= line > 0 and data[line - 1 : line] == b"\r"
        blank = data[line : last.start].decode() if line >= 0 and not data[line : last.start].strip() else ""
        return _bytes_splice(data, last.end, last.end, blank + new)
    return _bytes_splice(data, node.close, node.close, new)


def edit_needs(text: str, change: Callable[[list[Any]], list[Any]]) -> str:
    """A JSON screen's `_needs` ports changed, its other keys kept; a screen without them as it is."""
    if is_xml(text):
        return text
    tree = _tree(text)
    if (needs := tree.members.get("_needs")) is None:
        return text
    value = json.loads(text[needs.start : needs.end])
    if not isinstance(value, dict) or not isinstance(value.get("ports"), list):
        return text
    ports = change(value["ports"])
    if ports == value["ports"]:
        return text
    # Entry by entry, so that the others stay as they were written: a change only takes some away or adds at the end.
    have = value["ports"]
    for at in reversed([i for i, port in enumerate(have) if port not in ports]):
        text = _cut(text, _tree(text).members["_needs"].members["ports"], at)
    for port in ports[sum(port in ports for port in have) :]:
        text = _append_json(text, _tree(text).members["_needs"].members["ports"], port)
    return text
