"""What opens the home asks first: Home Assistant's own confirmation on the panel, at every use.  @req HA-103

Every action a tap starts runs with `Asks.hass` in Home Assistant's place, so each service call it makes passes
`async_check` with the devices it really names, whatever wrote the screen: a template, a condition, a device action.
A call that touches a device that asks waits there for a finger on the panel; without one it is not made, and the
tap's other calls end with it.

The question is a document of Home Assistant's own, never a layer on the screen: nothing of the screen is on the
glass meanwhile, and only the question's own keys, whose names are random and new each time, are heard. It goes out not
retained, so a panel that reconnects shows its screen, and it lives in this object alone: no store, no event, no entity.
A restart forgets it.

What Home Assistant cannot see acts without a question, unless the person marked the device (`CONF_ASK`): a script, an
automation, a scene, a button or a switch may open a door by a command, an event or a template that names no device.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterable, Iterator
import contextlib
from contextvars import ContextVar
from dataclasses import dataclass, field
import json
import logging
import re
import secrets
from typing import TYPE_CHECKING, Any
from weakref import WeakKeyDictionary

from homeassistant.const import (
    ATTR_AREA_ID,
    ATTR_DEVICE_CLASS,
    ATTR_DEVICE_ID,
    ATTR_ENTITY_ID,
    ATTR_FLOOR_ID,
    ATTR_LABEL_ID,
    ENTITY_MATCH_ALL,
)
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    area_registry as ar,
    entity_registry as er,
    floor_registry as fr,
    label_registry as lr,
    target as targets,
)
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.template import Template
from homeassistant.helpers.translation import async_get_translations
from jinja2 import Environment, TemplateError, nodes

from . import compatible, icons, messages, wake as screen_wake
from .const import CONF_ASK, DN_DOC, DOMAIN
from .display import Display
from .values import literal

if TYPE_CHECKING:
    from .panel import DisplayPanel

_LOGGER = logging.getLogger(__name__)

ASK_FOR = 20.0  # s a question waits for its answer
ARMED_AFTER = 0.8  # s a new question takes no yes: the second tap of a double tap is no answer
# s after a touch sent from afar in which no press counts: a stroke held from afar lifts by itself after 30 s
# (the firmware's ctrl_stroke.c HELD_IDLE_MS), and the press it ends in may be the answer.
REMOTE_FOR = 40.0
SETTLE = 0.3  # s after a yes in which word of a touch from afar still withdraws it
DOC_ID = "ha.ask"

ALWAYS = frozenset({"alarm_control_panel", "lock", "valve"})
# What asks beside these while one session's call is judged (trying.py: a siren, where a design is only tried).
ALSO: ContextVar[frozenset[str]] = ContextVar("lumilang_also_asks", default=frozenset())
# The covers that open no way in. Any other kind asks, and so does a cover that states none.
QUIET_COVERS = frozenset({"awning", "blind", "curtain", "damper", "shade", "shutter"})

# Beside the devices: the actions that ask each time because they reach the whole home or Home Assistant itself, where a
# design is only tried (trying.py). By domain, by a word in the service's name, and by a target wider than devices.
SYSTEM = frozenset(
    {"backup", "hassio", "homeassistant", "pyscript", "python_script", "recorder", "shell_command", "update"}
)
SYSTEM_BUT = frozenset(f"homeassistant.{name}" for name in ("turn_on", "turn_off", "toggle", "update_entity"))
SYSTEM_WORDS = re.compile(r"(?:^|_)(?:delete|purge|reboot|reload|remove|restart|shutdown|factory_reset)(?:_|$)")
SYSTEM_KEYS = frozenset({"restart", "update"})  # the device classes of a button that does the same to a device

# In a template: what names everything, or a room's, a label's, a device's or an integration's entities in one go.
MANY = re.compile(
    r"\ball\b|\b(?:area|floor|label|device|integration)_(?:entities|devices|areas)\b|\bstates\s*[.|[]|\bexpand\s*\(",
    re.I,
)

# --- which devices ask -----------------------------------------------------------------------------------------------


def _marked(hass: HomeAssistant) -> set[str]:
    """The entities a person marked "ask every time" (kept by registry id where there is one, so a rename keeps it)."""
    from .ai import SETTINGS  # here: ai -> ... -> panel imports this module

    if (settings := hass.data.get(SETTINGS)) is None:
        return set()
    registry = er.async_get(hass)
    return {er.async_resolve_entity_id(registry, i) or i for i in settings.data.get(CONF_ASK) or []}


def marks(hass: HomeAssistant, entity_ids: Iterable[str]) -> list[str]:
    """`entity_ids` as `CONF_ASK` keeps them."""
    registry = er.async_get(hass)
    return sorted({entry.id if (entry := registry.async_get(e)) else e for e in entity_ids})


def marked(hass: HomeAssistant) -> list[str]:
    return sorted(_marked(hass))


@contextlib.contextmanager
def beside(kinds: frozenset[str]) -> Iterator[None]:
    """These kinds ask too, in what is judged inside."""
    token = ALSO.set(kinds)
    try:
        yield
    finally:
        ALSO.reset(token)


def asks(hass: HomeAssistant, entity_id: str) -> bool:
    """Whether using this one entity asks. A mark only adds; calling a garage door a blind takes nothing away."""
    domain = entity_id.partition(".")[0]
    if domain in ALWAYS or domain in ALSO.get() or entity_id in _marked(hass):
        return True
    if domain != "cover":
        return False
    entry, state = er.async_get(hass).async_get(entity_id), hass.states.get(entity_id)
    kinds = {entry.device_class, entry.original_device_class} if entry else set()
    kinds |= {state.attributes.get(ATTR_DEVICE_CLASS)} if state else set()
    kinds = {str(kind) for kind in kinds if kind}
    return not kinds or not kinds <= QUIET_COVERS


def guarded(hass: HomeAssistant, spec: Any) -> list[str]:  # @req HA-103
    """What a spec from a file can do to a security device, for the person to read before it is imported: every device
    it names, puts on it as a room's tile, or reaches by a step (a place or `all` resolved), an alarm whose keys it
    switches on, and a step whose target Home Assistant cannot read now."""
    from .spec import AREA_THIS, area_entities  # spec -> ... -> panel imports this module

    found: set[str] = set()

    def device(entity_id: str) -> None:
        if entity_id.startswith("siren.") or touched(hass, entity_id):
            found.add(entity_id)

    def step(value: dict[str, Any]) -> None:
        call = value.get("action") or value.get("service") or value.get("service_template") or value.get("call")
        target = value.get("target")
        data = {}
        for key in ("data", "data_template"):
            data.update(value[key] if isinstance(value.get(key), dict) else {})
        clean = {k: v for k, v in value.items() if k not in (*NESTED, "data", "data_template")} | {"data": data}
        if isinstance(call, str):
            clean["action"] = call
        seen: set[str] = set()
        found.update(_settled(_reached(hass, clean, seen), seen))
        if not isinstance(call, str):
            return
        parts = [p for p in (value, target, data) if isinstance(p, dict)]
        aims = [p.get(k) for p in parts for k in (ATTR_ENTITY_ID, *_PLACES) if p.get(k)]
        aims += [target] if isinstance(target, str) else []
        for entity_id in aimed(hass, call, target, data):
            device(entity_id)
        domain = call.partition(".")[0].lower()
        unread = "{" in call or any("{" in text for one in aims for text in _texts(one))
        if unread or (domain in (*ALWAYS, "siren", "cover") and not _ENTITY.search(json.dumps(aims, default=str))):
            found.add(call)

    def walk(value: Any) -> None:
        if isinstance(value, str):
            for entity_id in _ENTITY.findall(value.lower()):
                device(entity_id)
        elif isinstance(value, list):
            for inner in value:
                walk(inner)
        elif isinstance(value, dict):
            if value.get("write") is True:  # an alarm panel's keys  @req HA-74
                found.add(str(value.get("entity") or "alarm_control_panel"))
            if {"action", "service", "service_template", "call", "scene", ATTR_DEVICE_ID} & set(value):
                step(value)
            for key, inner in value.items():
                walk(key)
                if not (key in ("action", "service", "service_template", "call") and isinstance(inner, str)):
                    walk(inner)  # a service's name is no device: step() judges it

    walk(spec)
    if isinstance(spec, dict) and isinstance(room := spec.get("area"), str):  # its tiles are the room's devices
        rooms = [a.id for a in ar.async_get(hass).async_list_areas()] if room == AREA_THIS else [room]
        for area_id in rooms:
            for entity_id in area_entities(hass, area_id):
                device(entity_id)
    return sorted(found)


def touched(hass: HomeAssistant, entity_id: str) -> set[str]:
    """The entities that ask which using `entity_id` reaches, as far as Home Assistant can see: itself, a group's or a
    scene's members, what a script's or an automation's actions name, for a button its own device's, and for a helper
    what the automations that listen to it reach; itself where that cannot be read."""
    seen: set[str] = set()
    return _settled(_touched(hass, entity_id, seen), seen)


# A helper: it does nothing itself, and is there to be listened to.
HELPERS = frozenset(
    {
        "counter",
        "input_boolean",
        "input_button",
        "input_datetime",
        "input_number",
        "input_select",
        "input_text",
        "timer",
    }
)
UNREAD = "?"  # among what is reached: a step whose device is known only once it runs


def _settled(found: set[str], seen: set[str]) -> set[str]:
    """`found`, with the helpers on the way in place of what could not be read: those ask themselves."""
    if UNREAD not in found:
        return found
    return found - {UNREAD} | {e for e in seen if e.partition(".")[0] in HELPERS}


def _touched(hass: HomeAssistant, entity_id: str, seen: set[str]) -> set[str]:
    """`seen` is one for the whole question: each entity is followed once, whatever ring they stand in."""
    if entity_id in seen:
        return set()
    seen.add(entity_id)
    domain, state = entity_id.partition(".")[0], hass.states.get(entity_id)
    found = {entity_id} if asks(hass, entity_id) else set()  # and what it reaches: a question names all of it
    members = state.attributes.get(ATTR_ENTITY_ID) if state else None
    for member in members if isinstance(members, (list, tuple, set)) else ():
        found |= _touched(hass, str(member), seen)
    if domain in ("automation", "script"):
        steps = _sequence(hass, domain, entity_id)
        found |= _reached(hass, steps, seen) if steps else {UNREAD}
    elif domain in HELPERS:
        for listener in _listeners(hass, entity_id):
            found |= _touched(hass, listener, seen)
    elif domain == "button":
        registry = er.async_get(hass)
        if (entry := registry.async_get(entity_id)) and entry.device_id:
            on_device = er.async_entries_for_device(registry, entry.device_id)
            found |= {e.entity_id for e in on_device if asks(hass, e.entity_id)}
    return found


def _sequence(hass: HomeAssistant, domain: str, entity_id: str) -> Any:
    """The actions of a script or an automation as Home Assistant runs them, a blueprint's filled in."""
    get = getattr(hass.data.get(domain), "get_entity", None)
    entity = get(entity_id) if get else None
    script = getattr(entity, "script", None) or getattr(entity, "action_script", None)
    return getattr(script, "sequence", None) or []


NESTED = ("sequence", "then", "else", "default", "choose", "repeat", "parallel")


# The actions that may reach a device that asks when their target is a template, beside the kinds a person marked.
FAR = frozenset({"", "automation", "button", "cover", "homeassistant", "scene", "script", *ALWAYS, *HELPERS})


def _far(hass: HomeAssistant, domain: str) -> bool:
    """Whether a service of `domain` may act on something that asks."""
    if domain in FAR or domain in ALSO.get() or domain in {e.partition(".")[0] for e in _marked(hass)}:
        return True
    entries = er.async_get(hass).entities.values()  # an integration's own service, on a lock of its own
    return any(entry.platform == domain and asks(hass, entry.entity_id) for entry in entries)


def _unread(hass: HomeAssistant, action: Any, target: Any, given: list[Any], data: dict[str, Any]) -> bool:
    """Whether a step may act on something that asks which only shows once it runs. Each templated part is judged by
    itself: what stands beside it says nothing of it."""
    aims = [part.get(key) for part in (target, data) if isinstance(part, dict) for key in (ATTR_ENTITY_ID, *_PLACES)]
    aims = [one for aim in aims for one in (aim if isinstance(aim, (list, tuple, set)) else [aim]) if one]
    written = [one for one in (target, *given, *aims) if isinstance(one, Template)]
    if (kinds := _kinds(action)) is None:
        return True  # any action, a script's too
    if not any(_far(hass, kind) for kind in kinds):
        return False
    if isinstance(action, Template) and ("script" in kinds or all(isinstance(one, Template) for one in aims)):
        return True  # a script by its own name, or an action with no device written out to judge it by
    return not all(map(_names_its_own, written))


def _kinds(action: Any) -> set[str] | None:
    """The domains an action may be of; None where a template leaves that open."""
    if not isinstance(action, Template):
        return {str(action).partition(".")[0].lower()}
    head = action.template.partition("{")[0].strip()  # "light.turn_{{ x }}" is a light's, whatever it comes to
    names = _results(action.template) if "." not in head else {head}
    return None if names is None else {n.strip().partition(".")[0].lower() for n in names if n.strip()}


def _names_its_own(value: Template) -> bool:
    """Whether every result a templated target can give is written out in it, where `named` finds each."""
    results, said = _results(value.template), set(_ENTITY.findall(value.template))
    return results is not None and all(
        part.strip() in said for one in results if one.strip() for part in one.split(",")
    )


def _results(template: str) -> set[str] | None:
    """Every text a template can come to, where each is written out in it and only chosen from; else None. What it is
    chosen by does not count."""
    try:
        return _bodies(Environment(autoescape=False).parse(template).body)  # it is read, never rendered
    except (TemplateError, RecursionError):
        return None


def _bodies(body: list[nodes.Node]) -> set[str] | None:
    out = {""}
    for node in body:
        if isinstance(node, nodes.Output):
            parts = [_choices(one) for one in node.nodes]
        elif isinstance(node, nodes.If):
            parts = [_either([_bodies(one) for one in (node.body, *(e.body for e in node.elif_), node.else_)])]
        else:
            return None
        for part in parts:
            if part is None or len(out) * len(part) > 64:
                return None
            out = {a + b for a in out for b in part}
    return out


def _choices(node: nodes.Node) -> set[str] | None:
    if isinstance(node, nodes.TemplateData):
        return {node.data}
    if isinstance(node, nodes.Const):
        return {str(node.value)}
    if isinstance(node, nodes.CondExpr):
        return _either([_choices(node.expr1), _choices(node.expr2) if node.expr2 else {""}])
    if isinstance(node, (nodes.List, nodes.Tuple)):
        return _either([_choices(one) for one in node.items])
    return None


def _either(ways: list[set[str] | None]) -> set[str] | None:
    return None if any(way is None for way in ways) else set().union(*(way for way in ways if way))


def _reached(hass: HomeAssistant, step: Any, seen: set[str]) -> set[str]:
    """What the steps of a stored sequence touch, whichever branch runs; what they only read (a condition) is none."""
    if isinstance(step, (list, tuple)):
        return set().union(*(_reached(hass, one, seen) for one in step))
    if not isinstance(step, dict) or step.get("enabled") is False:
        return set()
    found: set[str] = set()
    if action := step.get("action") or step.get("service") or step.get("service_template"):
        given = [step.get("data"), step.get("data_template")]
        data = {k: v for one in given if isinstance(one, dict) for k, v in one.items()}
        if ATTR_ENTITY_ID in step:
            data = {**data, ATTR_ENTITY_ID: step[ATTR_ENTITY_ID]}
        target, kinds = step.get("target") or {}, _kinds(action)
        # Of a templated action the kind is enough to find what it is aimed at, a room or everything included.
        names = [f"{kind}.any" for kind in sorted(kinds or {""})] if isinstance(action, Template) else [str(action)]
        for name in names:
            for reached in called(hass, name, target, data, seen).values():
                found |= reached
        if _unread(hass, action, target, given, data):
            found.add(UNREAD)
    elif "scene" in step:
        found |= _touched(hass, str(step["scene"]), seen)
    elif ATTR_DEVICE_ID in step and "condition" not in step and "trigger" not in step:  # a device action
        registry = er.async_get(hass)
        if entity_id := er.async_resolve_entity_id(registry, str(step.get(ATTR_ENTITY_ID) or "")):
            found |= _touched(hass, entity_id, seen)
        else:
            on_device = er.async_entries_for_device(registry, str(step[ATTR_DEVICE_ID]))
            found |= {e.entity_id for e in on_device if asks(hass, e.entity_id)}
    for key in NESTED:
        found |= _reached(hass, step.get(key), seen)
    return found


# --- what a helper sets off ------------------------------------------------------------------------------------------

_FUNCTIONS = r"(?:states|state_attr|is_state|is_state_attr|has_value|state_translated|state_attr_translated)"
_ID = r"[a-z_][a-z0-9_]*\.[a-z0-9_]+"
# In a template, the forms that say which entity or kind they are about.
_OF_ONE = re.compile(rf"\b(?:{_FUNCTIONS}\s*\(\s*(['\"]){_ID}\1\s*(?=[,)])|expand\s*\(\s*(['\"]){_ID}\2\s*\))", re.I)
_BY_DOT = re.compile(r"\bstates\s*\.\s*([a-z_][a-z0-9_]*)(?:\s*\.\s*([a-z0-9_]+))?", re.I)
_BY_KEY = re.compile(
    r"\bstates\s*\[\s*(?:'([a-z0-9_]+)(?:\.([a-z0-9_]+))?'|\"([a-z0-9_]+)(?:\.([a-z0-9_]+))?\")\s*\]", re.I
)
_TESTED = re.compile(r"(?:\||\bis(?:\s+not)?)\s*$")  # a filter or a test: it is about what stands before it
# Whatever else reads states, or brings in text that may.
_READS = re.compile(
    rf"\b(?:{_FUNCTIONS}|expand|closest|distance|\w+_(?:entities|devices|areas))\b"
    r"|\{%[-+]?\s*(?:from|import|include|extends)\b",
    re.I,
)
_ANY_STATE = frozenset({"state_changed", "state_reported", "call_service"})  # the events that any entity's use fires


@dataclass
class _Ears:
    """What an automation or a waiting script listens to: entities (and registry ids), kinds, places, or anything."""

    names: set[str] = field(default_factory=set)
    kinds: set[str] = field(default_factory=set)
    places: list[dict[str, Any]] = field(default_factory=list)
    any: bool = False


_EARS: WeakKeyDictionary[Any, _Ears] = WeakKeyDictionary()  # a changed automation is a new object


def _listeners(hass: HomeAssistant, helper: str) -> list[str]:
    """The automations a change of `helper` may start, and the scripts and automations that may wait for it."""
    entry = er.async_get(hass).async_get(helper)
    names = {helper, entry.id} if entry else {helper}
    groups = {
        state.entity_id: set(map(str, members))
        for state in hass.states.async_all(("binary_sensor", "group", "sensor"))
        if isinstance(members := state.attributes.get(ATTR_ENTITY_ID), (list, tuple, set))
    }
    while more := {group for group, members in groups.items() if group not in names and names & members}:
        names |= more
    kinds = {name.partition(".")[0] for name in names}
    found = []
    for kind in ("automation", "script"):
        for entity in list(getattr(hass.data.get(kind), "entities", ())):
            if (ears := _EARS.get(entity)) is None:
                ears = _EARS[entity] = _heard(entity, kind)
            if ears.any or kinds & ears.kinds or names & ears.names or _placed(hass, ears.places, helper):
                found.append(entity.entity_id)
    return found


def _placed(hass: HomeAssistant, places: list[dict[str, Any]], helper: str) -> bool:
    """Whether a trigger's room, floor, label or device holds the helper."""
    for place in places:
        inside = targets.async_extract_referenced_entity_ids(hass, targets.TargetSelection(place))
        if helper in inside.referenced | inside.indirectly_referenced:
            return True
    return False


def _heard(entity: Any, kind: str) -> _Ears:
    ears = _Ears()
    script = getattr(entity, "action_script", None) or getattr(entity, "script", None)
    if script is None:  # it could not be loaded: whatever its file names
        _listen(ears, getattr(entity, "raw_config", None))
        return ears
    if kind == "automation":
        triggers = getattr(entity, "_trigger_config", None)  # as Home Assistant runs them, a blueprint's filled in
        _listen(ears, triggers if triggers is not None else getattr(entity, "raw_config", None))
    _waits(ears, getattr(script, "sequence", None))
    return ears


def _waits(ears: _Ears, step: Any) -> None:
    """What a sequence stops for and goes on with."""
    if isinstance(step, (list, tuple)):
        for one in step:
            _waits(ears, one)
    elif isinstance(step, dict) and step.get("enabled") is not False:
        _listen(ears, step.get("wait_for_trigger"))
        if wait := step.get("wait_template"):
            _listen(ears, {"trigger": "template", "value_template": wait})
        if isinstance(loop := step.get("repeat"), dict):
            _listen(ears, [loop.get("while"), loop.get("until")], True)
        for key in NESTED:
            _waits(ears, step.get(key))


def _listen(ears: _Ears, value: Any, template: bool = False) -> None:
    """Add what one trigger, or a part of it, is about. More than it says is no harm; less is."""
    if isinstance(value, (list, tuple, set)):
        for one in value:
            _listen(ears, one, template)
    elif isinstance(value, dict):
        if value.get("enabled") is False:
            return
        kind = value.get("platform") or value.get("trigger")
        if kind == "event":
            events = value.get("event_type")
            events = events if isinstance(events, (list, tuple, set)) else [events]
            kinds = [one.template if isinstance(one, Template) else str(one) for one in events]  # a plain name too
            about = _Ears()
            _listen(about, value.get("event_data"))
            if not about.names:  # of no one entity: of any whose use or state fires it
                ears.any |= any("{" in one or one in _ANY_STATE for one in kinds)
                ears.kinds |= {"timer"} if any(one.startswith("timer.") for one in kinds) else set()
        place = {k: _texts(value[k]) for k in _PLACES if value.get(k)}
        if place and kind != "device":
            ears.places.append(place)
        for key, inner in value.items():
            if not (kind and key in ("alias", "id")):  # a trigger's own name
                _listen(ears, inner, template or kind == "template")
    elif isinstance(value, (str, Template)):
        text = value.template if isinstance(value, Template) else value
        ears.names.update(_ENTITY.findall(text.lower()))
        if re.fullmatch(r"[0-9a-f]{32}", text):  # an entity by its registry id
            ears.names.add(text)
        if template:
            _read_states(ears, text)


def _read_states(ears: _Ears, text: str) -> None:
    """What a template's states are of. The forms that say it are taken out; one that is left may read anything."""

    def kind(match: re.Match[str]) -> str:
        domain, name = [*(part for part in match.groups() if part), None][:2]
        if name:
            ears.names.add(f"{domain}.{name}".lower())
        else:
            ears.kinds.add(domain.lower())
        return " "

    def one(match: re.Match[str]) -> str:  # its id is among the names already
        return match[0] if _TESTED.search(match.string[: match.start()]) else " "

    left = _BY_DOT.sub(kind, _BY_KEY.sub(kind, _OF_ONE.sub(one, text)))
    ears.any |= _READS.search(left) is not None


_ENTITY = re.compile(r"(?<![\w.])[a-z_][a-z0-9_]*\.[a-z0-9_]+(?![\w.(])")
_PLACES = (ATTR_DEVICE_ID, ATTR_AREA_ID, ATTR_FLOOR_ID, ATTR_LABEL_ID)


def named(hass: HomeAssistant, value: Any, aims: bool = False) -> list[str]:
    """The entities a call's data names: under `entity_id` (`aims`) anywhere in the text, a template's included; under
    any other key where the value, or a key, is one entity's id and nothing else (a script's field, a scene's list)."""
    if isinstance(value, dict):
        out = []
        for key, inner in value.items():
            out += named(hass, key) + named(hass, inner, aims or key == ATTR_ENTITY_ID)
        return out
    if isinstance(value, (list, tuple, set)):
        return [e for inner in value for e in named(hass, inner, aims)]
    if not isinstance(value, (str, Template)):
        return []
    registry = er.async_get(hass)
    if isinstance(value, Template):
        found = _ENTITY.findall(value.template) if aims else []
    elif aims:
        found = _ENTITY.findall(value.lower()) or [er.async_resolve_entity_id(registry, value.strip()) or ""]
        return [e for e in found if e]
    else:  # as Home Assistant reads an id: in any case, several with commas between them
        parts = [part.strip().lower() for part in value.split(",")]
        found = parts if all(map(_ENTITY.fullmatch, parts)) else [er.async_resolve_entity_id(registry, value) or ""]
    return [e for e in found if e and (hass.states.get(e) or registry.async_get(e))]


def serves(hass: HomeAssistant, domain: str, entity_id: str) -> bool:
    """Whether a `domain` service aimed at a room or a device acts on this entity in it."""
    entry = er.async_get(hass).async_get(entity_id)
    return domain in ("homeassistant", entity_id.partition(".")[0], entry.platform if entry else None)


def aimed(hass: HomeAssistant, service: str, target: Any, data: Any) -> list[str]:
    """Every entity a call of `service` names or aims at, whatever form it is written in."""
    domain, _, name = service.lower().partition(".")
    target, data = target if isinstance(target, (dict, Template)) else {}, data if isinstance(data, dict) else {}
    ids = [*named(hass, target, isinstance(target, Template)), *named(hass, data)]
    parts = [part for part in (target, data) if isinstance(part, dict)]
    if any(ENTITY_MATCH_ALL in map(str.lower, _texts(part.get(ATTR_ENTITY_ID))) for part in parts):
        ids += [e for e in hass.states.async_entity_ids() if serves(hass, domain, e)]
    places = {key: found for key in _PLACES if (found := [t for part in parts for t in _texts(part.get(key))])}
    if places:
        selected = targets.async_extract_referenced_entity_ids(hass, targets.TargetSelection(places))
        inside = selected.referenced | selected.indirectly_referenced
        ids += [e for e in sorted(inside) if serves(hass, domain, e)]
    if domain == "script" and name not in ("turn_on", "turn_off", "toggle", "reload"):  # a script's own service
        ids.insert(0, er.async_get(hass).async_get_entity_id("script", "script", name) or f"script.{name}")
    return list(dict.fromkeys(ids))


def called(
    hass: HomeAssistant, service: str, target: Any, data: Any, seen: set[str] | None = None
) -> dict[str, set[str]]:
    """What calling `service` touches: each entity it names or aims at, with the ones that ask it reaches ({}: none).
    `seen`: it is a step of something that is followed (`_touched`)."""
    if service.lower().partition(".")[0] == DOMAIN:
        return {}  # its own services act on panels; the entities in one are what a screen shows
    ids = aimed(hass, service, target, data)
    return {e: got for e in ids if (got := touched(hass, e) if seen is None else _touched(hass, e, seen))}


def wide(
    hass: HomeAssistant, service: str, target: Any, data: Any, seen: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """What of this call reaches more than devices named one by one: its `services`, and `where` (`all`, or an area, a
    floor or a label by id). Read through the scripts and automations it runs. {}: nothing."""
    service = service.lower()
    domain, _, name = service.partition(".")
    if domain == DOMAIN:
        return {}
    parts = [part for part in (target, data) if isinstance(part, dict)]
    where = [ENTITY_MATCH_ALL] if any(_is_all(part.get(ATTR_ENTITY_ID)) for part in parts) else []
    if domain == "script" and _holds_all(data):  # handed to a script, which may use it as a target
        where.append(ENTITY_MATCH_ALL)
    for key in _PLACES[1:]:
        for part in parts:
            where += _texts(part.get(key)) + ["?"] * _written(part.get(key))
    where += ["?"] * (_written(target) or _written(data))
    system = (domain in SYSTEM and service not in SYSTEM_BUT) or not domain or SYSTEM_WORDS.search(name)
    services = [service] if system or where else []
    if name != "turn_off" and (name != "stop" or domain == "script"):  # those run nothing, but for a script named so
        for entity_id in aimed(hass, service, target, data):
            if domain in ("button", "input_button") and _system_key(hass, entity_id):
                services.append(service)
            found = _wide_inside(hass, entity_id, name, seen)
            services += found.get("services", [])
            where += found.get("where", [])
    return {"services": list(dict.fromkeys(services)), "where": list(dict.fromkeys(where))} if services else {}


def _written(value: Any) -> bool:
    """Whether any of it is a template: what it comes to is known only once it runs."""
    if isinstance(value, (list, tuple, set)):
        return any(map(_written, value))
    return isinstance(value, Template)


def _is_all(value: Any) -> bool:
    if isinstance(value, Template):
        return MANY.search(value.template) is not None
    if isinstance(value, (list, tuple, set)):
        return any(map(_is_all, value))
    return isinstance(value, str) and ENTITY_MATCH_ALL in (part.strip().lower() for part in value.split(","))


def _holds_all(value: Any) -> bool:
    return any(map(_holds_all, value.values())) if isinstance(value, dict) else _is_all(value)


def _system_key(hass: HomeAssistant, entity_id: str) -> bool:
    state = hass.states.get(entity_id)
    kind = state.attributes.get("device_class") if state else None
    return kind in SYSTEM_KEYS or SYSTEM_WORDS.search(entity_id.partition(".")[2]) is not None


def _wide_inside(hass: HomeAssistant, entity_id: str, name: str, seen: frozenset[str]) -> dict[str, Any]:
    """The same of what runs once `entity_id` is used: a script, an automation that is triggered, a group's members."""
    if entity_id in seen:
        return {}
    seen |= {entity_id}
    domain, state = entity_id.partition(".")[0], hass.states.get(entity_id)
    out: dict[str, list[str]] = {"services": [], "where": []}
    if domain == "script" or (domain == "automation" and name == "trigger"):
        found = _wide_steps(hass, _sequence(hass, domain, entity_id), seen)
    else:
        members = state.attributes.get(ATTR_ENTITY_ID) if state and domain != "scene" else None
        found = [
            _wide_inside(hass, str(m), name, seen) for m in (members if isinstance(members, (list, tuple, set)) else ())
        ]
    for one in found:
        out["services"] += one.get("services", [])
        out["where"] += one.get("where", [])
    return out if out["services"] else {}


def _wide_steps(hass: HomeAssistant, step: Any, seen: frozenset[str]) -> list[dict[str, Any]]:
    if isinstance(step, (list, tuple)):
        return [found for one in step for found in _wide_steps(hass, one, seen)]
    if not isinstance(step, dict) or step.get("enabled") is False:
        return []
    out = []
    if action := step.get("action") or step.get("service") or step.get("service_template"):
        data = step.get("data") or {}
        if isinstance(data, dict):
            data = {**data, **(step.get("data_template") or {})}
        if ATTR_ENTITY_ID in step and isinstance(data, dict):
            data = {**data, ATTR_ENTITY_ID: step[ATTR_ENTITY_ID]}
        # A templated name is known up to its first brace: "light.{{ … }}" is a light's, "{{ … }}" may be any.
        name = action.template.partition("{")[0].strip() if isinstance(action, Template) else str(action)
        out.append(wide(hass, name, step.get("target") or {}, data, seen))
    for key in NESTED:
        out += _wide_steps(hass, step.get(key), seen)
    return [one for one in out if one]


def _texts(value: Any) -> list[str]:
    values = value if isinstance(value, (list, tuple, set)) else [value]
    return [v for v in values if isinstance(v, str)]


# --- while a design is tried out --------------------------------------------------------------------------------------


def opening(hass: HomeAssistant, entity_id: str, service: str, data: dict[str, Any]) -> str | None:
    """`open`, `unlock` or `disarm` where this call does that to this entity as it is now; None for anything else."""
    service, state = service.lower(), hass.states.get(entity_id)
    if (word := word_of(service)) in ("open", "unlock", "disarm"):
        return word
    shut = entity_id.partition(".")[0] in ("cover", "valve") and state is not None and state.state == "closed"
    name = service.partition(".")[2]
    if shut and (name in ("toggle", "turn_on") or (name in _POSITIONS and not _shuts(data))):
        return "open"
    return None


def reach(hass: HomeAssistant, service: str, target: Any, data: dict[str, Any]) -> list[Any]:
    """What a yes is to: the devices the call touches, and which of them it opens. A toggle on an open door closes it,
    on one that was shut meanwhile it opens it."""
    before = called(hass, service, target, data)
    return [before, {e: opening(hass, e, service, data) for e in set().union(*before.values())}]


_POSITIONS = ("set_cover_position", "set_valve_position")


def _shuts(data: Any) -> bool:
    """Whether the position is the closed one; one known only at the tap (a slider's) may never reach it."""
    try:
        return float(data.get("position")) <= 0
    except (AttributeError, TypeError, ValueError):
        return False


# --- the question ----------------------------------------------------------------------------------------------------

# What is about to happen, on the key that lets it: strings.json's `config_panel.text.ask_<word>`. A service with no
# word of its own is named above the keys, as Home Assistant names it.
WORDS = {
    **dict.fromkeys(("cover.open_cover", "valve.open_valve", "lock.open"), "open"),
    **dict.fromkeys(("cover.close_cover", "valve.close_valve"), "close"),
    **dict.fromkeys(("cover.stop_cover", "valve.stop_valve"), "stop"),
    "lock.lock": "lock",
    "lock.unlock": "unlock",
    "alarm_control_panel.alarm_disarm": "disarm",
    **dict.fromkeys(("script.turn_on", "automation.trigger"), "run"),
    "scene.turn_on": "activate",
    **dict.fromkeys(("button.press", "input_button.press"), "press"),
}
TURNS = {"turn_on": "turn_on", "turn_off": "turn_off"}  # any other domain's
FULL_MM = 45  # a glass narrower than this stacks the two keys
SMALL_MM = 42  # and one lower than this has no room for the line over the name
EDGE_MM = 3  # nothing to read or press nearer a straight edge than this
WIDEST_MM = 100  # the keys of a large glass stay within one hand's reach


@dataclass(frozen=True)
class Words:
    """What a question says, in Home Assistant's language."""

    name: str  # the device, as Home Assistant calls it
    detail: str = ""  # what else there is to know: the action where the key does not say it, what a script reaches
    yes: str = ""  # the key that lets it; empty: a notice, with the way out alone
    no: str = ""
    head: str = ""


def document(words: Words, glass: Display, token: str) -> dict[str, Any]:
    """The question for `glass`. It binds nothing and names no key, so no state the panel holds can show in it."""
    width, height = glass.mm
    rounded = glass.shape == "round"
    stacked = rounded or width < FULL_MM
    tight = rounded and width < FULL_MM
    room = min(width - 2 * EDGE_MM, WIDEST_MM)

    def wide(share: float) -> str:  # of a round glass a row further from the middle gets less
        return f"{width * share if rounded else room:.1f}mm"

    def text(value: str, font: str, color: str, lines: int, share: float) -> dict[str, Any]:
        style = {"font": font, "color": color, "text-align": "center", "max-lines": lines}
        shown = literal(icons.face(value) or value)
        return {"type": "label", "style": style, "width": wide(share), "text-overflow": "ellipsis", "text": shown}

    def key(value: str, answer: str, fill: str, ink: str, share: float) -> dict[str, Any]:
        style = {"background-color": fill, "color": ink, "border-radius": "2mm", "height": "6.6mm" if tight else "10mm"}
        shape = {"width": wide(share)} if stacked or not words.yes else {"grow": 1}
        tap = {"tap": {"emit": f"ask.{token}.{answer}"}}
        return {"type": "button", "id": answer, "style": style, **shape, "text": literal(value), "on": tap}

    kids = []
    if words.head and not rounded and height >= SMALL_MM:
        kids.append(text(words.head, "body", "muted", 1, 0.6))
    kids.append(text(words.name, "body" if tight else "title", "fg", 1 if tight and words.detail else 2, 0.5))
    if words.detail:
        lines = 5 if not words.yes else 2 if tight else 3
        kids.append(text(words.detail, "body", "fg", lines, 0.7))
    yes = [key(words.yes, "yes", "accent", "on-accent", 0.72)] if words.yes else []
    no = key(words.no, "no", "surface-3", "fg", 0.5)
    # Stacked, the key that lets it is the upper one, where the round glass is widest.
    kids += [*yes, no] if stacked else [{"type": "row", "width": wide(1), "gap": "3mm", "children": [no, *yes]}]
    root = {
        "type": "col",
        "width": "fill",
        "height": "fill",
        "justify": "center",
        "align": "center",
        "gap": "0.4mm" if tight else "1.5mm" if rounded else "2mm" if stacked else "3mm",
        "style": {"background-color": "bg"},
        "children": kids,
    }
    return {"lumilang": 1, "id": DOC_ID, "root": root}


def word_of(service: str) -> str | None:
    """The word (`ask_<word>`) for what `service` does; None where it has none of its own."""
    service = service.lower()
    domain, _, name = service.partition(".")
    if domain == "script" and name == "turn_off":
        return "stop"
    return WORDS.get(service) or TURNS.get(name) or ("run" if domain == "script" else None)


async def async_service_name(hass: HomeAssistant, service: str) -> str:
    """What Home Assistant calls a service that has no word of its own here."""
    domain, _, name = service.partition(".")
    texts = await async_get_translations(hass, hass.config.language, "services", {domain})
    return texts.get(f"component.{domain}.services.{name}.name", service)


async def async_wide_words(hass: HomeAssistant, found: dict[str, Any]) -> dict[str, Any]:
    """`wide`'s answer in the person's words: the actions (`what`), and where they reach."""
    names = []
    for service in found["services"][:3]:
        try:
            async with asyncio.timeout(1):
                names.append(await async_service_name(hass, service) if service else "?")
        except TimeoutError:
            names.append(service)
    places = [*ar.async_get(hass).async_list_areas(), *fr.async_get(hass).async_list_floors()]
    called_ = {getattr(p, "id", None) or getattr(p, "floor_id", ""): p.name for p in places}
    called_ |= {label.label_id: label.name for label in lr.async_get(hass).async_list_labels()}
    where = [w for w in found["where"] if w not in (ENTITY_MATCH_ALL, "?")]
    return {
        "what": ", ".join(names),
        "wide": {"all": ENTITY_MATCH_ALL in found["where"], "where": [called_.get(w, w) for w in where]},
    }


async def async_words(
    hass: HomeAssistant, entity_id: str, service: str, data: dict[str, Any], reached: set[str]
) -> Words:
    """What to ask before `service` runs on `entity_id`, which reaches the entities that ask in `reached`."""
    service = service.lower()
    name = service.partition(".")[2]
    word = word_of(service)
    said, position = [], data.get("position")
    if word is None and name in ("set_cover_position", "set_valve_position") and isinstance(position, int | float):
        said.append(await messages.async_text(hass, "ask_position", n=round(position)))
    elif word is None:
        said.append(await async_service_name(hass, service))
    if others := sorted(_name(hass, e) for e in reached - {entity_id}):
        said.append(await messages.async_text(hass, "ask_reaches", names=", ".join(others)))
    return Words(
        _name(hass, entity_id),
        " · ".join(said),
        await messages.async_text(hass, f"ask_{word or 'confirm'}"),
        await messages.async_text(hass, "ask_cancel"),
        await messages.async_text(hass, "ask_head"),
    )


def _name(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    return state.name if state else entity_id


class Unconfirmed(messages.TranslatedError):
    """A call a tap makes that nobody confirmed on the panel."""


# --- asking it -------------------------------------------------------------------------------------------------------


class _Services:
    """Home Assistant's services, each call checked first."""

    def __init__(self, hass: HomeAssistant, check: Any) -> None:
        self._hass, self._check = hass, check

    def __getattr__(self, name: str) -> Any:
        return getattr(self._hass.services, name)

    async def async_call(
        self,
        domain: str,
        service: str,
        service_data: dict[str, Any] | None = None,
        blocking: bool = False,
        context: Context | None = None,
        target: dict[str, Any] | None = None,
        return_response: bool = False,
    ) -> Any:
        await self._check(f"{domain}.{service}", service_data or {}, target or {}, context)
        return await self._hass.services.async_call(
            domain, service, service_data, blocking, context, target, return_response
        )

    def call(self, *args: Any, **kwargs: Any) -> Any:
        return asyncio.run_coroutine_threadsafe(self.async_call(*args, **kwargs), self._hass.loop).result()


class _Hass:
    """Home Assistant to a tap's script, but for its services (`_Services`)."""

    def __init__(self, hass: HomeAssistant, check: Any) -> None:
        self._real = hass
        self.services = _Services(hass, check)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._real, name)


# A touch sent from afar, as the panel's control channel carries it (the firmware's panel/CONTROL.md): the line that
# asks for it, quiet and tagged ones too, and what the panel says of it. The panel's parser is loose, and this is as
# loose: a tag ends at the first space whatever is in it, a number needs no space before it, UP is any word it begins.
_STROKE = re.compile(
    r"^\s*(?:#[^ ]*\s+)?!?(?:(?:TAP|DOWN|MOVE|SWIPE)(?![A-Za-z_])|UP)"
    r"|^\s*@@(?:TAPEND|SWIPEEND|SWIPEHOLD|ERR stroke|OK (?:TAP|DOWN|MOVE|UP|SWIPE)\b)",
    re.MULTILINE,
)


_WHY = {"ask_remote": "it was operated from afar", "ask_outside": "it is not known to be in the home"}  # for the log


@dataclass
class Question:
    token: str
    since: float
    answer: asyncio.Future[bool]
    notice: bool = False  # no key lets anything: a screen someone asks for may take its place


class Asks:
    """One panel's questions, one at a time, in memory only."""

    def __init__(self, hass: HomeAssistant, panel: DisplayPanel) -> None:
        self._real, self._panel = hass, panel
        self.hass: Any = _Hass(hass, self.async_check)  # what a tap's scripts run with
        self._turn = asyncio.Lock()
        self._open: Question | None = None
        self._refused: set[str] = set()  # the taps (their contexts) a question of which got no yes, until they end
        self._remote_at: float | None = None  # loop time of the last touch sent from afar

    @property
    def up(self) -> bool:
        return self._open is not None

    async def async_check(
        self, service: str, data: dict[str, Any], target: dict[str, Any], context: Context | None
    ) -> None:
        """Let a tap's call through, once every device it touches that asks has its yes; else raise."""
        tap = context.id if context else ""
        if tap in self._refused:
            raise Unconfirmed("not_confirmed", service=service)
        before = reach(self._real, service, target, data)
        yes = True
        for entity_id, reached in before[0].items():
            yes = yes and await self._async_ask(entity_id, service, data, reached, tap)
        if yes and reach(self._real, service, target, data) != before:
            _LOGGER.warning("%s: %s is not run: what it does changed meanwhile", self._panel.panel_id, service)
            yes = False
        if not yes:
            if tap:  # a call without a context is a tap of its own: its no stops no other
                self._refused.add(tap)
            raise Unconfirmed("not_confirmed", service=service)

    @callback
    def forget(self, context: Context) -> None:
        """The tap's actions have ended."""
        self._refused.discard(context.id)

    async def _async_ask(self, entity_id: str, service: str, data: dict[str, Any], reached: set[str], tap: str) -> bool:
        panel = self._panel
        async with self._turn:
            if tap in self._refused:  # another branch of the same tap got a no meanwhile
                return False
            if panel.preview is not None or not panel.display.touch:
                _LOGGER.warning("%s: %s is not run: the panel cannot be asked now", panel.panel_id, service)
                return False
            why = await self._async_blocked()
            if why:
                _LOGGER.warning("%s: %s is not run: %s", panel.panel_id, service, _WHY[why])
                said = await messages.async_text(self._real, why)
                close = await messages.async_text(self._real, "ask_close")
                words = Words(_name(self._real, entity_id), said, "", close)
            else:
                words = await async_words(self._real, entity_id, service, data, reached)
            resume = panel.async_pause_wait(tap)
            if not await self._async_put(words) or why:
                return False
            await asyncio.sleep(SETTLE)
            if why := await self._async_blocked():
                _LOGGER.warning("%s: %s is not run: %s", panel.panel_id, service, _WHY[why])
                return False
            resume()
            return True

    async def async_notice(self, key: str) -> None:
        """Say on the panel why a tap did nothing (`<key>_head`, `<key>`), with the way out alone (HA-144)."""
        async with self._turn:
            panel = self._panel
            if panel.preview is not None or not panel.display.touch:
                return
            head, said, close = [await messages.async_text(self._real, k) for k in (f"{key}_head", key, "ask_close")]
            await self._async_put(Words(head, said, "", close))

    async def _async_blocked(self) -> str | None:
        """Why no press on the panel can be taken for a finger in the home now (a text's key), or None."""
        if self._touched_from_afar():
            return "ask_remote"
        if not await self._panel.transport.async_in_home(self._panel.panel_id):
            return "ask_outside"
        return None

    def _touched_from_afar(self) -> bool:
        return self._remote_at is not None and self._real.loop.time() - self._remote_at < REMOTE_FOR

    async def _async_put(self, words: Words) -> bool:
        """The question on the glass until it is answered or its time is up, then the panel's own screen again."""
        panel, loop = self._panel, self._real.loop
        if panel.preview is not None:  # the editor took the glass while the words were looked up
            return False
        if compatible.outdated(panel.data.announce):  # it would not read the question: nothing is allowed by silence
            return False
        question = self._open = Question(secrets.token_hex(8), loop.time(), loop.create_future(), not words.yes)
        cancel = async_call_later(self._real, ASK_FOR, callback(lambda _now: self.end()))
        try:
            shown = json.dumps(document(words, panel.display, question.token), separators=(",", ":"))
            if panel.design_too_large(shown):  # a question too long for the link is never shown: it asks nothing
                return False
            await panel.transport.async_publish(panel.topic(DN_DOC), shown, retain=False)
            screen_wake.async_light(self._real, panel, int(ASK_FOR))  # lit while it can be answered (HA-283)
            return await question.answer
        finally:  # Home Assistant's stop ends here too: it cancels every script that runs
            cancel()
            if self._open is question:
                self._open = None
            with contextlib.suppress(HomeAssistantError):  # the broker is gone: it sends again what is retained
                await panel.async_restore_glass()

    @callback
    def end(self, answer: bool = False) -> None:
        """The question is over: answered, out of time, or its glass is wanted for something else. It counts once."""
        question, self._open = self._open, None
        if question is not None and not question.answer.done():
            question.answer.set_result(answer)

    @callback
    def end_notice(self) -> None:
        if self._open is not None and self._open.notice:
            self.end()

    @callback
    def heard(self, emit: dict[str, Any]) -> None:
        """An emit while a question is up: its two keys answer it, and nothing else on the panel runs."""
        question, verb = self._open, emit.get("v")
        if question is None or emit.get("doc") != DOC_ID:
            return
        if verb == f"ask.{question.token}.no":
            self.end()
        elif verb == f"ask.{question.token}.yes" and self._real.loop.time() - question.since >= ARMED_AFTER:
            self.end(True)

    @callback
    def control_line(self, payload: str, retained: bool) -> None:
        """A line on the panel's control channel, either way: a touch sent from afar ends the question."""
        if retained or not _STROKE.search(payload):
            return
        self._remote_at = self._real.loop.time()
        if self.up:
            _LOGGER.warning("%s: a touch sent from afar ended the question on the panel", self._panel.panel_id)
            self.end()
