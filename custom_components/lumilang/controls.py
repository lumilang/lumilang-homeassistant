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
from typing import Any, NamedTuple

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Context, HomeAssistant, State
from homeassistant.helpers import entity_registry as er

from .bindings import SHORT, named_entity, short_name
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
    return out | {"verb": name} | ({"lacks": lacks} if lacks else {}) | ({"choices": choices} if choices else {})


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


def find(hass: HomeAssistant, name: str) -> Found:
    """The control `name` means; NoControl says why there is none."""
    parts = name.split(".", 3)
    if not is_name(name):
        raise NoControl(f"{name}: no control of an entity. {HOW}")
    entity = f"{parts[0]}.{parts[1]}"
    if (state := named_entity(hass, entity)) is None:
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

    async def async_run(self, variables: dict[str, Any], context: Context) -> None:
        call = step(self.hass, self.name, variables.get("value"))
        if identity(self.hass, call["target"]["entity_id"]) != self.agreed:
            raise NoControl(f"{self.name}: not the device this screen was kept with; keep the screen again")
        domain, service = call["action"].split(".", 1)
        data = {**call["target"], **call.get("data", {})}  # every value literal: none is read as a template
        await self.hass.services.async_call(domain, service, data, blocking=True, context=context)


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


def listed(hass: HomeAssistant, names: dict[str, str]) -> list[dict[str, Any]]:
    """What a screen can operate, for the person who keeps it: each entity with its name and controls."""
    out: dict[str, dict[str, Any]] = {}
    for name in names.values():
        try:
            found = find(hass, name)
        except NoControl:
            continue
        eid = found.state.entity_id
        row = out.setdefault(eid, {"entity_id": eid, "name": found.state.name, "controls": []})
        word = found.choice or found.word
        shown = f"{found.control} {word}" if word else found.control
        if shown not in row["controls"]:
            row["controls"].append(shown)
    return [out[k] for k in sorted(out)]


def identity(hass: HomeAssistant, entity_id: str) -> dict[str, str]:
    """One entity, told from another that gets its id later: by its registry entry too, where it has one."""
    entry = er.async_get(hass).async_get(entity_id)
    return {"entity_id": entity_id, **({"registry": entry.id} if entry else {})}


def judged(hass: HomeAssistant, names: Iterable[str]) -> tuple[dict[str, dict[str, str]], list[dict[str, str]]]:
    """({name: the device it operates}, [what is not there]) of the controls a document names, as things are now: the
    first is all a kept screen may do, the second is shown to the person as not allowed."""
    agreed, absent = {}, []
    for name in sorted(set(names)):
        try:
            agreed[name] = identity(hass, find(hass, name).state.entity_id)
        except NoControl:
            domain, thing, control = name.split(".", 2)
            state = named_entity(hass, entity := f"{domain}.{thing}")
            problem = "not_offered" if state else "unknown_entity"
            absent.append({"entity_id": state.entity_id if state else entity, "control": control, "problem": problem})
    return agreed, absent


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
    for e in emits(document):
        if e.verb in out or e.verb in PAGE_VERBS or (handled is not None and e.verb in handled):
            continue
        if not is_name(e.name):
            if handled is not None:
                out[e.verb] = f"{e.verb}: nothing answers this verb, so its control does nothing. {HOW}"
            continue
        if why := _why(hass, e.name, visible, e.valued, names):
            out[e.verb] = why
    if takes_verbs(document) and handled is not None:
        taken = {n for v, n in names_in(document, state).items() if v not in handled}
        if not taken and not handled:
            out["emit"] = f"a control takes its verb from a row or a parameter, and none there is a control. {HOW}"
        out |= {n: why for n in sorted(taken) if n not in out and (why := _why(hass, n, visible, True, names))}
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


def replaced(hass: HomeAssistant, screen: dict[str, Any], old: str, new: str) -> dict[str, Any]:
    """A kept screen with the entity `new` in `old`'s place, under whichever name the document has it, and by the name
    of `new` its keys and verbs have room for. The bindings aim at the entity itself."""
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
    # What the person agreed to goes on for the same device under its new id, or for the one picked in the repair.
    agreed = screen["controls"].items()
    out["controls"] = {names(k): identity(hass, new) if it["entity_id"] == old else it for k, it in agreed}
    return out | {"bindings": {names(key): bound for key, bound in out["bindings"].items()}}


HOW = "Write an entity's control: <verb of the entity>.<control of its kind>, as cover.window.open"


def _why(hass: HomeAssistant, name: str, visible: Container[str] | None, valued: bool, names: bool) -> str | None:
    entity = ".".join(name.split(".", 2)[:2])
    state = named_entity(hass, entity)
    if visible is not None and (state is None or state.entity_id not in visible):
        return f"{name}: no such entity, so this control does nothing"  # as one that is not shared
    if not names and name.split(".", 3)[2] in NAMED:  # the same whatever the word is
        return f"{name}: its choices are not shared, as they hold names. Use another control of {entity}"
    try:
        found = find(hass, name)
    except NoControl as err:
        return f"{name}: this control does nothing. {err}"
    if found.wants_value and not valued:
        return (
            f"{name}: this control sends no value. Put it on a slider's `change` or a drag's `drag-end`, "
            f"or write the number after it, as {name}.50"
        )
    return None
