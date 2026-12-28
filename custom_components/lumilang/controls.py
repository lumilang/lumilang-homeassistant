"""What a button of a screen an outside assistant drew may do: a name Home Assistant knows, `<entity>.<control>`.

    cover.window.open            a control of the entity's kind
    cover.window.position        one with a range: a slider's or a drag's value, or a number after it (`.position.50`)
    climate.hall.hvac_mode.heat  one with a choice: the word, lower case, `_` for a space

The assistant writes the name and nothing else. Which service it calls, with which data, is this module's table (the
ranges and choices are wiring.OFFERS', which the tiles use too), read at every tap against what the entity can do then;
a name that is not in it runs nothing, and `NoControl` says what to write instead. A screen has these only once a person
kept it, and only those the person was shown then (`judged`; claim.py writes them beside the document): one that meant
nothing at that moment stays refused until the screen is kept again. A lock, a garage door and the like ask on the panel
at every use, as from any screen of the home (HA-103). @req HA-82
"""

from __future__ import annotations

from collections.abc import Container, Iterable, Iterator
from dataclasses import dataclass
import json
import re
from typing import Any, NamedTuple

from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .asking import NESTED, asks, named as entities_named, touched
from .bindings import SHORT, Shape, named_entity, short_name, short_names, unit_of
from .calls import TARGETS, as_sequences
from .designs import renamed
from .lumilang import _instances, _scoped, _walk
from .spec import PAGE_VERBS
from .wiring import NUMBER, OFFERS, OPTIONS, Attr, Row, _has, _resolve

SAFETY = ("lock", "alarm_control_panel", "siren", "valve")
SAFETY_COVERS = ("garage", "door", "gate")
COVER = "cover"
KEY_LEN, VERB_LEN = 32, 48  # characters of a state key and of a verb (the document language's)
WORDS = 40  # choices listed of one entity
UP, DOWN = "_up", "_down"
# Choices that carry names people and their devices were given: told only where the person shares names.
NAMED = ("source",)


class NoControl(ValueError):
    """Why a button with this name does nothing, and what would."""


class Plain(NamedTuple):
    """A control that needs no value: its service, and the supported_features it needs (all bits of any one mask)."""

    service: str
    masks: tuple[int, ...] = ()


_SWITCH = {"on": Plain("turn_on"), "off": Plain("turn_off"), "toggle": Plain("toggle")}
_SELECT = {"next": Plain("select_next"), "previous": Plain("select_previous")}
PLAIN: dict[str, dict[str, Plain]] = {
    "light": _SWITCH,
    "switch": _SWITCH,
    "input_boolean": _SWITCH,
    "humidifier": _SWITCH,
    "automation": {**_SWITCH, "trigger": Plain("trigger")},
    "fan": {"on": Plain("turn_on", (32,)), "off": Plain("turn_off", (16,)), "toggle": Plain("toggle", (48,))},
    "cover": {
        "open": Plain("open_cover", (1,)),
        "close": Plain("close_cover", (2,)),
        "stop": Plain("stop_cover", (8,)),
        "toggle": Plain("toggle", (3,)),
        "tilt_open": Plain("open_cover_tilt", (16,)),
        "tilt_close": Plain("close_cover_tilt", (32,)),
        "tilt_stop": Plain("stop_cover_tilt", (64,)),
    },
    "climate": {"on": Plain("turn_on", (256,)), "off": Plain("turn_off", (128,)), "toggle": Plain("toggle", (384,))},
    "media_player": {
        "play_pause": Plain("media_play_pause", (16385,)),
        "play": Plain("media_play", (16384,)),
        "pause": Plain("media_pause", (1,)),
        "stop": Plain("media_stop", (4096,)),
        "next": Plain("media_next_track", (32,)),
        "previous": Plain("media_previous_track", (16,)),
        "volume_up": Plain("volume_up", (4, 1024)),
        "volume_down": Plain("volume_down", (4, 1024)),
        "mute": Plain("volume_mute", (8,)),
        "on": Plain("turn_on", (128,)),
        "off": Plain("turn_off", (256,)),
        "toggle": Plain("toggle", (384,)),
    },
    "scene": {"activate": Plain("turn_on")},
    "script": {"run": Plain("turn_on")},
    "button": {"press": Plain("press")},
    "input_button": {"press": Plain("press")},
    "select": _SELECT,
    "input_select": _SELECT,
    "vacuum": {
        "start": Plain("start", (8192,)),
        "pause": Plain("pause", (4,)),
        "stop": Plain("stop", (8,)),
        "dock": Plain("return_to_base", (16,)),
    },
    # These ask on the panel at every use, as a garage door does (HA-103): the call passes asking.py like any tap's.
    "lock": {"lock": Plain("lock"), "unlock": Plain("unlock"), "open": Plain("open", (1,))},
    "valve": {
        "open": Plain("open_valve", (1,)),
        "close": Plain("close_valve", (2,)),
        "stop": Plain("stop_valve", (8,)),
        "toggle": Plain("toggle", (3,)),
    },
    "timer": {"start": Plain("start"), "pause": Plain("pause"), "cancel": Plain("cancel")},
}
# A tile's bar turns these into percent; a screen's slider holds the attribute as it is.
_RAW = {"brightness_pct": ("brightness", 0, 255), "volume_level": ("volume_level", 0, 1)}
# How far `<control>_up` and `_down` go; a range not listed has none (the volume's are services of their own).
_STEPS = {
    "temperature": Attr("target_temp_step", 0.5),
    "value": Attr("step", 1),
    "percentage": Attr("percentage_step", 10),
    "humidity": 5,
    "brightness": 26,
}


def safety_of(entity_id: str, device_class: Any) -> str | None:
    """The safety group an entity belongs to (a domain, or `cover.garage`), else None."""
    domain = entity_id.partition(".")[0]
    if domain in SAFETY:
        return domain
    return f"{COVER}.{device_class}" if domain == COVER and device_class in SAFETY_COVERS else None


def critical(hass: HomeAssistant, entity_id: str) -> bool:
    """A device a screen an assistant drew never operates unless a person allowed it in Home Assistant (HA-147): one of
    the safety groups, siren included, or one that asks on a panel (a lock, a way in, one the person marked)."""
    state = hass.states.get(entity_id)
    entry = er.async_get(hass).async_get(entity_id)
    kinds = {entry.device_class, entry.original_device_class} if entry else set()
    kinds.add(state.attributes.get("device_class") if state else None)
    return any(safety_of(entity_id, kind) for kind in kinds) or asks(hass, entity_id)


def reach(hass: HomeAssistant, entity_id: str) -> set[str]:
    """The critical devices using `entity_id` reaches as far as Home Assistant can see: itself, a group's or a scene's
    members, what a script's or an automation's actions name."""
    return touched(hass, entity_id, ask=critical)


class Range(NamedTuple):
    service: str
    field: str
    key: str | None  # the attribute that shows it; None: the state
    lo: Any
    hi: Any
    row: Row


def _ranges(domain: str) -> dict[str, Range]:
    out = {}
    for row in OFFERS.get(domain, ()):
        if row.type == NUMBER and row.service and row.field:
            name, lo, hi = _RAW.get(row.field, (row.field, row.detail["lo"], row.detail["hi"]))
            out[name] = Range(row.service, name, row.attribute, lo, hi, row)
    return out


def _choices(domain: str) -> dict[str, Row]:
    """The controls that take one of the entity's own words; an alarm's modes are no such list."""
    rows = [r for r in OFFERS.get(domain, ()) if r.type == OPTIONS and isinstance(r.detail.get("options"), Attr)]
    return {r.field: r for r in rows if r.field}


def _bits(state: State) -> int:
    bits = state.attributes.get("supported_features")
    return int(bits) if isinstance(bits, int) else 0


def _meets(state: State, masks: tuple[int, ...]) -> bool:
    bits = _bits(state)
    return not masks or any(bits & m == m for m in masks)


def _word(choice: str) -> str:
    return choice.lower().replace(" ", "_")


def _words(state: State, row: Row) -> dict[str, str]:
    """The choices of one control by the word that names them."""
    listed = state.attributes.get(row.detail["options"].name)
    found = [o for o in listed if isinstance(o, str)] if isinstance(listed, (list, tuple)) else []
    return {_word(o): o for o in reversed(found)}


def _bound(state: State, v: Any) -> Any:
    return _resolve(v, dict(state.attributes), 0, "")


def offered(state: State) -> list[str]:
    """The controls this entity has now, by name."""
    domain, attrs, bits = state.domain, dict(state.attributes), _bits(state)
    out = [name for name, c in PLAIN.get(domain, {}).items() if _meets(state, c.masks)]
    for name, r in _ranges(domain).items():
        if _has(attrs, bits, r.row):
            out += [name, *([name + UP, name + DOWN] if name in _STEPS else [])]
    return out + [name for name, row in _choices(domain).items() if _has(attrs, bits, row) and _words(state, row)]


def table(domain: str) -> dict[str, str]:
    """A domain's controls as an assistant reads them: what each one takes, nothing for a plain one."""
    out = dict.fromkeys(PLAIN.get(domain, {}), "")
    for name, r in _ranges(domain).items():
        lo, hi = (v.name if isinstance(v, Attr) else v for v in (r.lo, r.hi))
        out[name] = f"{lo}..{hi}, shown by {f'.{r.key}' if r.key else 'the state'}"
        if name in _STEPS:
            out |= {name + UP: "", name + DOWN: ""}
    return out | {f"{name}.<word>": f"a word of the entity's choices.{name}" for name in _choices(domain)}


def called(state: State) -> str:
    """What an entity is written as: its id, or its short name where a key or a verb would have no room for the id."""
    shown = [r.key for r in _ranges(state.domain).values() if r.key]
    shown += [a for a in ("current_temperature", "current_humidity") if a in state.attributes]
    longest = max((len(a) + 1 for a in shown), default=0)
    verb = max((len(c) + 1 for c in offered(state)), default=0)
    words = [f"{n}.{w}" for n, r in _choices(state.domain).items() for w in list(_words(state, r))[:WORDS]]
    verb = max([verb, *(len(w) + 1 for w in words)])
    room = min(KEY_LEN - longest, VERB_LEN - verb)
    return state.entity_id if len(state.entity_id) <= room else short_name(state.entity_id)


def described(state: State, names: bool = True) -> dict[str, Any]:
    """What an assistant is told of one entity beside its domain's table: `key`, the short name its state keys need;
    `verb`, what its controls' names start with; `lacks` and `choices`. No `verb`: it can only be shown. Without
    `names` a control of NAMED is one it lacks."""
    name = called(state)
    out: dict[str, Any] = {} if name == state.entity_id else {"key": name}
    if not (has := [name for name in offered(state) if names or name not in NAMED]):
        return out
    every = [*PLAIN.get(state.domain, {}), *_ranges(state.domain), *_choices(state.domain)]
    lacks = [name for name in every if name not in has]
    choices = {n: list(_words(state, r))[::-1][:WORDS] for n, r in _choices(state.domain).items() if n in has}
    ranges = {n: span for n in has if (span := _span(state, n)) is not None}
    extra = ({"choices": choices} if choices else {}) | ({"ranges": ranges} if ranges else {})
    return out | {"verb": name} | ({"lacks": lacks} if lacks else {}) | extra


def _span(state: State, control: str) -> list[Any] | None:
    """A ranged control's [low, high] now, with its step where it has one (R77): what a screen's scale maps onto."""
    if (r := _ranges(state.domain).get(control)) is None:
        return None
    lo, hi = _number(_bound(state, r.lo)), _number(_bound(state, r.hi))
    if lo is None or hi is None:
        return None
    by = _number(_bound(state, _STEPS[control])) if control in _STEPS else None
    return [lo, hi, by] if by else [lo, hi]


@dataclass(frozen=True)
class Found:
    """A control name that means something here."""

    state: State
    control: str
    word: str | None
    choice: str | None = None

    @property
    def range(self) -> Range | None:
        return _ranges(self.state.domain).get(self.control)

    @property
    def wants_value(self) -> bool:
        return self.range is not None and self.word is None


def is_name(text: str) -> bool:
    """Whether a verb is written as a control of an entity: of a kind that has controls, or one that guards the home."""
    parts = text.split(".", 3)
    known = parts[0] in PLAIN or parts[0] in OFFERS or parts[0] in SAFETY
    return len(parts) > 2 and (known or SHORT.fullmatch(f"{parts[0]}.{parts[1]}") is not None)


def _number(text: Any) -> float | None:
    if isinstance(text, bool):
        return None
    try:
        number = float(text)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number - number == 0 else None  # neither infinite nor NaN


def find(hass: HomeAssistant, name: str, short: dict[str, list[str]] | None = None) -> Found:
    """The control `name` means; NoControl says why there is none. `short`: `short_names`, for many of them."""
    parts = name.split(".", 3)
    if not is_name(name):
        raise NoControl(f"{name}: no control of an entity. {HOW}")
    entity = f"{parts[0]}.{parts[1]}"
    if (state := named_entity(hass, entity, short)) is None:
        raise NoControl(f"{entity}: no such entity")
    has, word = offered(state), parts[3] if len(parts) > 3 else None
    if parts[2] not in has:
        raise NoControl(f"{entity} has no control {parts[2]}; it has {', '.join(has) or 'none: show its state'}")
    found = Found(state, parts[2], word)
    if (row := _choices(state.domain).get(found.control)) is not None:
        words = _words(state, row)
        if word not in words:
            listed = ", ".join(list(words)[::-1][:WORDS])
            raise NoControl(f"{entity}.{found.control} needs one of its choices after it: {listed}")
        return Found(state, found.control, word, words[word])
    if word is None:
        return found
    if (r := found.range) is None:
        raise NoControl(f"{entity}.{found.control} takes nothing after it, not {word}")
    number, lo, hi = _number(word), _number(_bound(state, r.lo)), _number(_bound(state, r.hi))
    if number is None or lo is None or hi is None or not lo <= number <= hi:
        raise NoControl(f"{entity}.{found.control} takes a number from {lo} to {hi}, not {word}")
    return found


def step(hass: HomeAssistant, name: str, value: Any = None) -> dict[str, Any]:
    """The one action a tap of `name` runs, with every value literal; NoControl when it runs nothing."""
    found = find(hass, name)
    state, control = found.state, found.control
    if state.state == STATE_UNAVAILABLE:  # Home Assistant would skip it without a word, after a question on the panel
        raise NoControl(f"{state.entity_id} is unavailable now")
    if (plain := PLAIN.get(state.domain, {}).get(control)) is not None:
        service, data = f"{state.domain}.{plain.service}", {}
        if control == "mute":
            data = {"is_volume_muted": state.attributes.get("is_volume_muted") is not True}
    elif found.choice is not None:
        row = _choices(state.domain)[control]
        service, data = str(row.service), {control: found.choice}
    else:
        service, data = _ranged(found, value)
    return {"action": service, "target": {"entity_id": state.entity_id}, **({"data": data} if data else {})}


def _ranged(found: Found, value: Any) -> tuple[str, dict[str, Any]]:
    state, control = found.state, found.control
    ranges = _ranges(state.domain)
    base = control.removesuffix(UP).removesuffix(DOWN)
    r = found.range or ranges[base]
    if found.range is None:
        now = _number(state.attributes.get(r.key) if r.key else state.state)
        by = _number(_bound(state, _STEPS[base]))
        if now is None or by is None:
            raise NoControl(f"{state.entity_id}: it has no {base} now to step from")
        number: float | None = now + (by if control.endswith(UP) else -by)
    else:
        number = _number(value if found.word is None else found.word)
        if number is None:
            raise NoControl(f"{state.entity_id}.{control} needs a value: a slider's, a drag's, or a number after it")
    lo, hi = _number(_bound(state, r.lo)), _number(_bound(state, r.hi))
    number = min(max(number, lo if lo is not None else number), hi if hi is not None else number)
    number = round(number, 4)
    return r.service, {r.field: int(number) if number == int(number) else number}


@dataclass(frozen=True)
class Control:
    """A kept screen's control as a panel runs it, a script's way: looked up at every tap. `hass` is the panel's
    `asks.hass`, so what opens the home asks first (HA-103). @req HA-82"""

    hass: HomeAssistant
    name: str
    agreed: dict[str, str]  # the device the person was shown for it (`identity`)
    shape: Shape | None = None  # a connected button's value, from the screen's range and unit to the entity's (R77)

    async def async_run(self, variables: dict[str, Any], context: Context) -> None:
        call = step(self.hass, self.name, self._value(variables.get("value")))
        if identity(self.hass, call["target"]["entity_id"]) != self.agreed:
            raise NoControl(f"{self.name}: not the device this screen was kept with; keep the screen again")
        domain, service = call["action"].split(".", 1)
        data = {**call["target"], **call.get("data", {})}  # every value literal: none is read as a template
        await self.hass.services.async_call(domain, service, data, blocking=True, context=context)

    def _value(self, value: Any) -> Any:
        if self.shape is None or (number := _number(value)) is None:
            return value
        found = find(self.hass, self.name)
        r = found.range or _ranges(found.state.domain).get(found.control.removesuffix(UP).removesuffix(DOWN))
        return self.shape.back(number, unit_of(self.hass, found.state, r.key if r else None))


# --- a document's own names ------------------------------------------------------------------------


class Emit(NamedTuple):
    """A verb a document's control sends."""

    verb: str  # as the panel sends it, in its component instance's scope
    name: str  # as it is written
    valued: bool  # whether one value comes with it
    key: str | None  # the state key that value is held in, scoped


_SENDS = ("change", "drag", "drag-end", "submit")  # triggers that carry the control's own value


def _sent(node: dict[str, Any], trigger: str, action: Any) -> tuple[bool, str | None]:
    """Whether one value goes with the verb, and the key the document holds it in."""
    if isinstance(action, dict) and isinstance(written := action.get("set"), dict):
        return len(written) == 1, next(iter(written)) if len(written) == 1 else None
    if trigger not in _SENDS or node.get("type") == "toggle":
        return False, None
    if trigger.startswith("drag"):
        drag = node.get("drag")
        ways = [w["set"] for w in drag.values() if _is_way(w)] if isinstance(drag, dict) else []
        return len(ways) == 1, ways[0] if len(ways) == 1 else None
    value = node.get("value")
    return True, value["$"] if isinstance(value, dict) and isinstance(value.get("$"), str) else None


def _is_way(part: Any) -> bool:
    return isinstance(part, dict) and isinstance(part.get("set"), str)


def _actions(node: dict[str, Any]) -> list[tuple[str, Any]]:
    """(trigger, action) of every event a node answers, a swipe's by direction."""
    on = node.get("on")
    out: list[tuple[str, Any]] = []
    for trigger, given in on.items() if isinstance(on, dict) else []:
        many = trigger == "swipe" and isinstance(given, dict)
        out += [(trigger, a) for a in (given.values() if many else [given])]
    return out


def _verb(action: Any) -> Any:
    return action.get("emit") if isinstance(action, dict) else action


def emits(document: dict[str, Any]) -> list[Emit]:
    """Every verb written out in a document, in order."""
    out: list[Emit] = []
    for prefix, tree, _ in _instances(document):

        def visit(node: dict[str, Any], prefix: str = prefix) -> None:
            for trigger, action in _actions(node):
                if isinstance(verb := _verb(action), str) and "{" not in verb:
                    valued, key = _sent(node, trigger, action)
                    held = _scoped(prefix, key) if key is not None else None
                    out.append(Emit(_scoped(prefix, verb), verb.removeprefix("/"), valued, held))

        _walk(tree, visit, skip="set")
    return out


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            if k != "$":
                yield from _strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)


def takes_verbs(document: dict[str, Any]) -> bool:
    """Whether a control takes its verb from a row or a parameter."""
    found: list[bool] = []
    _walk(document, lambda n: found.extend(_is_taken(_verb(a)) for _, a in _actions(n)), skip="set")
    return any(found)


def _is_taken(verb: Any) -> bool:
    return isinstance(verb, dict) or (isinstance(verb, str) and "{" in verb)


def names_in(document: dict[str, Any], state: dict[str, Any] | None = None) -> dict[str, str]:
    """{the verb as the panel sends it: the control's name} for every control name written in a kept document: in a
    control, or, where one takes its verb from a row or a parameter, in the document's own texts and sample values. What
    an entity reports is never among them."""
    out = {e.verb: e.name for e in emits(document) if is_name(e.name)}
    if takes_verbs(document):
        scopes = {prefix for prefix, _, _ in _instances(document)}
        for text in _strings([document, state or {}]):
            if is_name(text) and " " not in text and "{" not in text:
                out |= {scope + text: text for scope in scopes if scope + text not in out}
    return out


def shown_by(hass: HomeAssistant, document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The bindings a slider's or a drag's own key gets from the control it sends: it then follows the entity."""
    out: dict[str, dict[str, Any]] = {}
    for e in emits(document):
        if e.key is None or not is_name(e.name):
            continue
        try:
            found = find(hass, e.name)
        except NoControl:
            continue
        if found.wants_value and (r := found.range) is not None:
            out[e.key] = {"entity_id": found.state.entity_id, **({"attribute": r.key} if r.key else {})}
    return out


def listed(hass: HomeAssistant, names: Iterable[str], acts: Iterable[Act] = ()) -> list[dict[str, Any]]:
    """What a screen can operate, for the person who keeps it: each entity with its name and controls, the calls of
    its design's own actions (`acts`) among them."""
    out: dict[str, dict[str, Any]] = {}
    short = short_names(hass)
    for name in sorted(set(names)):
        try:
            found = find(hass, name, short)
        except NoControl:
            continue
        eid = found.state.entity_id
        row = out.setdefault(eid, {"entity_id": eid, "name": found.state.name, "controls": []})
        word = found.choice or found.word
        shown = f"{found.control} {word}" if word else found.control
        if shown not in row["controls"]:
            row["controls"].append(shown)
    for act in acts:
        for eid in act.entities:
            state = hass.states.get(eid)
            row = out.setdefault(eid, {"entity_id": eid, "name": state.name if state else eid, "controls": []})
            if (shown := act.service.removeprefix(f"{eid.partition('.')[0]}.")) not in row["controls"]:
                row["controls"].append(shown)
    return [out[k] for k in sorted(out)]


def identity(hass: HomeAssistant, entity_id: str) -> dict[str, str]:
    """One entity, told from another that gets its id later: by its registry entry too, where it has one."""
    entry = er.async_get(hass).async_get(entity_id)
    return {"entity_id": entity_id, **({"registry": entry.id} if entry else {})}


def judged(hass: HomeAssistant, names: Iterable[str]) -> tuple[dict[str, dict[str, str]], list[dict[str, str]]]:
    """({name: the device it operates}, [what is not there]) of the controls a document names, as things are now: the
    first is all a kept screen may do, the second is shown to the person as not allowed."""
    agreed, absent, short = {}, [], short_names(hass)
    for name in sorted(set(names)):
        try:
            agreed[name] = identity(hass, find(hass, name, short).state.entity_id)
        except NoControl:
            domain, thing, control = name.split(".", 2)
            state = named_entity(hass, entity := f"{domain}.{thing}", short)
            problem = "not_offered" if state else "unknown_entity"
            absent.append({"entity_id": state.entity_id if state else entity, "control": control, "problem": problem})
    return agreed, absent


def composed(document: dict[str, Any], handled: Iterable[str]) -> list[dict[str, str]]:
    """The controls whose name is put together from a value (`light.{room}.on`): none runs, so the person is told. One
    the design's own actions (`handled`) answer is no such control."""
    found: set[str] = set()

    def visit(node: dict[str, Any]) -> None:
        for _, action in _actions(node):
            if isinstance(verb := _verb(action), str) and "{" in verb and not _PARAM.fullmatch(verb):
                answers = re.compile("(?:.*/)?" + ".+".join(map(re.escape, _PARAM.split(verb))))
                if not any(map(answers.fullmatch, handled)):
                    found.add(verb)

    _walk(document, visit, skip="set")
    parts = [verb.rpartition(".") if "." in verb else (verb, "", "") for verb in sorted(found)]
    return [{"entity_id": entity, "control": control, "problem": "composed"} for entity, _, control in parts]


_PARAM = re.compile(r"\{[^{}]*\}")


class Act(NamedTuple):
    """One call of a design's own action: the service, the entities it names, and the rest."""

    service: str
    entities: list[str]
    aim: str  # the rest of the call, as it is written
    open: bool  # worked out at the tap, from a value the screen sends or a state: what it reaches can't be told now


def _joined(step: dict[str, Any], key: str) -> Any:
    """A step's data with its `_template` twin, which wins; no mapping where either is one template."""
    data, more = step.get(key) or {}, step.get(f"{key}_template") or {}
    return {**data, **more} if isinstance(data, dict) and isinstance(more, dict) else [data, more]


def _steps(value: Any) -> Iterator[tuple[str, Any, Any]]:
    """(service, target, data) of every step of an action sequence that does something, whichever branch runs."""
    if isinstance(value, list):
        for one in value:
            yield from _steps(one)
    if not isinstance(value, dict) or value.get("enabled") is False:
        return
    if service := value.get("action") or value.get("service") or value.get("service_template"):
        target = value.get("target") or {}
        if ATTR_ENTITY_ID in value:  # as Home Assistant joins them: the step's own wins over its target's
            own = {ATTR_ENTITY_ID: value[ATTR_ENTITY_ID]}
            target = {**target, **own} if isinstance(target, dict) else [own, target]
        yield str(service), target, _joined(value, "data")
    elif "scene" in value:
        yield "scene.turn_on", {ATTR_ENTITY_ID: value["scene"]}, {}
    elif "event" in value:
        yield f"event {value['event']}", {}, _joined(value, "event_data")
    elif "device_id" in value and "condition" not in value and "trigger" not in value:
        rest = {k: v for k, v in value.items() if k not in ("domain", "type", "alias", "enabled", "metadata")}
        yield f"device {value.get('domain')}.{value.get('type')}", rest, {}
    for key in NESTED:
        yield from _steps(value.get(key))


_DEVICES = re.compile(r"entit|device|area|floor|label|member|player")  # in the name of a field that takes some
_SECRET = frozenset({"code", "password", "pin", "usercode"})


def acts(hass: HomeAssistant, sequence: Any) -> list[Act]:
    """What an action of a design does, for the person who keeps a screen drawn from it: the devices it names, and
    beside them all the rest of the call as it is written."""
    out = []
    for service, target, data in _steps(sequence):
        shown, whole = _either(service), isinstance(target, dict) and isinstance(data, dict)
        call = {**data, **target} if whole else {}  # as Home Assistant joins them: the target wins
        ids = {key: _devices(hass, key, value) for key, value in call.items()}
        unknown = not whole or "{" in shown or any(_worked_out(key, value) for key, value in call.items())
        rest = {k: v for k, v in call.items() if unknown or k != ATTR_ENTITY_ID or not ids[k]}
        text = _masked(rest if whole else [part for part in (target, data) if part])
        written = json.dumps(text, ensure_ascii=False, default=str) if text else ""
        found = [] if unknown else list(dict.fromkeys(e for of_key in ids.values() for e in of_key))
        out.append(Act(shown, found, written, unknown))
    return out


def _devices(hass: HomeAssistant, key: str, value: Any) -> list[str]:
    """The entities one field of a call names: in one that takes devices also those that are not there."""
    if key in TARGETS and key != ATTR_ENTITY_ID:
        return []
    if _DEVICES.search(str(key)):
        return entities_named(hass, {ATTR_ENTITY_ID: list(value) if isinstance(value, dict) else value})
    return entities_named(hass, {key: value})


def _worked_out(key: str, value: Any) -> bool:
    """Whether a field may bring in a device only at the tap: a template anywhere but as a plain field's one value."""
    if _DEVICES.search(str(key)) is None and isinstance(value, str):
        return _templated(key)
    return _templated({key: value})


def _templated(value: Any) -> bool:
    if isinstance(value, dict):
        return any(_templated(part) for pair in value.items() for part in pair)
    if isinstance(value, list):
        return any(map(_templated, value))
    return isinstance(value, str) and ("{{" in value or "{%" in value or "{#" in value)


def _masked(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: "•••" if str(k).lower() in _SECRET and not _templated(v) else _masked(v) for k, v in value.items()}
    return [_masked(v) for v in value] if isinstance(value, list) else value


_CHOSEN = re.compile(r"((?:\w+\.)?)\{\{(.*)\}\}")
_FIRST = re.compile(r"'([\w.]+)'(?: if (.*))?")


def _either(service: str) -> str:
    """A service picked from a few written ones, as a switch's or a blind's tile does, by all their names; any other
    template as it is written."""
    names: list[str] = []
    found = _CHOSEN.fullmatch(service)
    rest = found[2].strip() if found else ""
    while found:
        rest = rest[1:-1] if rest.startswith("(") and rest.endswith(")") else rest
        if (one := _FIRST.fullmatch(rest)) is None:
            break
        names.append(one[1])
        if one[2] is None:
            return found[1] + " / ".join(names)
        depth = 0
        for at, char in enumerate(one[2]):  # past the condition: to the `else` outside its brackets
            depth += (char == "(") - (char == ")")
            if depth == 0 and one[2].startswith(" else ", at):
                rest = one[2][at + 6 :].strip()
                break
        else:
            break
    return service


def judged_actions(
    hass: HomeAssistant, actions: dict[str, Any]
) -> tuple[dict[str, list[dict[str, str]]], list[Act], list[dict[str, str]]]:
    """`judged` for a design's own actions: ({verb: the devices it names}, [what those do], [what is not there]). An
    action with a part that is missing is not kept at all."""
    agreed: dict[str, list[dict[str, str]]] = {}
    does: list[Act] = []
    absent: list[dict[str, str]] = []
    for verb, sequence in as_sequences(actions).items():
        missing = []
        for act in (found := acts(hass, sequence)):
            if act.open:
                missing.append({"entity_id": act.service, "control": act.aim, "problem": "composed"})
                continue
            gone = [e for e in act.entities if hass.states.get(e) is None]
            missing += [{"entity_id": e, "control": act.service, "problem": "unknown_entity"} for e in gone]
            if not act.service.startswith(("event ", "device ")) and not _there(hass, act.service):
                missing.append({"entity_id": act.service, "control": "", "problem": "not_offered"})
        if missing:
            absent += [m for m in missing if m not in absent]
            continue
        devices = dict.fromkeys(e for act in found for e in act.entities)
        agreed[verb] = [identity(hass, e) for e in devices]
        does += [act for act in found if act not in does]
    return agreed, does, absent


def _there(hass: HomeAssistant, service: str) -> bool:
    """Whether there is such a service: every one of those `_either` names."""
    first, *more = service.split(" / ")
    domain = first.partition(".")[0]
    every = [first, *(name if "." in name else f"{domain}.{name}" for name in more)]
    return all(hass.services.has_service(*name.partition(".")[::2]) for name in every)


def dead(
    hass: HomeAssistant,
    document: dict[str, Any],
    handled: Container[str] | None,
    state: dict[str, Any] | None = None,
    visible: Container[str] | None = None,
    names: bool = True,
) -> list[tuple[str, str]]:
    """[(verb, why)] for every control of a document that would do nothing once a person kept it. `handled`: the verbs
    something else answers, None where that is not known (then only a control's name is judged); `visible`: the entities
    the asker may learn of, any other is one that does not exist; `names`: whether it may learn the choices of NAMED."""
    out: dict[str, str] = {}
    short = short_names(hass)
    for e in emits(document):
        if e.verb in out or e.verb in PAGE_VERBS or (handled is not None and e.verb in handled):
            continue
        if not is_name(e.name):
            if handled is not None:
                out[e.verb] = f"{e.verb}: nothing answers this verb, so its control does nothing. {HOW}"
            continue
        if why := _why(hass, e.name, visible, e.valued, names, short):
            out[e.verb] = why
    if takes_verbs(document) and handled is not None:
        taken = {n for v, n in names_in(document, state).items() if v not in handled}
        if not taken and not handled:
            out["emit"] = f"a control takes its verb from a row or a parameter, and none there is a control. {HOW}"
        left = [n for n in sorted(taken) if n not in out]
        out |= {n: why for n in left if (why := _why(hass, n, visible, True, names, short))}
    return list(out.items())


def entities(hass: HomeAssistant, names: dict[str, str]) -> set[str]:
    """The entities a screen's controls name: a short name's own, and an id that is gone as it is written."""
    out = set()
    for name in names.values():
        entity = ".".join(name.split(".", 2)[:2])
        state = named_entity(hass, entity)
        if state is not None or not SHORT.fullmatch(entity):
            out.add(state.entity_id if state is not None else entity)
    return out


def replaced(hass: HomeAssistant, screen: dict[str, Any], old: str, new: str, picked: bool = False) -> dict[str, Any]:
    """A kept screen with the entity `new` in `old`'s place, under whichever name the document has it, and by the name
    of `new` its keys and verbs have room for. The bindings aim at the entity itself. `picked`: a person chose `new`
    in the repair, so what it offers now is agreed to; a rename leaves the device agreed to the one it was."""
    state = hass.states.get(new)  # none yet while it is being renamed
    name, short = called(state) if state else short_name(new), short_name(old)

    def names(value: Any) -> Any:
        if isinstance(value, dict):
            return {names(k): names(v) for k, v in value.items()}
        if isinstance(value, list):
            return [names(v) for v in value]
        return renamed(renamed(value, old, name), short, short_name(new))

    out = renamed(screen, old, new)
    out |= {part: names(screen[part]) for part in ("document", "source", "state") if part in screen}

    def device(it: dict[str, str]) -> dict[str, str]:
        if it["entity_id"] != old:
            return it
        return identity(hass, new) if picked else {**it, "entity_id": new}

    agreed = {names(k): device(it) for k, it in screen["controls"].items()}
    if picked:
        there = judged(hass, [k for k, it in agreed.items() if it["entity_id"] == new])[0]
        agreed = {k: it for k, it in agreed.items() if it["entity_id"] != new or k in there}
    out["controls"] = agreed
    if "critical" in screen:
        out["critical"] = [new if e == old else e for e in screen["critical"] or []]
    out["runs"] = {names(verb): [device(it) for it in its] for verb, its in (screen.get("runs") or {}).items()}
    out["actions"] = {names(verb): steps for verb, steps in out["actions"].items()}
    return out | {"bindings": {names(key): bound for key, bound in out["bindings"].items()}}


HOW = "Write an entity's control: <verb of the entity>.<control of its kind>, as cover.window.open"


def _why(
    hass: HomeAssistant,
    name: str,
    visible: Container[str] | None,
    valued: bool,
    names: bool,
    short: dict[str, list[str]],
) -> str | None:
    entity = ".".join(name.split(".", 2)[:2])
    state = named_entity(hass, entity, short)
    if visible is not None and (state is None or state.entity_id not in visible):
        return f"{name}: no such entity, so this control does nothing"  # as one that is not shared
    if not names and name.split(".", 3)[2] in NAMED:  # the same whatever the word is
        return f"{name}: its choices are not shared, as they hold names. Use another control of {entity}"
    try:
        found = find(hass, name, short)
    except NoControl as err:
        return f"{name}: this control does nothing. {err}"
    if found.wants_value and not valued:
        return (
            f"{name}: this control sends no value. Put it on a slider's `change` or a drag's `drag-end`, "
            f"or write the number after it, as {name}.50"
        )
    return None
