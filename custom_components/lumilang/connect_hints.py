"""What a screen without `_needs` still says about each value and button: the words beside it, its unit and range, and
which attribute of a picked entity fills it. Pure reading of the document; nothing here allows anything. @req HA-145"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from homeassistant.core import State

from .lumilang import _instances, _scoped, _walk, keys_in

UNITS = ("°C", "°F", "%")
TEMPERATURE = ("°C", "°F")
# A slider over one of these is a share of the device's whole range; any other is only the slider's own window.
FULL = ((0, 1), (0, 100), (0, 255))
_HOLDER = re.compile(r"\{[^{}]*\}")
_QUOTED = re.compile(r"'([^'{}]+)'")
_SPACED = re.compile(r"\s+")
# Keys that name themselves: the label beside one is a title, not what it shows.
OWN_NAME = ("clock", "time", "date")


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _words(text: Any) -> str:
    """A label's fixed words, without its placeholders and units; the quoted choices of a `{a ? 'On' : 'Off'}`."""
    if not isinstance(text, str):
        return ""
    fixed = _HOLDER.sub(" ", text)
    for unit in UNITS:
        fixed = fixed.replace(unit, " ")
    fixed = _SPACED.sub(" ", fixed).strip(" :·-–")
    if len(fixed) > 1:
        return fixed[:40]
    return " / ".join(_QUOTED.findall(text))[:40]


def _sign(text: Any) -> str:
    """A button that shows a sign only (`+`, `-`)."""
    return text.strip()[:8] if isinstance(text, str) and "{" not in text else ""


def _beside(siblings: list[Any]) -> list[str]:
    """For each node of a row, the fixed words of the nearest label before it that has some, else of the first label
    after it. One pass each way: a file from elsewhere may hold thousands in one row."""
    words = [_words(s.get("text")) if isinstance(s, dict) and s.get("type") == "label" else "" for s in siblings]
    out, last = [], ""
    for own in words:
        out.append(last)
        last = own or last
    later = ""
    for i in range(len(words) - 1, -1, -1):
        if not out[i]:  # nothing before it: the nearest after it is the row's first
            out[i] = later
        later = words[i] or later
    return out


def _range(*sources: Any) -> list[float] | None:
    for it in sources:
        if isinstance(it, dict) and _number(lo := it.get("min")) and _number(hi := it.get("max")) and (lo, hi) in FULL:
            return [float(lo), float(hi)]
    return None


def _inside(node: dict[str, Any]) -> str:
    """The fixed words of the first label inside a control that has some: a dial's caption."""
    found: list[str] = []

    def visit(v: dict[str, Any]) -> None:
        if not found and v.get("type") == "label" and (words := _words(v.get("text"))):
            found.append(words)

    _walk(node.get("children"), visit, skip="set")
    return found[0] if found else ""


def read(document: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    """({state key: {near, unit, range, control, degrees}}, {verb: {type, text, near, range}}), from the nodes."""
    keys: dict[str, dict[str, Any]] = {}
    verbs: dict[str, dict[str, Any]] = {}

    def key_hint(key: str, **found: Any) -> None:
        kept = keys.setdefault(key, {})
        for field, value in found.items():
            if value and not kept.get(field):
                kept[field] = value

    for prefix, tree, _ in _instances(document):

        def visit(parent: dict[str, Any], prefix: str = prefix) -> None:
            if isinstance(top := parent.get("root"), dict):  # the screen's or a layer's own node: in no row
                one(top, "", prefix)
            children = parent.get("children")
            row = children if isinstance(children, list) else []
            for node, near in zip(row, _beside(row), strict=True):
                if isinstance(node, dict):
                    one(node, near, prefix)

        def one(node: dict[str, Any], near: str, prefix: str) -> None:
            text = node.get("text")
            own = _words(text)
            if len(keys_in(text) if isinstance(text, str) else []) > 1:  # words around several values name none
                own = ""
            if isinstance(text, str):
                for holder in _HOLDER.finditer(text):
                    if names := keys_in(holder[0]):
                        name = names[0]
                        after = text[holder.end() : holder.end() + 8].lstrip()
                        unit = next((u for u in UNITS if after.startswith(u)), None)
                        key_hint(
                            _scoped(prefix, name),
                            near="" if name in OWN_NAME else own or near,
                            unit=unit,
                            degrees=after.startswith("°"),
                        )
            value = node.get("value")
            bound = value if isinstance(value, dict) else node.get("bind")
            bound = bound if isinstance(bound, dict) else {}
            span = _range(bound, node)
            if isinstance(key := bound.get("$"), str):
                kind = node.get("type")
                key_hint(
                    _scoped(prefix, key),
                    near=near or _inside(node),
                    range=span,
                    control=kind if kind in ("arc", "slider", "bar", "toggle") else None,
                )
            on = node.get("on")
            for action in on.values() if isinstance(on, dict) else []:
                verb = action if isinstance(action, str) else action.get("emit") if isinstance(action, dict) else None
                if isinstance(verb, str):
                    verbs.setdefault(
                        _scoped(prefix, verb),
                        {
                            "type": str(node.get("type") or ""),
                            "text": own or _sign(text),
                            "near": near,
                            "range": span,
                        },
                    )

        if isinstance(tree, dict) and tree.get("type"):  # a component's own node
            one(tree, "", prefix)
        _walk(tree, visit, skip="set")
    for hint in keys.values():
        if hint.get("unit") == "%" and not hint.get("range"):
            hint["range"] = [0.0, 100.0]
    return keys, verbs


def attribute_for(port: dict[str, Any], st: State, numeric: bool) -> str | None:
    """The attribute of `st` a value most likely means; None for its state (the person can choose otherwise)."""
    if port.get("attribute"):
        return port["attribute"]
    unit, span = port.get("unit"), port.get("range")
    if not (numeric or span or unit):
        return None
    words = set(re.split(r"[^a-z]+", port["key"].lower()))
    share = bool(span) or unit == "%"
    attrs = st.attributes
    if st.domain == "light":
        level = words & {"level", "brightness", "bright", "dim", "pct", "percent"}
        modes = attrs.get("supported_color_modes") or []
        dims = "brightness" in attrs or any(m != "onoff" for m in modes)
        return "brightness" if (share or level) and dims else None
    if st.domain in ("climate", "water_heater", "weather"):
        current = words & {"current", "room", "actual", "inside", "indoor", "outside", "measured", "now"}
        if words & {"humidity", "humid", "hum"}:
            aim = "humidity" if st.domain == "weather" or not current else "current_humidity"
        elif unit in TEMPERATURE or words & {"temp", "temperature", "target", "setpoint"}:
            aim = "current_temperature" if current and st.domain != "weather" else "temperature"
        else:
            return None
        return aim if aim in attrs else None
    want = {"cover": "current_position", "fan": "percentage", "humidifier": "humidity", "media_player": "volume_level"}
    name = want.get(st.domain)
    meant = share or words & {"position", "pos", "level", "speed", "volume", "humidity"}
    return name if name and meant and (name in attrs or st.domain == "media_player") else None


# What a verb's last word asks of a control, and what a word of it or of its labels says about the device.
_CONTROL = {"up": "_up", "plus": "_up", "down": "_down", "minus": "_down", "dim": "brightness", "bright": "brightness"}
_KINDS = {
    "lamp": ("light", "switch"),
    "light": ("light", "switch"),
    "shade": ("cover",),
    "blind": ("cover",),
    "shutter": ("cover",),
    "heat": ("climate",),
    "heating": ("climate",),
    "temp": ("climate",),
    "door": ("lock", "cover"),
    "fan": ("fan",),
    "music": ("media_player",),
    "volume": ("media_player",),
    "coffee": ("switch",),
    "scene": ("scene",),
    "vacuum": ("vacuum",),
}


def button_score(verb: str, hint: dict[str, Any], entity_id: str, name: str, controls: list[str]) -> int:
    """How well an entity fits a button, for the order of the list only; 0 for no sign of a match."""
    words = set(re.split(r"[^a-z]+", f"{verb} {hint.get('text', '')} {hint.get('near', '')}".lower())) - {""}
    domain = entity_id.partition(".")[0]
    mine = set(re.split(r"[^a-z]+", f"{entity_id.partition('.')[2]} {name}".lower()))
    score = 4 * len({w for w in words & mine if len(w) > 2})
    score += 2 * any(domain in _KINDS.get(w, ()) for w in words)
    last = verb.rsplit(".", 1)[-1].rsplit("_", 1)[-1]
    want = _CONTROL.get(last, last)
    fits = any(c.rsplit(".", 1)[-1] == want or (want.startswith("_") and c.endswith(want)) for c in controls)
    return score + 3 * fits if score or fits else 0


DIMMED = 40  # the opacity of a part without words that does nothing, and of one that reads nothing
# A button nobody allowed yet: an outline without its colours, so that it is clearly off and its words stay readable.
OFF = {"background-color": "surface-1", "border-color": "outline", "border-width": 2, "color": "muted"}
OFF_KEEPS = ("font", "border-radius")  # of its own look
COPIES = 65_536  # characters of dimmed component copies a document may gain; past them an instance stays as it is


def _acts(node: dict[str, Any], prefix: str) -> list[tuple[str | None, bool]]:
    """(the verb it says by name, whether it may do something without one: sets, navigates, a verb from state)."""
    on, out = node.get("on"), []
    for trigger, action in on.items() if isinstance(on, dict) else []:
        for it in action.values() if trigger == "swipe" and isinstance(action, dict) else [action]:
            verb = it if isinstance(it, str) else it.get("emit") if isinstance(it, dict) else None
            named = isinstance(verb, str) and "{" not in verb
            only = isinstance(it, str) or (isinstance(it, dict) and set(it) <= {"emit", "value"})
            out.append((_scoped(prefix, verb) if named else None, not (named and only)))
    return out


def _reads(node: dict[str, Any], prefix: str) -> set[str]:
    value = node.get("value")
    found = set(keys_in(node["text"])) if isinstance(node.get("text"), str) else set()
    if isinstance(value, dict) and isinstance(value.get("$"), str):
        found.add(value["$"])
    elif isinstance(value, str):
        found |= set(keys_in(value))
    return {_scoped(prefix, key) for key in found}


def mark(
    document: dict[str, Any], live: set[str], unbound: set[str], gone: dict[str, str] | None = None
) -> tuple[dict[str, Any], set[str]]:
    """The document as the panel gets it: a control whose every verb is outside `live`, and a part that reads only
    `unbound` keys or keys of a device that is gone, dimmed; a text that reads a `gone` key says its line for it,
    after its own words where it reads other keys too (HA-11); and the verbs of the dimmed controls. An instance takes
    no style of its own, so one with a part to dim is pointed at a copy of its component. The document's and each
    layer's root stay as they are."""
    # @req HA-145 @req HA-144
    out = copy.deepcopy(document)
    comps = {k: c for k, c in (out.get("components") or {}).items() if isinstance(c, dict)}
    copies: dict[str, str] = {}  # a dimmed component, by what it holds: instances alike share one
    dead: set[str] = set()
    spare = COPIES

    def visit(node: Any, prefix: str, root: bool) -> None:
        nonlocal spare
        if not isinstance(node, dict):
            return
        kind, nid = node.get("type"), node.get("id")
        if isinstance(kind, str) and kind in comps and isinstance(nid, str):
            inner = copy.deepcopy(comps[kind].get("root"))
            visit(inner, f"{prefix}{nid}.", False)
            if inner != comps[kind].get("root"):
                held = json.dumps([kind, inner], sort_keys=True)
                if held not in copies and len(held) <= spare:
                    spare -= len(held)
                    n = len(copies) + 1
                    while f"{kind}-off{n}" in out["components"]:
                        n += 1
                    copies[held] = f"{kind}-off{n}"
                    out["components"][copies[held]] = {**comps[kind], "root": inner}
                node["type"] = copies.get(held, kind)
        acts, reads = _acts(node, prefix), _reads(node, prefix)
        idle = bool(acts) and all(verb not in live and not other for verb, other in acts)
        if idle:
            dead.update(verb for verb, _ in acts if verb)
        unfed = not acts and bool(reads) and reads <= unbound
        children = node.get("children")
        lines = list(dict.fromkeys(line for key, line in sorted((gone or {}).items()) if key in reads))
        text = node.get("text")
        if lines and isinstance(text, str) and keys_in(text):
            own = [] if reads <= (gone or {}).keys() else [text]
            node["text"] = " · ".join([*own, *lines])
        elif lines and reads <= (gone or {}).keys() and not root and not children:
            unfed = True  # a bar or a dial has no words: dimmed, its device is named by the texts that read it
        if (idle or unfed) and not root and not children:
            style = node["style"] if isinstance(node.get("style"), dict) else {}
            if idle and isinstance(text, str) and text.strip():
                node["style"] = {k: style[k] for k in OFF_KEEPS if k in style} | OFF
                node.pop("while", None)  # no answer to a finger, and no colour of a device it does not control
            else:
                node["style"] = {**style, "opacity": DIMMED}
        for child in children if isinstance(children, list) else []:
            visit(child, prefix, False)

    for part in [out, *(out.get("layers") or [])]:
        if isinstance(part, dict):
            visit(part.get("root"), "", True)
    return out, dead
