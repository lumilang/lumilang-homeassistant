"""What a screen without `_needs` still says about each value and button: the words beside it, its unit and range, and
which attribute of a picked entity fills it. Pure reading of the document; nothing here allows anything. @req HA-145"""

from __future__ import annotations

import copy
from functools import lru_cache
import json
import re
from typing import Any
import unicodedata

from homeassistant.core import State

from .lumilang import _instances, _scoped, _walk, keys_in

UNITS = (
    "°C",
    "°F",
    "%",
    "kWh",
    "Wh",
    "kW",
    "W",
    "kg",
    "g",
    "km/h",
    "m/s",
    "hPa",
    "ppm",
    "lx",
    "min",
    "mm",
    "h",
    "s",
    "l",
)
AMOUNTS = ("g", "kg", "l")  # what a percentage of the design's own full amount can be shown in
_UNIT = re.compile(r"\s*(" + "|".join(re.escape(u) for u in sorted(UNITS, key=len, reverse=True)) + r")(?![\w/°])")
_FIXED_UNIT = re.compile(r"(?<!\w)" + _UNIT.pattern.removeprefix(r"\s*"))
# A placeholder that shows the value itself, at most rounded: only its unit is the value's own.
_ITSELF = re.compile(r"^\{\s*(?:(?:round|fixed|floor|ceil|int)\(\s*)?[A-Za-z_][\w.]*\s*(?:,\s*\d+\s*)?\)?\s*\}$")
_CHOICE = re.compile(r"'([^'{}]{0,12})'")
_ALSO = {
    "std": "h",
    "std.": "h",
    "min.": "min",
    "sek": "s",
    "sek.": "s",
    "hrs": "h",
    "hours": "h",
}  # as people write them
_IS = re.compile(r"\s+(?:ist|soll|actual|target|now|set)$", re.IGNORECASE)
_JOIN = re.compile(r"^[\s/|–-]*$")  # "{a} / {b} °C": both are °C
_WHOLE = {"of": "total", "von": "gesamt", "aus": "gesamt"}
OUTWARD = 3  # containers a caption is looked for in, from the part outward
PLACED = 200  # labels of one drawing that are looked at for the words nearest to a value
TEMPERATURE = ("°C", "°F")
# A slider over one of these is a share of the device's whole range; any other is only the slider's own window.
FULL = ((0, 1), (0, 100), (0, 255))
_HOLDER = re.compile(r"\{[^{}]*\}")
SHORT = 40  # the longest label that can be a unit, and the longest name kept
ASKED = 20  # keys of one placeholder that are told apart; past them all count as shown
_QUOTED = re.compile(r"'([^'{}]+)'")
_SPACED = re.compile(r"\s+")
# Keys that name themselves: the label beside one is a title, not what it shows.
OWN_NAME = ("clock", "time", "date")


def _number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _itself(holder: str) -> bool:
    """Whether a placeholder shows the value itself. Runs of spaces are one first: the label is anybody's text."""
    plain = _SPACED.sub(" ", holder)
    return len(plain) <= 2 * SHORT and bool(_ITSELF.match(plain))


# What locks, closes or guards a home, by its name, also inside a German compound ("Garagentor") and before a number
# ("Door1"): "clock", "outdoor", "motor" and "monitor" are none. Names come in every language, so this is only the
# second net: what a binary sensor or a cover is, its class says (connect_match.entities).
_PART = r"(?:s|en|sensor|kontakt|contact|status|state|antrieb|steuerung|motor|schlie(?:ss|ß)er|(?:ö|oe)ffner|opener)"
_GUARDS = re.compile(
    r"(?<![^\W\d_])(?:(?:un|dead|pad|door|smart)?(?:lock|bolt|latch)(?:s|ed|ing)?|gates?|openers?|(?:dis)?armed|disarm"
    r"|valves?|\w*ventil|schranken?|pforten?|security|sicherheits\w*"
    r"|burglar|intrusion|(?:un)?scharf|puertas?|cerradura|porta|portail|porte|portone|serrure|\w*deur|entrance|einfahrt"
    r"|\w*tamper\w*|\w*garagen?\w*|\w*alarm\w*|\w*siren\w*|\w*einbruch\w*|\w*(?:ver|ent)?riegel\w*"
    rf"|\w*schl(?:o|ö|oe|ie)(?:ss|ß)\w*|\w*(?<!out)(?<!in)door{_PART}?|\w*t(?:ü|ue)r{_PART}?"
    rf"|(?:hof|einfahrts?|roll|schiebe|garten)?tor(?:e|{_PART})?)(?![^\W\d_])"
)


def guarded(*texts: Any) -> bool:
    """Whether a name is that of a lock, a door, a gate or an alarm."""
    said = " ".join(t for t in texts if isinstance(t, str))[:400]
    return bool(_GUARDS.search(unicodedata.normalize("NFC", said).lower().replace("_", " ").replace(".", " ")))


def _words(text: Any) -> str:
    """A label's fixed words, without its placeholders and units; the quoted choices of a `{a ? 'On' : 'Off'}`."""
    if not isinstance(text, str):
        return ""
    fixed = _FIXED_UNIT.sub(" ", _HOLDER.sub(" ", text))
    fixed = _SPACED.sub(" ", fixed).strip(" :·-–")
    if len(fixed) > 1:
        return fixed[:SHORT]
    choices = [c for c in _QUOTED.findall(text) if sum(map(str.isalpha, c)) > 1 and c not in UNITS]
    return " / ".join(choices)[:SHORT]


def _unit_word(text: Any) -> str | None:
    """The unit a label of its own shows: `h`, or `{a ? '' : 'h'}`."""
    if not isinstance(text, str):
        return None
    text = _SPACED.sub(" ", text).strip()
    if _HOLDER.fullmatch(text):
        said = {c.strip() for c in _CHOICE.findall(text)}
    else:
        said = {_IS.sub("", text)} if len(text) <= SHORT else set()
    said = {_ALSO.get(c.lower(), c) for c in said if c}
    return said.pop() if len(said) == 1 and said <= set(UNITS) else None


def _shown(holder: str) -> list[str]:
    """The keys a placeholder shows, without those it only asks (`a` of `{a == 1 ? '-' : b}`)."""
    names = list(dict.fromkeys(keys_in(holder)))
    if len(names) < 2 or len(names) > ASKED:  # one is shown whatever it asks
        return names
    asks = r"(?<![\w.]){}\s*(?:==|!=|<|>|\?|&&|\|\|)"
    return [n for n in names if not re.search(asks.format(re.escape(n)), holder)] or names[:1]


def _spot(node: Any) -> tuple[float, float] | None:
    at = node.get("at") if isinstance(node, dict) else None
    if isinstance(at, list) and len(at) == 2 and _number(at[0]) and _number(at[1]):
        return float(at[0]), float(at[1])
    return None


def _placed(row: list[Any]) -> dict[int, tuple[str, str | None]]:
    """{index: (the words nearest to it, the unit written right of it)} for the parts of a drawing, which stand where
    `at` says and in no order. The page corrects the words by the boxes the engine drew; this is what the matching of
    devices knows without a picture."""
    labels = [
        (i, s, n) for i, n in enumerate(row) if isinstance(n, dict) and n.get("type") == "label" and (s := _spot(n))
    ]
    if len(labels) > PLACED:
        return {}
    words = [(s, w) for _, s, n in labels if not keys_in(n.get("text") or "") and (w := _words(n.get("text")))]
    units = [(s, u) for _, s, n in labels if (u := _unit_word(n.get("text")))]
    out = {}
    for i, node in enumerate(row):
        if (at := _spot(node)) is None:
            continue
        near = min(words, key=lambda w: (w[0][0] - at[0]) ** 2 + (w[0][1] - at[1]) ** 2, default=None)
        right = [(s[0] - at[0], u) for s, u in units if 0 < s[0] - at[0] <= 25 and abs(s[1] - at[1]) <= 6]
        out[i] = (near[1] if near else "", min(right)[1] if right else None)
    return out


def own_state(document: dict[str, Any]) -> dict[str, str | None]:
    """{key: the button that changes it, or None} for what the design keeps itself: a key its own taps write. Nothing
    in the home fills it; one a single button flips (a lamp's switch) can follow that button's device. A number it also
    shows (a target its - and + change) is the device's all the same."""
    out: dict[str, str | None] = {}
    shown: set[str] = set()

    for prefix, tree, _ in _instances(document):

        def visit(node: dict[str, Any], prefix: str = prefix) -> None:
            for text in (node.get(f) for f in ("text", "value")):
                if isinstance(text, dict) and isinstance(text.get("$"), str):
                    shown.add(_scoped(prefix, text["$"]))
                for holder in _HOLDER.findall(text) if isinstance(text, str) else []:
                    if _itself(holder):
                        shown.update(_scoped(prefix, k) for k in keys_in(holder))
            on = node.get("on")
            for act in on.values() if isinstance(on, dict) else []:
                sets = act.get("set") if isinstance(act, dict) else None
                verb = act.get("emit") if isinstance(act, dict) else None
                for name, value in sets.items() if isinstance(sets, dict) else []:
                    flips = isinstance(value, str) and re.fullmatch(
                        rf"\{{\s*(?:1\s*-|!)\s*{re.escape(name)}\s*\}}", value
                    )
                    by = _scoped(prefix, verb) if flips and isinstance(verb, str) and "{" not in verb else None
                    key = _scoped(prefix, name)
                    out[key] = by if key not in out or out[key] == by else None

        _walk(tree, visit)
    return {key: by for key, by in out.items() if key not in shown}


def pictures(document: dict[str, Any]) -> set[str]:
    """The keys that are an `image`'s whole address: a camera's picture, given by Home Assistant (camera_feed.py)."""
    found: set[str] = set()
    for prefix, tree, _ in _instances(document):

        def visit(node: dict[str, Any], prefix: str = prefix) -> None:
            src = node.get("src")
            name = src.get("$") if isinstance(src, dict) else None
            if isinstance(src, str) and (m := re.fullmatch(r"\{\s*([A-Za-z_][\w.]*)\s*\}", src)):
                name = m[1]
            if node.get("type") == "image" and isinstance(name, str):
                found.add(_scoped(prefix, name))

        _walk(tree, visit)
    return found


def own_start(document: dict[str, Any]) -> dict[str, int]:
    """0 for each number the design keeps itself and starts nowhere: one that is missing is neither 0 nor 1, so what
    hides at 0 and what hides at 1 would both show at once."""
    numbers: dict[str, bool] = {}
    for prefix, tree, _ in _instances(document):

        def visit(node: dict[str, Any], prefix: str = prefix) -> None:
            on = node.get("on")
            for act in on.values() if isinstance(on, dict) else []:
                sets = act.get("set") if isinstance(act, dict) else None
                for name, value in sets.items() if isinstance(sets, dict) else []:
                    flip = isinstance(value, str) and re.fullmatch(rf"\{{\s*1\s*-\s*{re.escape(name)}\s*\}}", value)
                    key = _scoped(prefix, name)
                    numbers[key] = numbers.get(key, True) and bool(_number(value) or flip)

        _walk(tree, visit)
    return {key: 0 for key, number in numbers.items() if number}


def _sign(text: Any) -> str:
    """A button that shows a sign only (`+`, `-`)."""
    return text.strip()[:8] if isinstance(text, str) and "{" not in text else ""


def _before(text: str) -> dict[int, str]:
    """{where a placeholder starts: the fixed words before it in its own text}; a second value after "/" shares them."""
    out, word, last = {}, "", 0
    for m in _HOLDER.finditer(text):
        said = _words(text[last : m.start()])
        whole = _WHOLE.get(said.lower()) if word else None  # "Layer {a} of {b}": the second is how many there are
        word = word if whole else said if sum(map(str.isalpha, said)) > 1 else word
        out[m.start()], last = f"{word} {whole}" if whole else word, m.end()
    return out


def _title(node: Any) -> str:
    """What a part says as a caption: a fixed label's words, or the first of a container that holds only such labels."""
    if not isinstance(node, dict) or node.get("on"):
        return ""
    if node.get("type") == "label":
        text = node.get("text")
        return "" if not isinstance(text, str) or keys_in(text) or _unit_word(text) else _words(text)
    children = node.get("children")
    if not isinstance(children, list) or not 0 < len(children) <= 4:
        return ""
    said = [_title(c) if isinstance(c, dict) and c.get("type") == "label" else "" for c in children]
    return said[0] if all(said) else ""


def _captions(tree: Any) -> dict[int, str]:
    """{id of a node: the caption nearest before it, in its own container or outward}: how a person reads a card."""
    out: dict[int, str] = {}
    todo: list[tuple[Any, tuple[str, ...]]] = [(tree, ())]
    while todo:
        node, outer = todo.pop()
        children = node.get("children") if isinstance(node, dict) else None
        last = ""
        for child in children if isinstance(children, list) else []:
            if not isinstance(child, dict):
                continue
            trail = (last, *outer)[:OUTWARD]
            out[id(child)] = next((t for t in trail if t), "")
            todo.append((child, trail))
            last = _title(child) or last
    return out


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


def _ends(*sources: Any) -> list[float] | None:
    """The first and last number of a control, whatever they are."""
    for it in sources:
        if isinstance(it, dict) and _number(lo := it.get("min")) and _number(hi := it.get("max")) and lo < hi:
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
    ranks: dict[str, int] = {}

    def called(key: str, words: str, rank: int) -> None:
        """The words that name it: its own label's, then the nearest in a drawing, then what stands in the same row."""
        kept = keys.setdefault(key, {})
        if words and rank < ranks.get(key, 9):
            ranks[key], kept["near"] = rank, words

    def key_hint(key: str, **found: Any) -> None:
        kept = keys.setdefault(key, {})
        for field, value in found.items():
            if value and not kept.get(field):
                kept[field] = value

    for prefix, tree, _ in _instances(document):
        parts = [tree, *(tree.get("layers") or [])] if isinstance(tree, dict) else []
        tops = [tree, *(p.get("root") for p in parts if isinstance(p, dict))]
        captions = {k: v for top in tops for k, v in _captions(top).items()}

        def visit(parent: dict[str, Any], prefix: str = prefix, captions: dict[int, str] = captions) -> None:
            if isinstance(top := parent.get("root"), dict):  # the screen's or a layer's own node: in no row
                one(top, "", prefix)
            children = parent.get("children")
            row = children if isinstance(children, list) else []
            placed = _placed(row)
            for i, (node, near) in enumerate(zip(row, _beside(row), strict=True)):
                if isinstance(node, dict):
                    words, unit = placed.get(i, ("", None))
                    after = row[i + 1] if i + 1 < len(row) and not placed else None
                    if unit is None and isinstance(after, dict) and after.get("type") == "label":
                        unit = _unit_word(after.get("text"))
                    one(node, words or captions.get(id(node)) or near, prefix, 1 if words else 3, unit)

        def one(node: dict[str, Any], near: str, prefix: str, rank: int = 3, beside: str | None = None) -> None:
            text = node.get("text")
            own = _words(text)
            if len(keys_in(text) if isinstance(text, str) else []) > 1:  # words around several values name none
                own = ""
            if isinstance(text, str):
                before = _before(text)
                for holder in _HOLDER.finditer(text):
                    itself = _itself(holder[0])
                    for name in _shown(holder[0]):
                        key, after = _scoped(prefix, name), text[holder.end() : holder.end() + 120]
                        rest = _HOLDER.split(after, maxsplit=2)
                        if len(rest) > 1 and _JOIN.match(rest[0]):
                            after = rest[1]
                        found = _UNIT.match(after)
                        # A calculated number's unit is not the value's: `{round(fil/10)}%` leaves fil in grams.
                        key_hint(
                            key,
                            unit=(found[1] if itself else None) if found else beside,
                            degrees=itself and after.lstrip().startswith("°"),
                        )
                        if name not in OWN_NAME:
                            said = own or before.get(holder.start(), "")
                            called(key, said or near, 0 if said else rank)
            value = node.get("value")
            bound = value if isinstance(value, dict) else node.get("bind")
            bound = bound if isinstance(bound, dict) else {}
            span = _range(bound, node)
            if isinstance(key := bound.get("$"), str):
                kind = node.get("type")
                called(_scoped(prefix, key), near or _inside(node), rank + 1 if near else 2)
                key_hint(
                    _scoped(prefix, key),
                    range=span,
                    ends=_ends(bound, node),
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
        ends = hint.pop("ends", None)
        if ends and hint.get("unit") in AMOUNTS and not hint.get("range"):
            hint["range"] = ends  # "of 1000 g": a sensor that says percent can be shown in grams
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


_RISKY = re.compile(
    r"stop|cancel|abort|delete|remove|erase|reset|reboot|restart|emergency|shutdown|power.?off"
    r"|stopp|abbrech|lösch|zurücksetz|neustart|notaus|not-aus|ausschalten|beend|entfern|\bclear\b|\bkill\b|format",
    re.IGNORECASE,
)


def risky(verb: str, hint: dict[str, Any]) -> bool:
    """Whether a button ends, deletes, restarts or opens something, by its verb, its name and the words on it."""
    said = " ".join([verb.replace("_", " "), str(hint.get("text") or ""), str(hint.get("name_hint") or "")])
    return bool(_RISKY.search(said)) or guarded(said)


@lru_cache(maxsize=8192)
def _split(text: str) -> frozenset[str]:
    return frozenset(re.split(r"[^a-z]+", text.lower())) - {""}


def button_score(verb: str, hint: dict[str, Any], entity_id: str, name: str, controls: list[str]) -> int:
    """How well an entity fits a button, for the order of the list only; 0 for no sign of a match."""
    words = _split(f"{verb} {hint.get('text', '')} {hint.get('near', '')}")
    domain = entity_id.partition(".")[0]
    mine = _split(f"{entity_id.partition('.')[2]} {name}")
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
