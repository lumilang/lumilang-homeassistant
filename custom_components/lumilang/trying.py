"""Try it in the editor: a design's taps on the person's real devices, once they said so.  @req HA-34

A session names what a tap would run and runs nothing (websocket.TrySession) until the page says that this person
allowed it (`acts`). Then a press goes the way a dashboard card's does (card.py): each call is checked as it is made,
against the person's own rights in Home Assistant and for what opens the home, which asks at every use. Here a siren
asks too. Nothing but a tap the page brings (`designs/try_emit`) starts an action: opening, drawing or a changed value
never does.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.components.script import entities_in_script
from homeassistant.const import ATTR_ENTITY_ID, STATE_UNAVAILABLE
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import asking, messages
from .card import ActingSession, CardAsks
from .const import DOMAIN
from .websocket import SESSION, TRIES, TrySession

SIREN = frozenset({"siren"})
WHY_MAX = 300  # characters of a failure's reason


# What ends a movement or a noise a press began: it still goes out after the person chose to look only, for that device.
STOPS = {"cover.stop_cover", "cover.stop_cover_tilt", "valve.stop_valve"}
WINDS_DOWN = {
    "homeassistant.turn_off",
    "fan.turn_off",
    "light.turn_off",
    "switch.turn_off",
    "input_boolean.turn_off",
    "humidifier.turn_off",
    "climate.turn_off",
    "media_player.turn_off",
    "media_player.media_stop",
    "vacuum.stop",
    "lawn_mower.pause",
}
SHUTS = {"siren.turn_off", "valve.close_valve", "lock.lock"}  # the same for a device that asks and got its yes
SKIPS_MOST = 100  # calls an ended press may still try: one that repeats until a device answers would never end
TRYING: HassKey[set[EditorTry]] = HassKey(f"{DOMAIN}_trying")  # with a press not over yet, closed ones too


def _reached(hass: HomeAssistant, ids: Iterable[str]) -> set[str]:
    """These entities and what they stand for: a group's and a scene's members, what a script names."""
    found, todo = set(), list(ids)
    while todo:
        if (one := todo.pop()) in found:
            continue
        found.add(one)
        members = state.attributes.get(ATTR_ENTITY_ID) if (state := hass.states.get(one)) else None
        todo += [members] if isinstance(members, str) else members or []
        if one.startswith("script."):
            todo += entities_in_script(hass, one)
    return found


def _single(hass: HomeAssistant, ids: Iterable[str]) -> set[str]:
    """Those that stand for nothing but themselves."""
    return {e for e in ids if _reached(hass, [e]) == {e}}


class _Skipped(Exception):
    """A call of a press the person ended by looking only: left out, so that a stop after it is still reached."""


class _Services(asking._Services):
    async def async_call(self, *args: Any, **kwargs: Any) -> Any:
        try:
            return await super().async_call(*args, **kwargs)
        except _Skipped:
            await asyncio.sleep(0)
            return {} if kwargs.get("return_response") else None


class TryAsks(CardAsks):
    """A card's checks, and: nothing once the person chose to look only, and a device that is away is said."""

    def __init__(self, hass: HomeAssistant, card: Any) -> None:
        super().__init__(hass, card)
        self._session: EditorTry = card
        self.hass.services = _Services(hass, self.async_check)
        self.sent: dict[str, list[str]] = {}  # tap -> the names of the devices its calls went to
        self.away: dict[str, list[str]] = {}  # tap -> those that could not be reached
        self._moved: dict[str, set[str]] = {}  # tap -> the entities its calls went to
        self._taps: set[str] = set()  # not over yet
        self._ended: dict[str, int] = {}  # tap the person ended by looking only, for good -> the calls it left out

    @property
    def running(self) -> bool:
        return bool(self._taps)

    @callback
    def begun(self, context: Context) -> None:
        self._taps.add(context.id)

    @callback
    def end_all(self) -> None:
        for tap in self._taps:
            self._ended.setdefault(tap, 0)
        self.end()

    def _over(self, tap: str) -> bool:
        return tap in self._ended or not self._session.acts or super()._over(tap)

    def _may_fire(self, what: str, context: Context | None) -> bool:
        tap = context.id if context else ""
        if tap in self._refused or tap in self._ended or not self._session.acts:
            return False
        return super()._may_fire(what, context)

    def _winds_down(self, tap: str, service: str, ids: list[str], data: dict[str, Any], target: dict[str, Any]) -> bool:
        """Whether this call only ends what the same press began, on devices the person may control. One that asks needs
        this very press's yes. A stop of any other cover moves nothing, so it always goes."""
        if not ids or not all(map(self._session.may_control, ids)):
            return False
        if service not in STOPS | WINDS_DOWN | SHUTS:
            return False
        asked = set().union(*asking.reach(self._real, service, target, data)[0].values())
        if not asked <= self._said_yes.get(tap, set()):
            return False
        began = _reached(self._real, self._moved.get(tap, set())) | asked
        return service in STOPS or _reached(self._real, ids) - set(ids) | _single(self._real, ids) <= began

    async def async_check(
        self, service: str, data: dict[str, Any], target: dict[str, Any], context: Context | None
    ) -> None:
        tap, service = context.id if context else "", service.lower()
        also = asking.ALSO.set(SIREN)
        try:
            ids = asking.aimed(self._real, service, target, data)
            if tap in self._ended:
                self._skip_unless(self._winds_down(tap, service, ids, data, target), tap, service)
                return
            if not self._session.acts:
                raise self._no(tap, service)
            away = [e for e in ids if (st := self._real.states.get(e)) is None or st.state == STATE_UNAVAILABLE]
            if ids and away == ids and all(map(self._session.may_control, ids)):
                self._session.say("unavailable", name=self._session.name_of(ids[0]))
                raise self._no(tap, service)
            try:
                if (found := asking.wide(self._real, service, target, data)) and all(
                    map(self._session.may_control, ids)
                ):
                    await self._ask_wide(found, service, target, data, tap)
                await super().async_check(service, data, target, context)
            except asking.Unconfirmed:
                if tap not in self._ended:
                    raise
                self._refused.discard(tap)
            if tap in self._ended:  # while it was asked
                self._skip_unless(False, tap, service)
        finally:
            asking.ALSO.reset(also)
        name = self._session.name_of
        self._moved.setdefault(tap, set()).update(ids)
        self.sent.setdefault(tap, []).extend(name(e) for e in ids if e not in away)
        self.away.setdefault(tap, []).extend(map(name, away))

    async def _ask_wide(
        self, found: dict[str, Any], service: str, target: dict[str, Any], data: dict[str, Any], tap: str
    ) -> None:
        """One question for what reaches the whole home or Home Assistant itself; what guards the home asks after it."""
        more = await asking.async_wide_words(self._real, found) | {"opens": None}
        reached = set().union(*asking.called(self._real, service, target, data).values())
        if not await self._async_ask("", service, data, reached, tap, more):
            raise self._no(tap, service)
        if asking.wide(self._real, service, target, data) != found:
            self._session.say("changed_meanwhile", name=more["what"])
            raise self._no(tap, service)

    def _skip_unless(self, goes: bool, tap: str, service: str) -> None:
        if goes:
            return
        self._ended[tap] += 1
        if self._ended[tap] > SKIPS_MOST:
            raise self._no(tap, service)
        raise _Skipped

    @callback
    def silent(self, context: Context) -> bool:
        """Whether the press has nothing to say at its end: refused, or ended by the person."""
        return context.id in self._refused or context.id in self._ended

    @callback
    def forget(self, context: Context) -> None:
        super().forget(context)
        self._taps.discard(context.id)
        for kept in (self.sent, self.away, self._moved, self._ended):
            kept.pop(context.id, None)


class EditorTry(ActingSession):
    """A design tried in the editor by one person."""

    asks_as = TryAsks
    asks: TryAsks
    who = "try"

    def __init__(
        self,
        hass: HomeAssistant,
        connection: websocket_api.ActiveConnection,
        msg: dict[str, Any],
        spec: dict[str, Any],
        ref: Any,
        area_id: str | None,
        send: Callable[[str, str], None],
        send_error: Callable[[str], None],
        send_note: Callable[[list[str]], None],
    ) -> None:
        super().__init__(hass, spec, ref, area_id, send, connection.context(msg), send_error, send_note)
        self.connection, self.msg_id = connection, msg["id"]
        self._acts_for(connection.user)
        self.acts: bool = msg["acts"]

    @callback
    def _end_presses(self) -> None:
        """Every press of this person that still runs ends, those of a page they left or a design drawn anew too."""
        for one in list(self.hass.data[TRYING]):
            if one.user.id == self.user.id:
                one.setpoints.stop()
                one.asks.end_all()

    @callback
    def _event(self, event: dict[str, Any]) -> None:
        if not self.closed:
            self.connection.send_message(websocket_api.event_message(self.msg_id, event))

    @callback
    def allow(self, acts: bool) -> None:
        """The person's choice. Back to looking only: a question that stands and a held press end with it."""
        self.acts = acts
        if not acts:
            self._halt()
            self._end_presses()

    @callback
    def ask(self, question: dict[str, Any]) -> None:
        """As an assistant's version asks (assist.py): the same question on the page."""
        self._event(
            {
                "ask": {
                    "token": question["id"],
                    "device": question["name"],
                    "action": question["what"] or question["service"],
                    "also": question["also"],
                    "opens": question["opens"],
                    **({"wide": question["wide"]} if "wide" in question else {}),
                }
            }
        )

    def _act(self, verb: str, script: Any, variables: dict[str, Any]) -> None:
        if self.acts:
            super()._act(verb, script, variables)
            return
        TrySession._act(self, verb, script, variables)
        self.hass.loop.call_soon(self._true_again, None)  # a slider the finger moved goes back to its device

    @callback
    def begun(self, context: Context) -> None:
        self.asks.begun(context)
        self.hass.data[TRYING].add(self)

    async def _run(self, script: Any, variables: dict[str, Any]) -> None:
        try:
            await super()._run(script, variables)
        finally:
            if not self.asks.running:
                self.hass.data[TRYING].discard(self)

    @callback
    def done(self, context: Context) -> None:
        """Say what went out; a tap that called nothing (a locked lock asks on the glass first) says nothing."""
        if (names := self.asks.sent.get(context.id)) is not None and not self.asks.silent(context):
            away = self.asks.away.get(context.id, [])
            self._event({"ran": {"devices": list(dict.fromkeys(names)), "away": list(dict.fromkeys(away))}})

    @callback
    def failed(self, err: Exception, context: Context) -> None:
        if not self.asks.silent(context):
            self.say("press_failed", why=str(err)[:WHY_MAX] or type(err).__name__)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/try_act",
        vol.Required("session"): SESSION,
        vol.Exclusive("on", "what"): bool,
        vol.Exclusive("confirm", "what"): vol.All(str, vol.Length(max=64)),
        vol.Exclusive("decline", "what"): vol.All(str, vol.Length(max=64)),
    }
)
@websocket_api.require_admin
@callback
def ws_try_act(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Whether taps on this connection's Try it act, or the yes or no to what one of them asked."""
    session = hass.data[TRIES].get((id(connection), msg["session"]))
    if not isinstance(session, EditorTry):
        messages.send_error(
            connection, msg["id"], websocket_api.ERR_NOT_FOUND, "no_try_session", session=msg["session"]
        )
        return
    if "on" in msg:
        session.allow(msg["on"])
    elif "confirm" in msg:
        session.confirm(msg["confirm"])
    elif "decline" in msg:
        session.asks.answered(msg["decline"], False)
    connection.send_result(msg["id"])


@callback
def async_setup(hass: HomeAssistant) -> None:
    hass.data[TRYING] = set()
    websocket_api.async_register_command(hass, ws_try_act)
