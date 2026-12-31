"""A picture that names a camera and not the camera's picture, read as the picture (HA-82).

`"src": "{camera.door}"` is what an AI, and a person, writes for the camera's picture. The state of a camera is a word,
so it is rewritten to `{camera.door.entity_picture}` where a document or a drawn tile is read, before anything judges
it. The judgement (assistant_document.py) is none the wiser: it holds the rewritten name to what it holds any other.
"""

from __future__ import annotations

from collections.abc import Container, Mapping
import re
from typing import Any

from .values import KEY_LEN, SHORT, short_name

DOMAINS = ("camera", "image", "media_player")  # their picture is one Home Assistant serves
PICTURE = ".entity_picture"
_ENTITY = re.compile(rf"(?:{'|'.join(DOMAINS)})\.[a-z0-9_]+")


def is_pictured(name: str) -> bool:
    """Whether a name is an entity's that has a picture, or a short name, which may be one."""
    return bool(_ENTITY.fullmatch(name) or SHORT.fullmatch(name))


def _named(src: Any) -> str | None:
    """The one entity `src` is, by its id or short name: `{camera.door}`, `camera.door` or `{"$": "camera.door"}`."""
    if isinstance(src, dict) and set(src) == {"$"}:
        src = src["$"]
    if not isinstance(src, str):
        return None
    text = src.strip()
    name = text[1:-1].strip() if text.startswith("{") and text.endswith("}") else text
    return name if is_pictured(name) else None


def _says_state(name: str, binding: Any) -> bool:
    """Whether a binding of that name shows the entity's own state: a word, so never what a picture reads."""
    if isinstance(binding, dict) and set(binding) <= {"entity_id", "as"}:
        binding = binding.get("entity_id")
    return isinstance(binding, str) and binding == name


def _own_names(value: Any) -> tuple[set[str], set[str]]:
    """(the keys of the document's objects, a `set`'s among them; the names a list gives its rows)."""
    names, rows, waiting = set[str](), set[str](), [value]
    while waiting:
        found = waiting.pop()
        if isinstance(found, dict):
            names.update(str(k).lstrip("/") for k in found)
            if isinstance(alias := found.get("as"), str):
                rows.add(alias)
            if isinstance(given := found.get("binding"), dict):
                rows.update(map(str, given))
            waiting += found.values()
        elif isinstance(found, list):
            waiting += found
    return names, rows


def key_of(entity: str) -> str:
    """The state key of its picture; by its short name where the id leaves no room (controls.keyed)."""
    return (entity if len(entity) + len(PICTURE) <= KEY_LEN else short_name(entity)) + PICTURE


def rewritten(
    value: Any, bindings: Mapping[str, Any] | None = None, given: Container[str] = ()
) -> tuple[Any, set[str]]:
    """(`value` with every such `src` read as the entity's picture, the entities named so); itself when there is none.
    A name that `bindings`, `given` (its values) or the document itself fills with something is that, not the entity."""
    bound, found = bindings or {}, set[str]()
    own: tuple[set[str], set[str]] | None = None

    def fills(name: str) -> bool:
        nonlocal own
        if own is None:
            own = _own_names(value)
        filled = name in bound and not _says_state(name, bound[name])
        first = name.partition(".")[0]
        return filled or name in given or first in given or first in bound or name in own[0] or first in own[1]

    def walk(node: Any) -> Any:
        if isinstance(node, list):
            return [walk(v) for v in node]
        if not isinstance(node, dict):
            return node
        out = {k: walk(v) for k, v in node.items()}
        if (name := _named(node.get("src"))) is not None and not fills(name):
            found.add(name)
            out["src"] = "{" + key_of(name) + "}"
        return out

    out = walk(value)
    return (out, found) if found else (value, found)


def bindings_of(entities: set[str]) -> dict[str, str]:
    """What fills the pictures `rewritten` found, for a document that carries its bindings. A short name says which
    entity only to who can look it up."""
    return {key_of(e): e + PICTURE for e in sorted(entities) if not SHORT.fullmatch(e)}
