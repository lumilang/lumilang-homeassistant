"""The gate a document an assistant wrote passes before it is kept, tried or put on a panel.

A panel fetches a picture whose `src` is a web link, so a link that holds a state would carry it out of the house. The
document language hands a value on in many ways: a `set`, a parameter, a list's row, a sample, a binding's map. None of
them is read for what it means here. Whatever is written anywhere under a name counts as a value of that name, a `src`
is followed from name to name, and one that could end at a link, or at nothing this module can name, is refused.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
import re
from typing import Any

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant

from .bindings import ADDRESS
from .lumilang import LumiLangError
from .messages import Reason
from .values import NAME
from .write_out import WriteOutError, Written, async_write_out, needs_writing

_CLOCK = "g.time."
_LONGEST = 1000  # characters of an expression; the document language stops at 255
_BRACKETS = 40  # in one expression; each pair of them is read again
_REPORTED = "{\\}"  # stands for a text an entity reports; reads as no picture
_SOURCES = ("entity_id", "attribute", "camera", "template")  # what a binding reads, not a value it shows
_PICTURES = ("entity_picture", "icon")  # the attributes whose value is a picture Home Assistant or its integration made
_DOMAINS = {*Platform, "automation", "group", "input_boolean", "input_button", "input_datetime", "input_number"} | {
    "input_select",
    "input_text",
    "person",
    "schedule",
    "script",
    "sun",
    "timer",
    "zone",
    "counter",
    "alert",
    "plant",
}


EXAMPLE = "{camera.front_door}"  # a picture a person can write


class Refused(LumiLangError):
    """An assistant's document that could carry what the house reports to an address outside it."""


def _objects(value: Any) -> Iterator[dict[str, Any]]:
    """Every object in it, itself included, at any depth."""
    waiting = [value]
    while waiting:
        found = waiting.pop()
        if isinstance(found, dict):
            yield found
            waiting += found.values()
        elif isinstance(found, list):
            waiting += found


def _texts(value: Any) -> Iterator[str]:
    """Every text in it, the keys of its objects aside."""
    waiting = [value]
    while waiting:
        found = waiting.pop()
        if isinstance(found, str):
            yield found
        elif isinstance(found, (list, dict)):
            waiting += found.values() if isinstance(found, dict) else found


def _last(name: str) -> str:
    return name.rpartition(".")[2].lstrip("/")


def _parts(text: str) -> Iterator[tuple[int, str]]:
    """(index, character) of an expression where no quote and no bracket is open. ValueError when one stays open, or
    when a quoted text quotes in turn: its braces are then not closed before the next quote."""
    if len(text) > _LONGEST or text.count("(") > _BRACKETS:
        raise ValueError(text)
    pieces = text.split("'")
    if any(re.search(r"[{}]", p) for p in pieces[::2]):
        raise ValueError(text)
    if any(re.search(r"[{}]", re.sub(r"\{[^{}]*\}", "", p)) for p in pieces[1::2]):
        raise ValueError(text)
    depth, quoted = 0, False
    for at, mark in enumerate(text):
        if mark == "'":
            quoted = not quoted
        elif not quoted and mark in "()":
            depth += 1 if mark == "(" else -1
        elif not quoted and not depth:
            yield at, mark
    if quoted or depth:
        raise ValueError(text)


def _branches(expression: str) -> list[str]:
    """What an expression can give: a pick's branches, its conditions left out; itself when it picks nothing."""
    found, waiting = [], [expression]
    while waiting:
        text = waiting.pop().strip()
        marks = [(at, mark) for at, mark in _parts(text) if mark in "?:"]
        if not marks:
            if text.startswith("(") and text.endswith(")") and not any(True for _ in _parts(text)):
                waiting.append(text[1:-1])
            else:
                found.append(text)
            continue
        if marks[0][1] != "?":
            raise ValueError(text)
        open_picks = 0
        for at, mark in marks:
            open_picks += 1 if mark == "?" else -1
            if not open_picks:
                waiting += [text[marks[0][0] + 1 : at], text[at + 1 :]]
                break
        else:
            raise ValueError(text)
    return found


def _reads(value: Any, read: set[int], links: set[str] | None = None) -> set[str]:
    """The names whose value `value` can come to; ValueError when it could be a link, or cannot be read. `read`: the
    lists and objects read before, whose names are known. With `links`, a link written whole is noted there instead."""
    names: set[str] = set()
    waiting = [value]
    while waiting:
        found = waiting.pop()
        if isinstance(found, (list, dict)):
            if id(found) in read:
                continue
            read.add(id(found))
        if isinstance(found, list):
            waiting += found
        elif isinstance(found, dict):
            for key, inner in found.items():
                if key in ("$", "param") and isinstance(inner, str):
                    names.add(inner)
                elif key == "expr" and isinstance(inner, str):
                    waiting.append("{" + inner + "}")
                elif key != "data":  # an image inline
                    waiting.append(inner)
        elif isinstance(found, str) and not found.startswith("mdi:"):  # after it all is part of an icon's name
            if ADDRESS.match(found):
                if links is None or "{" in found:
                    raise ValueError(found)
                links.add(found)
                continue
            if "{" not in found:
                continue
            if not (found.startswith("{") and found.endswith("}")) or "\\" in found:
                raise ValueError(found)  # texts and readings side by side
            for branch in _branches(found[1:-1]):
                if branch.startswith("'"):
                    if "'" in branch[1:-1] or not branch.endswith("'"):
                        raise ValueError(found)
                    waiting.append(branch[1:-1])
                elif "{" in branch or "}" in branch or "'" in branch:
                    raise ValueError(found)
                else:
                    names.update(NAME.findall(branch))
    return names


def _own(binding: Any) -> bool:
    """Whether what a binding shows, its map and default aside, is a picture whose address the house itself makes."""
    if isinstance(binding, str):  # an entity, or one of its attributes
        return binding.count(".") > 1 and binding.rpartition(".")[2] in _PICTURES
    if not isinstance(binding, dict):
        return False
    # Only an entity's value goes through the map: a calendar's titles, a forecast's rows come as they are.
    mapped = "entity_id" in binding and (binding.get("attribute") in _PICTURES or bool(binding.get("map")))
    return "camera" in binding or mapped


def _written(document: dict[str, Any], side: dict[str, Any]) -> tuple[dict[str, list[Any]], set[str]]:
    """({a key's last name: every value anywhere under it}, the names a list gives its rows)."""
    values, rows = defaultdict(list), set[str]()
    bindings = side.get("bindings") or {}
    shown = {
        key: [v for k, v in binding.items() if k not in _SOURCES]
        for key, binding in bindings.items()
        if isinstance(binding, dict)
    }
    for found in _objects([document, side.get("state") or {}, shown]):
        for key, value in found.items():
            values[_last(str(key))].append(value)
        if isinstance(alias := found.get("as"), str):
            rows.add(_last(alias))
    for key, binding in bindings.items():
        values[_last(key)] += [] if _own(binding) else [_REPORTED]  # what an entity reports is no address to ask
    return values, rows


def _reported_rows(document: dict[str, Any], values: dict[str, list[Any]]) -> bool:
    """Whether a list the document repeats over can be one an entity reports: any field of its rows may be a link."""
    waiting, seen = [found["each"] for found in _objects(document) if "each" in found], set[str]()
    while waiting:
        value = waiting.pop()
        if value is _REPORTED:
            return True
        for text in [value] if isinstance(value, str) else _texts(value):  # whole too: a `$` names any key
            for last in {_last(name) for name in [text, *NAME.findall(text)]} - seen:
                seen.add(last)
                waiting += values.get(last, [])
    return False


def _astray(document: dict[str, Any], side: dict[str, Any]) -> str | None:
    """The first value a picture could take that is, or could be, a link; None when there is none."""
    values, rows = _written(document, side)
    return _follow(values, rows, _reported_rows(document, values), "src")


def _follow(
    values: dict[str, list[Any]], rows: set[str], reported: bool, start: str, links: set[str] | None = None
) -> str | None:
    """`_astray` from the name `start`; with `links`, links written whole are noted there and pass."""
    waiting, seen, read = [start], {start}, set[int]()
    while waiting:
        for value in values[waiting.pop()]:
            try:
                names = _reads(value, read, links)
            except ValueError as err:
                return str(err)
            for name in names:
                last = _last(name)
                if not last or last in rows or (name.startswith("g.") and not name.startswith(_CLOCK)):
                    return name
                if reported and (name.startswith(".") or name.partition(".")[0] in rows):
                    return f"{name} (a row of a list an entity reports)"
                domain, _, rest = name.strip("./").partition(".")
                if domain in _DOMAINS and rest and not ("." in rest and last in _PICTURES):
                    return name  # what an entity reports
                if last not in values and not (domain in _DOMAINS and rest):
                    return f"{name} (no sample, binding or `set` gives it a value)"
                if last not in seen:
                    seen.add(last)
                    waiting.append(last)
    return None


class Sources:
    """Where each picture of a document could come from, for a document somebody else wrote (HA-287)."""

    def __init__(self, document: dict[str, Any], side: dict[str, Any]) -> None:
        self.values, self.rows = _written(document, side)
        self.reported = _reported_rows(document, self.values)
        self.scripted = scripted(document)

    def of(self, src: Any) -> set[str] | None:
        """The links written whole that `src` can come to; None when it cannot be told where it leads."""
        links: set[str] = set()
        self.values["\0"] = [src]  # no document has a name like it
        if _follow(self.values, self.rows, self.reported, "\0", links) is not None:
            return None
        if self.scripted:  # a script can put a value together under any name it sets
            try:
                if _reads(src, set(), set()):
                    return None
            except ValueError:
                return None
        return links


def scripted(document: Any) -> bool:
    """Whether the document carries a `script`, at its top or on a node: code, not a drawing. Read without recursion,
    since somebody else wrote how deep it goes. A `map`'s or a value's own word `script` is none."""
    waiting: list[Any] = [document]
    while waiting:
        found = waiting.pop()
        if isinstance(found, dict):
            if found.get("script") and (found is document or "type" in found):
                return True
            waiting.extend(found.values())
        elif isinstance(found, list):
            waiting.extend(found)
    return False


def refusal(document: dict[str, Any], sidecar: dict[str, Any] | None = None) -> str | None:
    """Why no assistant's document like this is taken, None when it is. It is judged as a panel gets it: one with
    library parts, whose own names and links show only once they are written out, is never taken as it is."""
    if not isinstance(document, Written) and needs_writing(document):
        return "it holds library parts, `scale`, `ticks` or `needle`, and is judged only once they are written out"
    side = sidecar or {}
    if scripted(document):
        return "script: it could put a link together; do it without one"
    if isinstance(icons := document.get("icons"), dict) and "provider" in icons:
        return "icons.provider: the panel would ask an address outside the house for each icon"
    if (found := _astray(document, side)) is not None:
        return _reason(found)
    return None


def _reason(found: str) -> Reason:
    """Why a picture that comes to `found` is not taken, and what to do instead."""
    part = found.partition(" (")[0][:120]  # without the note for an assistant beside a name
    if ADDRESS.search(found):
        return Reason("picture_outside", part=part)
    domain, _, rest = found.strip("./").partition(".")
    if domain in _DOMAINS and rest:
        return Reason("picture_no_picture", part=part, example=EXAMPLE)
    return Reason("picture_unknown", part=part, example=EXAMPLE)


async def async_refusal(
    hass: HomeAssistant, document: dict[str, Any], sidecar: dict[str, Any] | None = None
) -> str | None:
    """`refusal` of the document as a panel would get it; one that can't be written out is refused with the reason."""
    try:
        written = await async_write_out(hass, document)
    except WriteOutError as err:
        return str(err)
    return await hass.async_add_executor_job(refusal, written, sidecar)
