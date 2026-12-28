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
from collections.abc import Callable, Iterable
import contextlib
from dataclasses import dataclass
import json
import logging
import re
import secrets
from typing import TYPE_CHECKING, Any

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
from homeassistant.helpers import entity_registry as er, target as targets
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.template import Template
from homeassistant.helpers.translation import async_get_translations

from . import icons, messages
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
# The covers that open no way in. Any other kind asks, and so does a cover that states none.
QUIET_COVERS = frozenset({"awning", "blind", "curtain", "damper", "shade", "shutter"})

# --- which devices ask -----------------------------------------------------------------------------------------------

Test = Callable[[HomeAssistant, str], bool]  # which devices a walk looks for; `asks` unless said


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


def asks(hass: HomeAssistant, entity_id: str) -> bool:
    """Whether using this one entity asks. A mark only adds; calling a garage door a blind takes nothing away."""
    domain = entity_id.partition(".")[0]
    if domain in ALWAYS or entity_id in _marked(hass):
        return True
    if domain != "cover":
        return False
    entry, state = er.async_get(hass).async_get(entity_id), hass.states.get(entity_id)
    kinds = {entry.device_class, entry.original_device_class} if entry else set()
    kinds |= {state.attributes.get(ATTR_DEVICE_CLASS)} if state else set()
    kinds = {str(kind) for kind in kinds if kind}
    return not kinds or not kinds <= QUIET_COVERS


def touched(
    hass: HomeAssistant, entity_id: str, seen: frozenset[str] = frozenset(), ask: Test | None = None
) -> set[str]:
    """The entities that ask which using `entity_id` reaches, as far as Home Assistant can see: itself, a group's or a
    scene's members, what a script's or an automation's actions name, and for a button its own device's."""
    if entity_id in seen:
        return set()
    ask = ask or asks
    if ask(hass, entity_id):
        return {entity_id}
    seen |= {entity_id}
    domain, state = entity_id.partition(".")[0], hass.states.get(entity_id)
    found: set[str] = set()
    members = state.attributes.get(ATTR_ENTITY_ID) if state else None
    for member in members if isinstance(members, (list, tuple, set)) else ():
        found |= touched(hass, str(member), seen, ask)
    if domain in ("automation", "script"):
        found |= reached_by(hass, _sequence(hass, domain, entity_id), seen, ask)
    elif domain == "button":
        registry = er.async_get(hass)
        if (entry := registry.async_get(entity_id)) and entry.device_id:
            on_device = er.async_entries_for_device(registry, entry.device_id)
            found |= {e.entity_id for e in on_device if ask(hass, e.entity_id)}
    return found


def _sequence(hass: HomeAssistant, domain: str, entity_id: str) -> Any:
    """The actions of a script or an automation as Home Assistant runs them, a blueprint's filled in."""
    get = getattr(hass.data.get(domain), "get_entity", None)
    entity = get(entity_id) if get else None
    script = getattr(entity, "script", None) or getattr(entity, "action_script", None)
    return getattr(script, "sequence", None) or []


NESTED = ("sequence", "then", "else", "default", "choose", "repeat", "parallel")


def reached_by(hass: HomeAssistant, step: Any, seen: frozenset[str] = frozenset(), ask: Test | None = None) -> set[str]:
    """What the steps of a stored sequence touch, whichever branch runs; what they only read (a condition) is none."""
    ask = ask or asks
    if isinstance(step, (list, tuple)):
        return set().union(*(reached_by(hass, one, seen, ask) for one in step))
    if not isinstance(step, dict) or step.get("enabled") is False:
        return set()
    found: set[str] = set()
    if action := step.get("action") or step.get("service") or step.get("service_template"):
        data = {**(step.get("data") or {}), **(step.get("data_template") or {})}
        if ATTR_ENTITY_ID in step:
            data = {**data, ATTR_ENTITY_ID: step[ATTR_ENTITY_ID]}
        name = "" if isinstance(action, Template) else str(action)
        for reached in called(hass, name, step.get("target") or {}, data, seen, ask).values():
            found |= reached
    elif "scene" in step:
        found |= touched(hass, str(step["scene"]), seen, ask)
    elif ATTR_DEVICE_ID in step and "condition" not in step and "trigger" not in step:  # a device action
        registry = er.async_get(hass)
        if entity_id := er.async_resolve_entity_id(registry, str(step.get(ATTR_ENTITY_ID) or "")):
            found |= touched(hass, entity_id, seen, ask)
        else:
            on_device = er.async_entries_for_device(registry, str(step[ATTR_DEVICE_ID]))
            found |= {e.entity_id for e in on_device if ask(hass, e.entity_id)}
    for key in NESTED:
        found |= reached_by(hass, step.get(key), seen, ask)
    return found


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


def _serves(hass: HomeAssistant, domain: str, entity_id: str) -> bool:
    """Whether a `domain` service aimed at a room or a device acts on this entity in it."""
    entry = er.async_get(hass).async_get(entity_id)
    return domain in ("homeassistant", entity_id.partition(".")[0], entry.platform if entry else None)


def called(
    hass: HomeAssistant,
    service: str,
    target: Any,
    data: Any,
    seen: frozenset[str] = frozenset(),
    ask: Test | None = None,
) -> dict[str, set[str]]:
    """What calling `service` touches: each entity it names or aims at, with the ones that ask it reaches ({}: none)."""
    domain, _, name = service.lower().partition(".")
    if domain == DOMAIN:
        return {}  # its own services act on panels; the entities in one are what a screen shows
    target, data = target if isinstance(target, (dict, Template)) else {}, data if isinstance(data, dict) else {}
    ids = [*named(hass, target, isinstance(target, Template)), *named(hass, data)]
    aimed = [part for part in (target, data) if isinstance(part, dict)]
    if any(ENTITY_MATCH_ALL in map(str.lower, _texts(part.get(ATTR_ENTITY_ID))) for part in aimed):
        ids += [e for e in hass.states.async_entity_ids() if _serves(hass, domain, e)]
    places = {key: found for key in _PLACES if (found := [t for part in aimed for t in _texts(part.get(key))])}
    if places:
        selected = targets.async_extract_referenced_entity_ids(hass, targets.TargetSelection(places))
        inside = selected.referenced | selected.indirectly_referenced
        ids += [e for e in sorted(inside) if _serves(hass, domain, e)]
    if domain == "script" and name not in ("turn_on", "turn_off", "toggle", "reload"):  # a script's own service
        ids.insert(0, er.async_get(hass).async_get_entity_id("script", "script", name) or f"script.{name}")
    return {e: reached for e in dict.fromkeys(ids) if (reached := touched(hass, e, seen, ask))}


def _texts(value: Any) -> list[str]:
    values = value if isinstance(value, (list, tuple, set)) else [value]
    return [v for v in values if isinstance(v, str)]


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


async def async_words(
    hass: HomeAssistant, entity_id: str, service: str, data: dict[str, Any], reached: set[str]
) -> Words:
    """What to ask before `service` runs on `entity_id`, which reaches the entities that ask in `reached`."""
    service = service.lower()
    domain, _, name = service.partition(".")
    word = WORDS.get(service) or TURNS.get(name)
    if domain == "script" and word is None:
        word = "run"  # a script's own service
    elif domain == "script" and name == "turn_off":
        word = "stop"
    said, position = [], data.get("position")
    if word is None and name in ("set_cover_position", "set_valve_position") and isinstance(position, int | float):
        said.append(await messages.async_text(hass, "ask_position", n=round(position)))
    elif word is None:
        key = f"component.{domain}.services.{name}.name"
        said.append((await async_get_translations(hass, hass.config.language, "services", {domain})).get(key, service))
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


class NotAllowed(Unconfirmed):
    """A call of an assistant's screen to a critical device the person never allowed for it."""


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
class _Question:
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
        self._open: _Question | None = None
        self._refused: set[str] = set()  # the taps (their contexts) a question of which got no yes, until they end
        self._remote_at: float | None = None  # loop time of the last touch sent from afar

    @property
    def up(self) -> bool:
        return self._open is not None

    def guarded(self, ask: Test, allowed: frozenset[str]) -> Any:
        """Home Assistant to the taps of a screen an assistant drew (HA-147): a call that reaches a device `ask` marks
        and the person did not allow for this screen is not made at all; one they allowed still asks as any other."""

        async def check(service: str, data: dict[str, Any], target: dict[str, Any], context: Context | None) -> None:
            found = called(self._real, service, target, data, ask=ask)
            if set().union(*found.values()) - allowed:
                raise NotAllowed("not_confirmed", service=service)
            await self.async_check(service, data, target, context)

        return _Hass(self._real, check)

    async def async_check(
        self, service: str, data: dict[str, Any], target: dict[str, Any], context: Context | None
    ) -> None:
        """Let a tap's call through, once every device it touches that asks has its yes; else raise."""
        tap = context.id if context else ""
        if tap in self._refused:
            raise Unconfirmed("not_confirmed", service=service)
        for entity_id, reached in called(self._real, service, target, data).items():
            if not await self._async_ask(entity_id, service, data, reached, tap):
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
        question = self._open = _Question(secrets.token_hex(8), loop.time(), loop.create_future(), not words.yes)
        cancel = async_call_later(self._real, ASK_FOR, callback(lambda _now: self.end()))
        try:
            shown = json.dumps(document(words, panel.display, question.token), separators=(",", ":"))
            await panel.transport.async_publish(panel.topic(DN_DOC), shown, retain=False)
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
