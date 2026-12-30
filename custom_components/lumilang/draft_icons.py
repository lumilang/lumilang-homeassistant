"""An icon an AI's drawing names by a value: `mdi:{sky}`, or `{sky}` where that holds a name.

A panel draws an outline only for a name it was sent, and a picture may never read a plain value of an entity, which
could be a link (assistant_document.py). So such a picture reads a binding of its own, whose `map` is written here from
what the entity can show: its own icon, a weather's conditions, a select's options, else the icon Home Assistant itself
gives each of its states. A name nothing here knows is left out and never fails an answer.  @req HA-270"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from contextvars import ContextVar
import re
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.icon import async_get_icons

from .assistant_document import ADDRESS
from .draft_read import icons_named
from .icons import WEATHER_MDI, mdi_name
from .values import quote

Known = Callable[[str], bool]
KEYED = re.compile(r"(mdi:[a-z0-9-]*)?\{\s*([a-z][a-z0-9_]*)\s*\}([a-z0-9-]*)")
BRANCH = re.compile(r"'(?:\\.|[^'\\])*'|(?<=[?:])\s*([a-z][a-z0-9_]*)\s*(?=[:)}])")  # a name a choice gives by a key
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
CHOICES = 5  # names written into one value: the panel reads 12 texts and keys of one
STATES = 40  # of a select's options, and of the states Home Assistant has an icon for

# By entity, the icons Home Assistant gives it: {"default": ..., "state": {...}, "state_attributes": {...}}.
OWN: ContextVar[Mapping[str, dict[str, Any]]] = ContextVar("lumilang_own_icons")


def _inputs(answer: dict[str, Any]) -> dict[str, dict[str, Any]]:
    given = answer.get("inputs")
    return {
        n: i
        for n, i in (given.items() if isinstance(given, dict) else ())
        if isinstance(i, dict) and isinstance(i.get("entity"), str)
    }


async def async_own_icons(hass: HomeAssistant, answer: dict[str, Any]) -> None:
    """Read what Home Assistant draws for the entities the answer names (its icon translations), before a build."""
    out: dict[str, dict[str, Any]] = {}
    for e in {i["entity"] for i in _inputs(answer).values()}:
        if (st := hass.states.get(e)) is None:
            continue
        entry = er.async_get(hass).async_get(e)
        found: Any = None
        if entry and entry.translation_key:
            of = await async_get_icons(hass, "entity", {entry.platform})
            found = of.get(entry.platform, {}).get(st.domain, {}).get(entry.translation_key)
        if not found:
            of = (await async_get_icons(hass, "entity_component", {st.domain})).get(st.domain, {})
            found = of.get(str(st.attributes.get("device_class"))) or of.get("_")
        if isinstance(found, dict):
            out[e] = found
    OWN.set(out)


def _table(st: State, attribute: Any, before: str, after: str, known: Known) -> tuple[dict[str, str], str] | None:
    """({what the entity reports: the icon for it}, the icon for anything else)."""
    own = OWN.get({}).get(st.entity_id, {})
    if attribute == "icon" and "icon" in st.attributes:
        name = mdi_name(str(st.attributes["icon"])).lower()
        return ({str(st.attributes["icon"]): f"mdi:{name}"}, "") if NAME.fullmatch(name) and known(name) else None
    plain = attribute in (None, "state", "state_words", "icon")
    now = st.state if plain else st.attributes.get(attribute)
    if isinstance(now, (list, tuple, dict)) or ADDRESS.match(str(now)):
        return None
    if plain and st.domain == "weather":
        return {k: f"mdi:{v}" for k, v in WEATHER_MDI.items()}, ""
    options = st.attributes.get("options") if plain and attribute != "icon" else None
    values = [str(now), *(map(str, options[:STATES]) if isinstance(options, (list, tuple)) else ())]
    named = {}
    for value in values if attribute != "icon" else ():
        bare = mdi_name(value).lower().replace("_", "-").replace(" ", "-")
        name = bare if value.startswith("mdi:") else f"{before}{bare}{after}"
        if NAME.fullmatch(name) and known(name):
            named[value] = f"mdi:{name}"
    if named:
        return named, ""
    if not plain:
        own = (own.get("state_attributes") or {}).get(attribute) or {}
    default = mdi_name(str(own.get("default") or "")).lower()
    states = {str(k): f"mdi:{mdi_name(str(v)).lower()}" for k, v in list((own.get("state") or {}).items())[:STATES]}
    states = {k: v for k, v in states.items() if known(v[4:])}
    default = f"mdi:{default}" if default and known(default) else ""
    if default:
        states.setdefault(str(now), default)
    return (states, default) if states else None


def _set_to(root: Any, key: str) -> Iterator[str]:
    """The texts a press of the drawing writes to a state key."""
    if isinstance(root, dict):
        if isinstance(written := root.get("set"), dict) and isinstance(written.get(key), str):
            yield written[key]
        for v in root.values():
            yield from _set_to(v, key)
    elif isinstance(root, list):
        for v in root:
            yield from _set_to(v, key)


def _field(row: Any, field: str | None) -> Any:
    for part in field.split(".") if field else ():
        row = row.get(part) if isinstance(row, dict) else None
    return row


def _choice(key: str, named: Iterable[tuple[str, str]], other: str = "") -> str:
    """An expression giving the icon for each value of `key`, `other` for the rest; as many as one value may name."""
    parts = [f"{key}=={quote(value)}?{quote(name)}:" for value, name in list(named)[:CHOICES]]
    while parts and len("".join(parts)) > 180:
        parts.pop()
    return "".join(parts) + quote(other) if parts else ""


class _Icons:
    def __init__(self, hass: HomeAssistant, answer: dict[str, Any], known: Known) -> None:
        self.hass, self.known, self.root = hass, known, answer.get("root")
        self.inputs = _inputs(answer)
        self.state = answer["state"] if isinstance(answer.get("state"), dict) else {}
        self.taken = {*self.inputs, *self.state}
        self.bindings: dict[str, Any] = {}
        self.made: dict[tuple[str, str, str], str] = {}
        self.missing: list[str] = []
        self.rows: dict[str, list[Any]] = {}  # what a repeat's rows read, by the name it has there

    def of_input(self, key: str, before: str, after: str) -> str | None:
        """The key of the binding that gives this input's icon."""
        if (at := (key, before, after)) in self.made:
            return self.made[at]
        spec = self.inputs[key]
        if (st := self.hass.states.get(spec["entity"])) is None or "field" in spec:
            return None
        attribute = spec.get("attribute")
        if (found := _table(st, attribute, before, after, self.known)) is None:
            return None
        read = (
            {"attribute": attribute}
            if attribute not in (None, "state", "state_words", "icon")
            or (attribute == "icon" and "icon" in st.attributes)
            else {}
        )
        name = self.made[at] = self.fresh(f"{key}_icon")
        self.bindings[name] = {"entity_id": st.entity_id, **read, "map": found[0], "as": "string", "default": found[1]}
        return name

    def of_state(self, key: str, before: str, after: str) -> str:
        """An expression giving the icon a key names that the screen itself remembers, or that a list gives its rows:
        '' where it names none."""
        named = {}
        for value in self.rows[key] if key in self.rows else [self.state[key], *_set_to(self.root, key)]:
            bare = mdi_name(str(value)).lower()
            name = bare if str(value).startswith("mdi:") else f"{before}{bare}{after}"
            if NAME.fullmatch(name) and self.known(name):
                named[str(value)] = f"mdi:{name}"
        return _choice(key, named.items())

    def source(self, src: str) -> str | None:
        """The `src` a picture gets; None where it is left out. One that names no icon is as it was."""
        if m := KEYED.fullmatch(src):
            before, key, after = (m[1] or "")[4:], m[2], m[3]
            if key in self.rows:
                choice = self.of_state(key, before, after)
                return f"{{{choice}}}" if choice else (None if m[1] is not None else src)
            if key in self.inputs and (name := self.of_input(key, before, after)):
                return f"{{{name}}}"
            if key in self.state and key not in self.inputs and (choice := self.of_state(key, before, after)):
                return f"{{{choice}}}"
            # An `icon` that names none may hold an address: no picture reads it.
            named = key in self.inputs and self.inputs[key].get("attribute") == "icon"
            return None if m[1] is not None or named else src
        prefixed = src.startswith("mdi:{") and src.endswith("}")
        if not prefixed and not (src.startswith("{") and src.endswith("}")):
            return None if src.startswith("mdi:") and "{" in src else src
        icon = prefixed or "'mdi:" in src

        def branch(m: re.Match[str]) -> str:
            if m[1] is None or not icon:
                return m[0]
            if m[1] in self.inputs and (name := self.of_input(m[1], "", "")):
                binding = self.bindings[name]
                st = self.hass.states.get(binding["entity_id"])
                raw = "" if st is None else str(st.attributes.get(binding.get("attribute"), st.state))
                pairs = sorted(binding["map"].items(), key=lambda p: p[0] != raw)[: CHOICES - 2]
                return f"({_choice(self.plain(m[1], binding), pairs, binding['default'])})"
            if m[1] in self.rows or (m[1] in self.state and m[1] not in self.inputs):
                return f"({self.of_state(m[1], '', '') or quote('')})"
            return quote("")

        out = BRANCH.sub(branch, src[4:] if prefixed else src)
        return str(icons_named("mdi:" + out)) if prefixed else out

    def plain(self, key: str, binding: dict[str, Any]) -> str:
        """A key holding what the entity reports: the input's own may hold it said otherwise."""
        if (at := (key, "raw", "")) not in self.made:
            self.made[at] = self.fresh(f"{key}_raw")
            read = {k: v for k, v in binding.items() if k in ("entity_id", "attribute")}
            self.bindings[self.made[at]] = {**read, "as": "string", "default": ""}
        return self.made[at]

    def fresh(self, name: str) -> str:
        while name in self.taken:
            name += "_"
        self.taken.add(name)
        return name

    def listed(self, node: dict[str, Any]) -> dict[str, list[Any]]:
        """What the rows of a `repeat` read from a list attribute, as it is now."""
        out = {}
        for alias, read in (node.get("binding") if isinstance(node.get("binding"), dict) else {}).items():
            spec = self.inputs.get(read.get("$")) if isinstance(read, dict) and isinstance(read.get("$"), str) else None
            st = self.hass.states.get(spec["entity"]) if spec else None
            rows = st.attributes.get(str(spec.get("attribute"))) if st and spec else None
            if spec and isinstance(rows, (list, tuple)):
                field = spec.get("field") if isinstance(spec.get("field"), str) else None
                out[alias] = [v for r in rows[:32] if isinstance(v := _field(r, field), str)]
        return out

    def walk(self, node: Any) -> Any:
        if isinstance(node, list):
            return [made for v in node if (made := self.walk(v)) is not None]
        if not isinstance(node, dict):
            return node
        if node.get("type") == "image":
            src = node.get("src")
            if isinstance(src, dict) and set(src) == {"$"} and isinstance(src["$"], str):
                src = f"{{{src['$']}}}"
            if isinstance(src, str) and src.startswith("mdi:") and "{" not in src and not self.known(src[4:].lower()):
                self.missing.append(src)
            if isinstance(src, str) and "{" in src:
                if (made := self.source(src)) is None:
                    self.missing.append(src)
                    return None
                node = node if made == src else {**node, "src": made}
        rows = self.rows
        if node.get("type") == "repeat":
            self.rows = {**rows, **self.listed(node)}
        node = {k: self.walk(v) if k == "children" else v for k, v in node.items()}
        self.rows = rows
        return node


def named(hass: HomeAssistant, answer: dict[str, Any], known: Known) -> tuple[Any, dict[str, Any], list[str]]:
    """(the drawing with each picture reading a name it is sent, the bindings of those, the names there is no icon
    for). `known`: whether Material Design has a name."""
    icons = _Icons(hass, {**answer, "root": icons_named(answer.get("root"))}, known)
    return icons.walk(icons.root), icons.bindings, icons.missing
