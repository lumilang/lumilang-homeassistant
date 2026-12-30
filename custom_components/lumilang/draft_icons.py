"""An icon an AI's drawing names by a value: `mdi:{sky}`, or `{sky}` where that holds a name.

A panel draws an outline only for a name it was sent, and a picture may never read a plain value of an entity, which
could be a link (assistant_document.py). So such a picture reads a binding of its own, whose `map` is written here from
what the entity can show: its own icon, a weather's conditions, a select's options, else the icon Home Assistant itself
gives each of its states. A name nothing here knows is left out and never fails an answer.  @req HA-270"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextvars import ContextVar
import json
import re
from types import NoneType
from typing import Any

from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.icon import async_get_icons

from .assistant_document import refusal
from .bindings import ADDRESS
from .draft_read import VALUE_BYTES, VALUE_KEYS, VALUE_TEXTS, icons_named
from .icons import WEATHER_MDI, mdi_name
from .values import NAME as KEY, quote, texts_named

Known = Callable[[str], bool]
KEYED = re.compile(r"(mdi:[a-z0-9-]*)?\{\s*([a-z][a-z0-9_]*)\s*\}([a-z0-9-]*)")
BRANCH = re.compile(r"'(?:\\.|[^'\\])*'|(?<=[?:])\s*([a-z][a-z0-9_]*)\s*(?=[:)}])")  # a name a choice gives by a key
ASSISTANT = "conversation"
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
CHOICES = 5  # names written into one value: the panel reads 12 texts and keys of one
STATES = 40  # of a select's options, and of the states Home Assistant has an icon for

# By entity, the icons Home Assistant gives it: {"default": ..., "state": {...}, "state_attributes": {...}}.
OWN: ContextVar[Mapping[str, dict[str, Any]]] = ContextVar("lumilang_own_icons")


def _inputs(hass: HomeAssistant, answer: dict[str, Any], allowed: Collection[str]) -> dict[str, dict[str, Any]]:
    """The inputs that name an entity the drawing may use and the AI may know. Any other is as if there were none by
    that name: only what is shared with the AI gives a picture its icon."""
    given = answer.get("inputs")
    return {
        n: i
        for n, i in (given.items() if isinstance(given, dict) else ())
        if isinstance(i, dict)
        and isinstance(e := i.get("entity"), str)
        and e in allowed
        and async_should_expose(hass, ASSISTANT, e)
        and isinstance(i.get("attribute"), (str, NoneType))
    }


async def async_own_icons(hass: HomeAssistant, answer: dict[str, Any], allowed: Collection[str]) -> None:
    """Read what Home Assistant draws for the entities the answer names (its icon translations), before a build."""
    out: dict[str, dict[str, Any]] = {}
    for e in {i["entity"] for i in _inputs(hass, answer, allowed).values()}:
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


def _choice(key: str, named: Iterable[tuple[str, str]], other: str = "", most: int = CHOICES) -> str:
    """An expression giving the icon for each value of `key`, `other` for the rest; as many as one value may name."""
    parts = [f"{key}=={quote(value)}?{quote(name)}:" for value, name in list(named)[:most]]
    return "".join(parts) + quote(other) if parts else ""


def _written(src: Any) -> Any:
    """A picture's source as the text a drawing has it in, however an answer wrote it."""
    if isinstance(src, dict) and isinstance(key := src.get("$"), str) and KEY.fullmatch(key):
        named = src.get("map")
        pairs = [(str(k), v) for k, v in named.items() if isinstance(v, str)] if isinstance(named, dict) else []
        src = "{" + (_choice(key, pairs) or key) + "}"
    elif isinstance(src, dict) and isinstance(src.get("expr"), str):
        src = "{" + src["expr"] + "}"
    elif isinstance(src, dict) and "mdi:" in json.dumps(src):
        return "mdi:{"  # some other object with an icon in it: none
    if not isinstance(src, str):
        return src
    src = re.sub(r"(?i)\bmdi:", "mdi:", src.strip())
    return re.sub(r"\{[\s(]*([a-z][a-z0-9_]*)[\s)]*\}", r"{\1}", src)


class _Icons:
    def __init__(self, hass: HomeAssistant, answer: dict[str, Any], known: Known, allowed: Collection[str]) -> None:
        self.hass, self.known, self.root = hass, known, answer.get("root")
        self.inputs = _inputs(hass, answer, allowed)
        self.most = CHOICES  # names a key gives a choice, fewer where the whole is too long
        self.state = answer["state"] if isinstance(answer.get("state"), dict) else {}
        given = answer.get("inputs")
        self.taken = {*(given if isinstance(given, dict) else ()), *self.state}
        self.bindings: dict[str, Any] = {}
        self.made: dict[tuple[str, str, str], str] = {}
        self.missing: list[str] = []
        self.asked: set[str] = set()  # each name a key was found to hold, however many a value can choose between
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
        self.asked |= set(named.values())
        return _choice(key, named.items(), most=self.most)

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
        icon = self.icon_like(src)

        def branch(m: re.Match[str]) -> str:
            if m[1] is None or not icon:
                return m[0]
            if m[1] in self.inputs and (name := self.of_input(m[1], "", "")):
                binding = self.bindings[name]
                st = self.hass.states.get(binding["entity_id"])
                raw = "" if st is None else str(st.attributes.get(binding.get("attribute"), st.state))
                pairs = sorted(binding["map"].items(), key=lambda p: p[0] != raw)
                return f"({_choice(self.plain(m[1], binding), pairs, binding['default'], self.most)})"
            if m[1] in self.rows or (m[1] in self.state and m[1] not in self.inputs):
                return f"({self.of_state(m[1], '', '') or quote('')})"
            return quote("")

        out = BRANCH.sub(branch, src[4:] if prefixed else src)
        if not prefixed:
            return out
        whole = str(icons_named("mdi:" + out))
        return whole.removeprefix("mdi:") if "'mdi:" in whole else None

    def icon_like(self, src: str) -> bool:
        """Whether a picture is meant as an icon: a name is written in it, or a key it reads names one."""
        return "mdi:" in src or any(self.names_one(k) for k in {m[0] for m in re.finditer(r"[a-z][a-z0-9_]*", src)})

    def names_one(self, key: str) -> bool:
        if key in self.rows or (key in self.state and key not in self.inputs):
            return bool(self.of_state(key, "", ""))
        if key not in self.inputs:
            return False
        spec = self.inputs[key]
        st = self.hass.states.get(spec["entity"])
        rows = st.attributes.get(str(spec.get("attribute"))) if st else None
        if isinstance(rows, (list, tuple)):
            return any(isinstance(r, str) and r.startswith("mdi:") for r in rows)
        return self.of_input(key, "", "") is not None

    def drawable(self, src: str) -> str | None:
        """`source`, with as many names as one value may hold; None where the panel, or the check for links, would not
        take what comes of it: an icon alone fails no answer."""
        for self.most in range(CHOICES, 0, -1):
            if (made := self.source(src)) is None:
                return None
            if not self.icon_like(src) and not self.icon_like(made):
                return made  # a picture, for the check to judge
            keys, texts = texts_named(made)
            if keys <= VALUE_KEYS and texts <= VALUE_TEXTS and len(made.encode()) <= VALUE_BYTES:
                side = {"bindings": self.bindings | {k: "" for k in self.state}}
                own = made.startswith("{") and KEY.fullmatch(made[1:-1])
                refused = not own and refusal({"root": {"type": "image", "src": made}}, side)
                return None if refused else made
        return None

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
            src = _written(node.get("src"))
            if isinstance(src, str) and src.startswith("mdi:") and "{" not in src and not self.known(src[4:].lower()):
                self.missing.append(src)
            if isinstance(src, str) and "{" in src:
                if (made := self.drawable(src)) is None:
                    return None
                node = {**node, "src": made}
        rows = self.rows
        if node.get("type") == "repeat":
            self.rows = {**rows, **self.listed(node)}
        node = {k: self.walk(v) if k == "children" else v for k, v in node.items()}
        self.rows = rows
        return node


def named(
    hass: HomeAssistant, answer: dict[str, Any], known: Known, allowed: Collection[str]
) -> tuple[Any, dict[str, Any], list[str]]:
    """(the drawing with each picture reading a name it is sent, the bindings of those, the names there is no icon
    for). `known`: whether Material Design has a name."""
    icons = _Icons(hass, {**answer, "root": icons_named(answer.get("root"))}, known, allowed)
    return icons.walk(icons.root), icons.bindings, icons.missing


def candidates(hass: HomeAssistant, answer: dict[str, Any], allowed: Collection[str]) -> list[Any]:
    """Everything that may hold the name of an icon this drawing will need, to look the outlines up before a build."""
    icons = _Icons(hass, {**answer, "root": icons_named(answer.get("root"))}, lambda name: True, allowed)
    return [icons.root, icons.walk(icons.root), icons.bindings, sorted(icons.asked)]
