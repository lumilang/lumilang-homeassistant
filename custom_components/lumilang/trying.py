"""Try it in the editor: a design's taps on the person's real devices, once they said so.  @req HA-34

A session names what a tap would run and runs nothing (websocket.TrySession) until the page says that this person
allowed it (`acts`). Then a press goes the way a dashboard card's does (card.py): each call is checked as it is made,
against the person's own rights in Home Assistant and for what opens the home, which asks at every use. Here a siren
asks too. Nothing but a tap the page brings (`designs/try_emit`) starts an action: opening, drawing or a changed value
never does.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Context, HomeAssistant, callback
import voluptuous as vol

from . import asking, messages
from .card import HALTS, ActingSession, CardAsks
from .const import DOMAIN
from .websocket import SESSION, TRIES, TrySession

SIREN = frozenset({"siren"})
WHY_MAX = 300  # characters of a failure's reason


class TryAsks(CardAsks):
    """A card's checks, and: nothing once the person chose to look only, and a device that is away is said."""

    def __init__(self, hass: HomeAssistant, card: Any) -> None:
        super().__init__(hass, card)
        self._session: EditorTry = card
        self.sent: dict[str, list[str]] = {}  # tap -> the names of the devices its calls went to

    async def async_check(
        self, service: str, data: dict[str, Any], target: dict[str, Any], context: Context | None
    ) -> None:
        tap, name = context.id if context else "", service.lower().partition(".")[2]
        if not self._session.acts and not (name in HALTS and self._said_yes.get(tap)):
            raise self._no(tap, service)
        ids = asking.aimed(self._real, service, target, data)
        away = [e for e in ids if (st := self._real.states.get(e)) is None or st.state == STATE_UNAVAILABLE]
        if ids and away == ids and all(map(self._session.may_control, ids)):
            self._session.say("unavailable", name=self._session.name_of(ids[0]))
            raise self._no(tap, service)
        also = asking.ALSO.set(SIREN)
        try:
            await super().async_check(service, data, target, context)
        finally:
            asking.ALSO.reset(also)
        self.sent.setdefault(tap, []).extend(map(self._session.name_of, ids))

    @callback
    def refused(self, context: Context) -> bool:
        return context.id in self._refused

    @callback
    def forget(self, context: Context) -> None:
        super().forget(context)
        self.sent.pop(context.id, None)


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
    def _event(self, event: dict[str, Any]) -> None:
        if not self.closed:
            self.connection.send_message(websocket_api.event_message(self.msg_id, event))

    @callback
    def allow(self, acts: bool) -> None:
        """The person's choice. Back to looking only: a question that stands and a held press end with it."""
        self.acts = acts
        if not acts:
            self._halt()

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
    def done(self, context: Context) -> None:
        """Say what went out; a tap that called nothing (a locked lock asks on the glass first) says nothing."""
        if (names := self.asks.sent.get(context.id)) is not None and not self.asks.refused(context):
            self._event({"ran": {"devices": list(dict.fromkeys(names))}})

    @callback
    def failed(self, err: Exception) -> None:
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
    websocket_api.async_register_command(hass, ws_try_act)
