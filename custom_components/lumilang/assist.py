"""An assistant's renders in the editor (HA-81): list, open, delete, Try it and Preview on a panel from an entry.

TrySession and PreviewSession take a design and compile it. An entry is a finished LumiLang document, so these two
override only the compile: the document goes out as it is; every key it binds that names an entity of this house shows
that entity's value as it changes (bindings.implied), and only a key that names none shows the sample value the cloud
sent, if any. Try it says which keys are live and which are not linked, and which controls act and why the others do
not (`status`); a tap of a control that names a device runs it as the signed-in person, through Home Assistant's own
service call and their permissions, and one that reaches what opens the home asks first by the panel's own rules
(asking.py; R73, R74), saying that it is real (HA-174). The assistant itself never runs anything. A preview on a panel
still only names a tap. Try it wears the theme the cloud drew the entry in (the home's look); on an e-paper board the
light theme a paper panel boots with. Nothing here writes a screen file or a design.
"""

from __future__ import annotations

from collections.abc import Callable
import json
import secrets
from typing import Any

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.components import websocket_api
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
import voluptuous as vol

from . import (
    asking,
    assistant_document,
    catalog,
    compatible,
    controls,
    display as displays,
    drawn_for,
    messages,
    picture_sources,
    screen_read,
    stamps,
    theme as looks,
    wake as screen_wake,
)
from .assist_history import HISTORY, listed
from .bindings import BindingSet, implied, numeric_keys, parse_bindings
from .const import DOMAIN
from .designs import board_display, board_ref
from .lumilang import LumiLangError, parse_document, state_keys
from .preview import PREVIEWS, PreviewSession, _panel, in_use
from .spec import PAGE_VERBS
from .studio import STUDIO
from .transport import read_message
from .trying import SIREN
from .websocket import BOARD, SESSION, SYSTEM_PREFIX, TRIES, TrySession
from .write_out import async_write_out, press_as_tap

T = f"{DOMAIN}/assist"


class _Document:
    """The one override both sessions share: send the entry's document instead of compiling a design."""

    document: dict[str, Any]
    entry_state: dict[str, Any]
    screen_ref: dict[str, Any] | None = None
    held: frozenset[str] = frozenset()

    async def async_show(self, page: int = 0, design_page: int | None = None) -> None:
        async with self._writing:
            document = press_as_tap(await async_write_out(self.hass, self.document))
        if self.closed:
            return
        display = board_display(board_ref(self.ref))
        self.stamped = stamps.STATE_STAMP_CAP in display.caps
        self._stop_screen()
        self.page, self.pages, self.local, self.starts = 0, 1, False, [0]
        self._actions = {}
        # Every key that names an entity of this house shows its value now (R73: the home's screen, not the assistant's
        # sample); a sample value stands only for a key that names none. A camera's picture is live too.
        try:
            keys = state_keys(document)
        except (AttributeError, TypeError):  # a document the cloud drew but this Home Assistant cannot read
            keys = set()
        source = await screen_read.source(self.hass, self.screen_ref)  # the edited screen's own
        held = source["bindings"]
        follows = {**controls.shown_by(self.hass, document), **implied(self.hass, keys, numeric_keys(document))}
        follows |= {k: b for k, b in held.items() if k in keys}
        live = parse_bindings(self.hass, follows)
        self._bindings = BindingSet(self.hass, live, self._bound_changed, (display.w, display.h), document=document)
        self.state = {**source["state"], **self.entry_state, **self._bindings.async_start()}
        self.written, self.live_keys = document, {b.key for b in live}
        self.own_state: set[str] = set(source["state"])  # the edited screen's own fixed values: linked, not missing
        self.held = frozenset(source["actions"])  # the edited design's own actions: they go with it when it is kept
        self._emits = {e.verb: e for e in _emits_of(document)}
        drawn = getattr(self, "entry_theme", None)
        self._put(looks.message(None, "light") if display.paper else drawn, document)


def _emits_of(document: dict[str, Any]) -> list[controls.Emit]:
    try:
        return controls.emits(document)
    except (AttributeError, TypeError):
        return []


class DocumentTry(_Document, TrySession):
    """Try it on an entry: live values; a control that names a device acts as the person, once they said that taps may
    (`acts`, as in the editor's Try it, trying.py); until then it only names what it would run.
    @req HA-34 HA-81 HA-144"""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: dict[str, Any],
        ref: Any,
        send: Callable[[str, str], None],
        tell: Callable[[dict[str, Any]], None] = lambda _event: None,
        acts: bool = False,
        **kw: Any,
    ) -> None:
        super().__init__(hass, {}, ref, None, send, **kw)
        self.document, self.entry_state = entry["document"], entry.get("state") or {}
        self.entry_theme, self.screen_ref = entry.get("theme"), entry.get("screen")
        self.acts = acts
        self._tell = tell  # an event for the page: `status`, `ran`, `dead`, `ask`
        self._asked: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}  # token -> the call and what was asked

    @callback
    def allow(self, acts: bool) -> None:
        """The person's choice; back to looking only, a question that stands ends with it."""
        self.acts = acts
        if not acts:
            self._asked = {}

    async def async_show(self, page: int = 0, design_page: int | None = None) -> None:
        await super().async_show(page, design_page)
        self._asked = {}  # a question asked on another page no longer stands
        if not self.closed:
            self._tell({"status": await self._status()})

    async def _status(self) -> dict[str, Any]:
        """What the page says beside the glass (R74): the keys shown live, those linked to nothing (with or without a
        sample), and each control with whether a tap acts, asks first, or why it does nothing."""
        keys = catalog.device_keys(self.written)
        unbound = sorted(k for k in keys if k not in self.live_keys and k not in self.own_state)
        with asking.beside(SIREN):
            out = await self._controls()
        kept = sorted(v for v in self._emits if v in self.held)
        return {
            "live": sorted(self.live_keys),
            "unbound": [{"key": k, "sample": k in self.entry_state} for k in unbound],
            "controls": out,
            "kept": kept,
        }

    async def _controls(self) -> list[dict[str, Any]]:
        """Each control: whether a tap acts, asks first, or why it does nothing."""
        out = []
        for verb, e in sorted(self._emits.items()):
            # A kept design's own action runs once it is kept: it is not a control that does nothing.
            if verb in PAGE_VERBS or verb in self.held:
                continue
            row: dict[str, Any] = {"verb": verb}
            if not verb.strip():
                row["why"] = (
                    "A tap here names no action, so it does nothing. Ask the assistant to give it a device's control."
                )
                out.append(row)
                continue
            try:
                call = controls.step(self.hass, e.name, 0 if e.valued else None)
            except controls.NoControl as err:
                row["why"] = str(err)
            else:
                entity_id = call["target"]["entity_id"]
                st = self.hass.states.get(entity_id)
                row["device"] = st.name if st else entity_id
                if why := await self._may_not(entity_id):
                    row["why"] = why
                elif asking.touched(self.hass, entity_id) or self._wide(call):
                    row["asks"] = True
            out.append(row)
        return out

    async def _may_not(self, entity_id: str) -> str | None:
        """Why the signed-in person may not control this entity, else None (Home Assistant's own permissions)."""
        user = await self.hass.auth.async_get_user(self.context.user_id) if self.context.user_id else None
        if user is None:
            return "no signed-in person"
        if not user.permissions.check_entity(entity_id, POLICY_CONTROL):
            return f"{entity_id}: you may not control it in Home Assistant"
        return None

    async def _async_emit(self, payload: str) -> None:
        """Page verbs as on a panel; a control that names a device runs (or asks first); any other tap says why it
        does nothing."""
        emit = read_message(payload)
        verb = emit.get("v") if isinstance(emit, dict) else None
        e = self._emits.get(verb) if isinstance(verb, str) else None
        if e is None or verb in PAGE_VERBS:
            if isinstance(verb, str) and verb not in PAGE_VERBS and not verb.startswith(SYSTEM_PREFIX):
                self._dead(verb, f"{verb}: nothing in Home Assistant answers this control")
            await super()._async_emit(payload)
            return
        if verb in self.held:
            self._dead(verb, f"{verb}: an action of the design itself; it runs on the panel once this version is kept")
            return
        try:
            call = controls.step(self.hass, e.name, emit.get("value"))
        except controls.NoControl as err:
            self._dead(verb, str(err))
            return
        entity_id = call["target"]["entity_id"]
        if why := await self._may_not(entity_id):
            self._dead(verb, why)
            return
        if not self.acts:
            self._later({"would_run": [f"{call['action']} · {self._name(entity_id)}"]})
            return
        question = await self._question(call)
        if not self.acts or self.closed:  # the person went back to looking while the names were read
            return
        if question:
            token = secrets.token_hex(8)
            self._asked = {token: (call, question)}  # only the newest question stands
            self.hass.loop.call_later(asking.ASK_FOR, self._asked.pop, token, None)
            self._later({"ask": {"token": token, "verb": verb, **question}})
            return
        # After try_emit's answer, as a panel's tap does not wait for its action.
        self.hass.loop.call_soon(lambda: self.hass.async_create_task(self._run(verb, call)))

    def _name(self, entity_id: str) -> str:
        return st.name if (st := self.hass.states.get(entity_id)) else entity_id

    def _wide(self, call: dict[str, Any]) -> dict[str, Any]:
        """What of it reaches the whole home or Home Assistant itself, as in the editor's Try it."""
        return asking.wide(self.hass, call["action"], call["target"], call.get("data") or {})

    async def _question(self, call: dict[str, Any]) -> dict[str, Any] | None:
        """What to ask before `call` runs on the real home; None: nothing that asks. A siren asks too."""
        with asking.beside(SIREN):
            return await self._asks(call)

    async def _asks(self, call: dict[str, Any]) -> dict[str, Any] | None:
        service, entity_id, data = call["action"], call["target"]["entity_id"], call.get("data") or {}
        reached = asking.called(self.hass, service, call["target"], data).get(entity_id) or set()
        if found := self._wide(call):
            more = await asking.async_wide_words(self.hass, found)
            return {
                "device": "",
                "action": more["what"],
                "also": sorted(map(self._name, reached)),
                "opens": None,
                "wide": more["wide"],
            }
        if not reached:
            return None
        return {
            "device": self._name(entity_id),
            "action": service,
            "also": sorted(map(self._name, reached - {entity_id})),
            "opens": asking.opening(self.hass, entity_id, service, data),
        }

    async def async_confirm(self, token: str) -> bool:
        """The person said yes to the question `token`: its call runs, once."""
        call, question = self._asked.pop(token, (None, None))
        if call is None or self.closed or not self.acts:
            return False
        if await self._question(call) != question:  # the door moved meanwhile: the yes was to something else
            self._dead(
                call["target"]["entity_id"], f"{question['device'] or question['action']} changed meanwhile: tap again"
            )
            return True
        await self._run(None, call)
        return True

    async def _run(self, verb: str | None, call: dict[str, Any]) -> None:
        domain, service = call["action"].split(".", 1)
        entity_id = call["target"]["entity_id"]
        if not self.acts or self.closed:  # the person went back to looking meanwhile
            return
        try:
            await self.hass.services.async_call(
                domain, service, {**call["target"], **call.get("data", {})}, blocking=True, context=self.context
            )
        except (HomeAssistantError, vol.Invalid) as err:
            self._dead(verb or entity_id, f"{entity_id}: {err}")
            return
        self._tell({"ran": {"device": self._name(entity_id), "action": call["action"]}})

    def _dead(self, verb: str, why: str) -> None:
        self._later({"dead": {"verb": verb, "why": why}})

    def _later(self, event: dict[str, Any]) -> None:
        """After try_emit's answer, as a panel's tap does not wait."""
        self.hass.loop.call_soon(self._tell, event)


class WaitingLook(TrySession):
    """A design of the studio that waits for a yes, as its panel would show it: its shared values live, no linked
    picture, its buttons drawn as they look once they are allowed; a tap turns a page at most.  @req HA-100"""

    def __init__(self, hass: HomeAssistant, entry: dict[str, Any], panel: Any, *args: Any, **kw: Any) -> None:
        super().__init__(hass, {}, panel.display.as_dict(), None, *args, **kw)
        self.entry, self.panel = entry, panel

    async def async_show(self, page: int = 0, design_page: int | None = None) -> None:
        entry = self.entry
        side = {"bindings": entry["bindings"], "state": entry["state"]}
        async with self._writing:
            document = press_as_tap(await async_write_out(self.hass, parse_document(entry["document"])))
            document = await self.hass.async_add_executor_job(picture_sources.held, document, side, [])
        if self.closed:
            return
        display = board_display(board_ref(self.ref))
        self.stamped = stamps.STATE_STAMP_CAP in display.caps
        self._stop_screen()
        live = parse_bindings(self.hass, entry["bindings"])
        self._bindings = BindingSet(self.hass, live, self._bound_changed, (display.w, display.h), document=document)
        self.state = {**entry["state"], **self._bindings.async_start()}
        worn = self.panel.colours_payload({})
        self._put(json.loads(worn) if worn else None, document)


class DocumentPreview(_Document, PreviewSession):
    """An entry on a real panel's glass, as a preview is: not retained, the saved screen back when it ends."""

    def __init__(
        self,
        hass: HomeAssistant,
        panel: Any,
        notify: Callable[[dict[str, Any]], None],
        entry: dict[str, Any],
        context: Context,
    ) -> None:
        super().__init__(hass, panel, notify, spec={}, ref=panel.display.as_dict(), area_id=None, context=context)
        self.document, self.entry_state = entry["document"], entry.get("state") or {}
        self.entry_theme, self.screen_ref = entry.get("theme"), entry.get("screen")

    def _worn(self) -> str:
        return self.panel.colours_payload({"colours": self.entry_theme} if self.entry_theme else {})

    async def async_show(self, page: int = 0, design_page: int | None = None) -> None:
        self._touch()
        await super().async_show(page, design_page)


def _ref_of(entry: dict[str, Any], board: str | None) -> Any:
    """The board to draw on: the one asked for, else the entry's own, else the first."""
    return drawn_for.named(board) or drawn_for.named(entry.get("board")) or next(iter(displays.CATALOGUE))


def _entry(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> dict[str, Any] | None:
    found = hass.data[HISTORY].get(msg["entry_id"])
    if found is None:
        messages.send_error(connection, msg["id"], websocket_api.ERR_NOT_FOUND, "no_entry", entry_id=msg["entry_id"])
    return found


async def _shown(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> dict[str, Any] | None:
    """The entry to draw with this house's values; one that could carry them out of the house is refused."""
    if (entry := _entry(hass, connection, msg)) is None:
        return None
    try:
        document = parse_document(entry["document"])
        written = await async_write_out(hass, document)
        bound = implied(hass, state_keys(written), numeric_keys(written))  # as the panel would be sent them
        bound |= (await screen_read.source(hass, entry.get("screen")))["bindings"]
        side = {"state": entry.get("state") or {}, "bindings": bound}
        why = await hass.async_add_executor_job(assistant_document.refusal, written, side)
    except (LumiLangError, AttributeError, TypeError) as err:  # what cannot be read cannot be judged either
        why = str(err)
    if why is None:
        return {**entry, "document": document}
    messages.send_reason(connection, msg["id"], "refused", why)
    return None


@websocket_api.websocket_command({vol.Required("type"): f"{T}/list"})
@websocket_api.require_admin
@callback
def ws_list(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The entries, newest first, without document, state or pictures; `dropped`: older ones the caps pushed out;
    `waiting`: the studio's designs that wait for a yes (HA-100)."""
    connection.send_result(msg["id"], _listing(hass))


def _listing(hass: HomeAssistant) -> dict[str, Any]:
    history = hass.data[HISTORY]
    return {
        "entries": [listed(e) for e in reversed(history.entries)],
        "dropped": history.dropped,
        "waiting": hass.data[STUDIO].waiting(),
    }


@websocket_api.websocket_command({vol.Required("type"): f"{T}/subscribe"})
@websocket_api.require_admin
@callback
def ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The entries as `list` answers them, now and after every change, for Connect your own AI's page."""
    history = hass.data[HISTORY]

    @callback
    def send() -> None:
        connection.send_message(websocket_api.event_message(msg["id"], _listing(hass)))

    connection.subscriptions[msg["id"]] = history.async_listen(send)
    connection.send_result(msg["id"])
    send()


@websocket_api.websocket_command({vol.Required("type"): f"{T}/get", vol.Required("entry_id"): str})
@websocket_api.require_admin
@callback
def ws_get(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if (entry := _entry(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], entry)


@websocket_api.websocket_command({vol.Required("type"): f"{T}/delete", vol.Required("entry_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_delete(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    if not await hass.data[HISTORY].async_delete(msg["entry_id"]):
        messages.send_error(connection, msg["id"], websocket_api.ERR_NOT_FOUND, "no_entry", entry_id=msg["entry_id"])
        return
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{T}/try",
        vol.Required("entry_id"): str,
        vol.Optional("board"): BOARD,
        vol.Optional("session"): SESSION,
        vol.Optional("acts", default=False): bool,  # the person said that taps may control their devices (HA-34)
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_try(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Try it on an entry: events as `designs/try`'s, and `designs/try_emit` reaches the same session. One that waits
    for a yes is only looked at, on its panel's glass: `acts` counts for nothing there."""
    send_event = lambda event: connection.send_message(websocket_api.event_message(msg["id"], event))  # noqa: E731
    send = callback(lambda leaf, payload: send_event({"leaf": leaf, "payload": payload}))
    said = {"context": connection.context(msg), "send_error": callback(lambda text: send_event({"error": text}))}
    session: TrySession
    if (asked := hass.data[STUDIO].asked(msg["entry_id"])) is not None:
        if (panel := _panel(hass, asked["panel_id"])) is None:
            messages.send_error(connection, msg["id"], "not_loaded", "panel_not_set_up", panel_id=asked["panel_id"])
            return
        session = WaitingLook(hass, asked, panel, send, **said)
    elif (entry := await _shown(hass, connection, msg)) is not None:
        note = callback(lambda lines: send_event({"would_run": lines}))
        ref = _ref_of(entry, msg.get("board"))
        session = DocumentTry(hass, entry, ref, send, callback(send_event), send_note=note, acts=msg["acts"], **said)
    else:
        return
    key = (id(connection), msg.get("session") or msg["id"])
    if key in hass.data[TRIES]:
        messages.send_error(connection, msg["id"], "invalid_design", "try_running", session=key[1])
        return

    @callback
    def release() -> None:
        session.async_close()
        hass.data[TRIES].pop(key, None)

    connection.subscriptions[msg["id"]] = release
    hass.data[TRIES][key] = session
    connection.send_result(msg["id"])
    if "session" in msg:
        send_event({"session": msg["session"]})
    try:
        await session.async_show()
    except LumiLangError as err:
        send_event({"error": str(err)})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{T}/try_act", vol.Required("session"): SESSION, vol.Required("on"): bool}
)
@websocket_api.require_admin
@callback
def ws_try_act(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Whether taps on this connection's Try it of an entry act on the person's devices."""
    session = hass.data[TRIES].get((id(connection), msg["session"]))
    if not isinstance(session, DocumentTry):
        messages.send_error(
            connection, msg["id"], websocket_api.ERR_NOT_FOUND, "no_try_session", session=msg["session"]
        )
        return
    session.allow(msg["on"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {vol.Required("type"): f"{T}/try_confirm", vol.Required("session"): SESSION, vol.Required("token"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_try_confirm(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The person answered yes to what a tap on Try it asked (a lock, a garage door): it runs, once."""
    session = hass.data[TRIES].get((id(connection), msg["session"]))
    if not isinstance(session, DocumentTry) or not await session.async_confirm(msg["token"]):
        messages.send_error(
            connection, msg["id"], websocket_api.ERR_NOT_FOUND, "no_try_session", session=msg["session"]
        )
        return
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{T}/preview",
        vol.Required("entry_id"): str,
        vol.Required("panel_id"): str,
        vol.Optional("force", default=False): bool,
        vol.Optional("mine", default=False): bool,
        vol.Optional("confirm_errors", default=False): bool,  # the person saw the error count
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_preview(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """An entry on a panel, not retained; events as `designs/preview`'s. An entry with errors needs `confirm_errors`."""
    if (entry := await _shown(hass, connection, msg)) is None:
        return
    if entry["errors"] and not msg["confirm_errors"]:
        messages.send_error(connection, msg["id"], "has_errors", "entry_has_errors", errors=entry["errors"])
        return
    panel = _panel(hass, msg["panel_id"])
    if panel is None:
        messages.send_error(connection, msg["id"], "not_loaded", "panel_not_set_up", panel_id=msg["panel_id"])
        return
    if (side := compatible.outdated(panel.data.announce)) is not None:
        messages.send_error(connection, msg["id"], "outdated", side, panel=panel.config_entry.title)
        return
    if not msg["force"] and (why := in_use(hass, panel, msg["mine"])):
        connection.send_error(msg["id"], "in_use", why)
        return

    @callback
    def notify(event: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], event))

    if (old := hass.data[PREVIEWS].get(panel.panel_id)) is not None:
        old.async_end("replaced")
    session = DocumentPreview(hass, panel, notify, entry, connection.context(msg))
    hass.data[PREVIEWS][panel.panel_id] = session
    panel.asks.end()
    panel.preview = session
    connection.subscriptions[msg["id"]] = lambda: session.async_end("closed")
    connection.send_result(msg["id"])
    try:
        await session.async_show()
        screen_wake.async_shown(hass, panel)  # HA-283; not in async_show, which a changed value calls too
    except LumiLangError as err:
        notify({"error": str(err)})
        session.async_end("refused")  # there is nothing to edit here: the panel gets its own screen back


def _parsed(document: Any) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    """A document typed in the editor (JSON text or an object), or the errors that stop it, each with where."""
    if isinstance(document, str):
        try:
            document = json.loads(document)
        except json.JSONDecodeError as err:
            return None, [{"path": f"line {err.lineno}, column {err.colno}", "message": err.msg}]
    try:
        return parse_document(document), []
    except LumiLangError as err:
        return None, [{"path": getattr(err, "path", "") or "", "message": str(err)}]


def _state_of(state: Any) -> tuple[dict[str, Any] | None, list[dict[str, str]]]:
    if isinstance(state, str):
        try:
            state = json.loads(state) if state.strip() else {}
        except json.JSONDecodeError as err:
            return None, [{"path": f"state: line {err.lineno}, column {err.colno}", "message": err.msg}]
    if not isinstance(state, dict):
        return None, [{"path": "state", "message": "sample values are an object"}]
    return state, []


async def _everything(hass: HomeAssistant, document: dict[str, Any]) -> list[dict[str, str]]:
    domains, safety = catalog.counts(hass)
    seen = {"domains": sorted(domains), "names": True, "areas": True, "safety": sorted(safety), "exclude": []}
    found = await catalog.findings(hass, seen, document)
    return [{**f, "message": await messages.async_reason(hass, f["message"])} for f in found]


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{T}/check",
        vol.Required("document"): vol.Any(str, dict),
        vol.Optional("state"): vol.Any(str, dict),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_check(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A document typed in the editor: what stops it (`errors`, with where) and HA-33's findings of it."""
    doc, errors = _parsed(msg["document"])
    _state, state_errors = _state_of(msg.get("state", {}))
    findings = await _everything(hass, doc) if doc is not None else []
    connection.send_result(msg["id"], {"errors": errors + state_errors, "findings": findings})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{T}/save",
        vol.Required("entry_id"): str,
        vol.Required("document"): vol.Any(str, dict),
        vol.Optional("state"): vol.Any(str, dict),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Save an edited version as a new one of the same link (the edited one stays: versions are immutable)."""
    if (entry := _entry(hass, connection, msg)) is None:
        return
    doc, errors = _parsed(msg["document"])
    state, state_errors = _state_of(msg["state"]) if "state" in msg else (entry.get("state"), [])
    if doc is None or state_errors:
        first = (errors + state_errors)[0]
        connection.send_error(msg["id"], "invalid_document", first["message"])
        return
    saved = await hass.data[HISTORY].async_add(
        entry["link"],
        doc,
        [],
        await _everything(hass, doc),
        entry["version"],
        board=entry.get("board"),
        state=state,
        theme=entry.get("theme"),
        edited=True,
        source=entry.get("source"),
    )
    connection.send_result(msg["id"], {"entry_id": saved["id"]})


@websocket_api.websocket_command({vol.Required("type"): f"{T}/save_dismiss", vol.Required("entry_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_save_dismiss(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The person answered an assistant's save request with no (HA-149)."""
    await hass.data[HISTORY].async_save_answered(msg["entry_id"])
    connection.send_result(msg["id"])


@callback
def async_setup(hass: HomeAssistant) -> None:
    commands = (
        ws_list,
        ws_subscribe,
        ws_get,
        ws_delete,
        ws_try,
        ws_try_act,
        ws_try_confirm,
        ws_preview,
        ws_check,
        ws_save,
    )
    for command in (*commands, ws_save_dismiss):
        websocket_api.async_register_command(hass, command)
