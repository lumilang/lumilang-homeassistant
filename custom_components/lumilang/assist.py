"""An assistant's renders in the editor (HA-81): list, open, delete, Try it and Preview on a panel from an entry.

TrySession and PreviewSession take a design and compile it. An entry is a finished LumiLang document, so these two
override only the compile: the document goes out as it is, with the sample values the cloud sent and, for every key
it binds that names an entity of this house, that entity's value as it changes (bindings.implied); a tap pages or is
named, never run (an entry carries no actions). Try it wears the theme the cloud drew the entry in (the home's look);
on an e-paper board the light theme a paper panel boots with. Nothing here writes a screen file or a design.
"""

from __future__ import annotations

from collections.abc import Callable
import json
import re
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import Context, HomeAssistant, callback
import voluptuous as vol

from . import assistant_document, catalog, controls, display as displays, messages, stamps, theme as looks
from .assist_history import HISTORY, listed
from .bindings import BindingSet, implied, numeric_keys, parse_bindings
from .const import DOMAIN
from .designs import board_display, board_ref
from .lumilang import LumiLangError, parse_document, state_keys
from .preview import PREVIEWS, PreviewSession, _panel, in_use
from .websocket import BOARD, SESSION, TRIES, TrySession
from .write_out import async_write_out

T = f"{DOMAIN}/assist"


class _Document:
    """The one override both sessions share: send the entry's document instead of compiling a design."""

    document: dict[str, Any]
    entry_state: dict[str, Any]

    async def async_show(self, page: int = 0, design_page: int | None = None) -> None:
        async with self._writing:
            document = await async_write_out(self.hass, self.document)
        if self.closed:
            return
        display = board_display(board_ref(self.ref))
        self.stamped = stamps.STATE_STAMP_CAP in display.caps
        self._stop_screen()
        self.page, self.pages, self.local, self.starts = 0, 1, False, [0]
        self._actions = {}
        # The sample values win (the picture the cloud drew had them); every other key that names an entity follows it.
        try:
            keys = state_keys(document)
        except (AttributeError, TypeError):  # a document the cloud drew but this Home Assistant cannot read
            keys = set()
        # A camera's picture wins too: the cloud, which never has it, could only draw a stand-in.
        follows = {**controls.shown_by(self.hass, document), **implied(self.hass, keys, numeric_keys(document))}
        implied_here = parse_bindings(self.hass, follows)
        live = [b for b in implied_here if b.camera or b.key not in self.entry_state]
        self._bindings = BindingSet(self.hass, live, self._bound_changed, (display.w, display.h))
        self.state = {**self.entry_state, **self._bindings.async_start()}
        drawn = getattr(self, "entry_theme", None)
        self._put(looks.message(None, "light") if display.paper else drawn, document)


class DocumentTry(_Document, TrySession):
    """Try it on an entry."""

    def __init__(
        self, hass: HomeAssistant, entry: dict[str, Any], ref: Any, send: Callable[[str, str], None], **kw: Any
    ) -> None:
        super().__init__(hass, {}, ref, None, send, **kw)
        self.document, self.entry_state = entry["document"], entry.get("state") or {}
        self.entry_theme = entry.get("theme")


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
        self.entry_theme = entry.get("theme")

    async def async_show(self, page: int = 0, design_page: int | None = None) -> None:
        self._touch()
        await super().async_show(page, design_page)


# A size the cloud drew that is no catalogue board (lumilang-mcp's custom board): "WxH", "WxH@dpi", "-round", "-i1".
# A bare size the MCP server offers is first read as the glass it drew it on (display.drawn_name).
_SIZE = re.compile(r"^([1-9]\d{0,4})x([1-9]\d{0,4})(?:@([1-9]\d{0,3}))?(-round)?(?:-(rgb565|i1|l8))?$")
SIZE_DPI = 160  # the cloud's density for a size given without one


def size_ref(named: str) -> dict[str, Any] | None:
    """The glass of a size the cloud names ("1024x600@170"), as a design's own board is stored; None if not one."""
    if not (m := _SIZE.match(named)):
        return None
    glass = {"w": int(m[1]), "h": int(m[2]), "dpi": int(m[3] or SIZE_DPI), "shape": "round" if m[4] else "rect"}
    if m[5] and m[5] != "rgb565":
        glass["color"] = m[5]  # e-paper (display.PAPER)
    try:
        return board_ref(glass)  # type: ignore[return-value]
    except vol.Invalid:
        return None


def _glass_of(key: str) -> tuple[int, int, int, str, bool, str]:
    d = displays.BOARDS[key]
    return (d.w, d.h, d.dpi, d.shape, d.touch, d.color)


def _ref_of(entry: dict[str, Any], board: str | None) -> Any:
    """The board to draw on: the one asked for, else the entry's own (the cloud names a catalogue board by its id, and
    any other size it drew by that size), else the catalogue's board of the entry's size, else the first."""
    for named in (board, displays.drawn_name(entry.get("board"))):
        if named:
            try:
                return board_ref(named)
            except vol.Invalid:
                pass
            if isinstance(named, str) and named not in displays.CATALOGUE and (glass := size_ref(named)):
                same = (glass["w"], glass["h"], glass["dpi"], glass["shape"], glass["touch"], glass["color"])
                return next((key for key in displays.CATALOGUE if _glass_of(key) == same), glass)
    for key, glass in displays.BOARDS.items():
        if key in displays.CATALOGUE and f"{glass.w}x{glass.h}" == entry.get("board"):
            return key
    return next(iter(displays.CATALOGUE))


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
        side = {"state": entry.get("state") or {}, "bindings": bound}
        why = await hass.async_add_executor_job(assistant_document.refusal, written, side)
    except (LumiLangError, AttributeError, TypeError) as err:  # what cannot be read cannot be judged either
        why = str(err)
    if why is None:
        return entry
    connection.send_error(msg["id"], "refused", why)
    return None


@websocket_api.websocket_command({vol.Required("type"): f"{T}/list"})
@websocket_api.require_admin
@callback
def ws_list(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The entries, newest first, without document, state or pictures; `dropped`: older ones the caps pushed out."""
    history = hass.data[HISTORY]
    connection.send_result(
        msg["id"], {"entries": [listed(e) for e in reversed(history.entries)], "dropped": history.dropped}
    )


@websocket_api.websocket_command({vol.Required("type"): f"{T}/subscribe"})
@websocket_api.require_admin
@callback
def ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The entries as `list` answers them, now and after every change, for Connect your own AI's page."""
    history = hass.data[HISTORY]

    @callback
    def send() -> None:
        entries = [listed(e) for e in reversed(history.entries)]
        connection.send_message(
            websocket_api.event_message(msg["id"], {"entries": entries, "dropped": history.dropped})
        )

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
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_try(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Try it on an entry: events as `designs/try`'s, and `designs/try_emit` reaches the same session."""
    if (entry := await _shown(hass, connection, msg)) is None:
        return
    send_event = lambda event: connection.send_message(websocket_api.event_message(msg["id"], event))  # noqa: E731
    session = DocumentTry(
        hass,
        entry,
        _ref_of(entry, msg.get("board")),
        callback(lambda leaf, payload: send_event({"leaf": leaf, "payload": payload})),
        context=connection.context(msg),
        send_error=callback(lambda text: send_event({"error": text})),
        send_note=callback(lambda lines: send_event({"would_run": lines})),
    )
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
    return await catalog.findings(hass, seen, document)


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


@callback
def async_setup(hass: HomeAssistant) -> None:
    for command in (ws_list, ws_subscribe, ws_get, ws_delete, ws_try, ws_preview, ws_check, ws_save):
        websocket_api.async_register_command(hass, command)
