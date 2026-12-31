"""The editor's live preview on a real panel: opt-in, never the panel's saved screen, and gone when the editor is.

A preview runs the design as Try it does (websocket.TrySession), on the panel's glass: its document and state go out
not retained, so a panel that reconnects, or an HA that restarts, shows its saved screen again. While it runs, the
panel's own publishes are held (a screen shown meanwhile is saved, and sent when it ends), and its taps page or are
named back to the editor (`would_run`), running nothing. It ends when the editor says so, leaves, is idle for IDLE,
another editor previews the same panel (`replaced`), the panel reconnects, or an alert comes; the saved screen is then
sent again. @req HA-35
"""

from __future__ import annotations

from collections.abc import Callable
import json
import time
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import messages, stamps, theme as looks, wake as screen_wake
from .alerts import ALERTS
from .const import DN_DOC, DN_PATCH, DN_STATE, DN_THEME, DOMAIN
from .designs import DesignError
from .lumilang import LumiLangError
from .messages import send_translated
from .spec import PAGE_KEY, SpecError
from .websocket import EDITED, TrySession, _design_error, _spec_from

PREVIEWS: HassKey[dict[str, PreviewSession]] = HassKey(f"{DOMAIN}_previews")
IDLE = 600.0  # s without an edit before the panel gets its own screen back
IN_USE = 60.0  # s since the panel's last tap within which it counts as in use


def in_use(hass: HomeAssistant, panel: Any, mine: bool = False) -> str | None:
    """Why the panel may be in use now, or None: a recent tap, or an alert on its glass. `mine`: the editor's user says
    these are their own devices, so a tap is theirs; an alert never is."""
    if (alert := hass.data.get(ALERTS, {}).get(panel.panel_id)) is not None and alert.up:
        return "alert"
    if not mine and panel.last_tap is not None and (ago := time.monotonic() - panel.last_tap) < IN_USE:
        return f"tap:{int(ago)}"
    return None


class PreviewSession(TrySession):
    """A design on a panel's glass for the editor; its saved screen comes back when this ends."""

    def __init__(self, hass: HomeAssistant, panel: Any, notify: Callable[[dict[str, Any]], None], **kw: Any) -> None:
        super().__init__(hass, send=self._publish, send_note=lambda lines: notify({"would_run": lines}), **kw)
        self.panel, self._notify = panel, notify
        self._doc: str | None = None
        self._theme: str | None = None  # the custom theme sent, for a design that wears one
        self._asked: int | None = None  # the page the editor last asked for: a different one is the editor's gesture
        self._moved = False
        self._idle_unsub: Callable[[], None] | None = None

    @property
    def slow(self) -> bool:  # type: ignore[override]
        return self.panel.slow_pictures

    @callback
    def pace(self) -> None:
        """The panel came to bear fewer pictures, or more, while it shows this."""
        if self._bindings:
            self._bindings.async_slow(self.slow)

    @callback
    def _publish(self, leaf: str, payload: str) -> None:
        if not self.closed and leaf != DN_THEME:  # a built-in look stays the panel's (the colours are in the doc)
            if leaf == DN_DOC and self.panel.design_too_large(payload):  # the person is told, as for a saved design
                return
            self.hass.async_create_task(self.panel.transport.async_publish(self.panel.topic(leaf), payload))

    def _put(self, theme: dict[str, Any] | None, document: dict[str, Any]) -> None:
        """The document only when it changed; otherwise the state, as a patch of what moved. A custom theme goes as the
        panel itself would be sent it, not retained: its saved theme is sent again when the preview ends."""
        look = self.spec.get("theme") or ""
        if looks.custom_id(look) is not None:
            self._send_theme(self.panel.theme_payload(look))
        elif (worn := self._worn()) is not None:
            self._send_theme(worn)
        elif self._theme is not None:  # a built-in look after a custom one: the panel's saved theme again
            self._send_theme(self.panel.theme_sent or "")
            self._theme = None
        doc = json.dumps(document, separators=(",", ":"))
        if doc != self._doc:
            self._doc = doc
            self._publish(DN_DOC, doc)
            self._publish(DN_STATE, json.dumps(self._with_clock(self.state)))
            if self.local:
                self.shown = self.page
        elif self.stamped:
            patch = {k: v for k, v in self.state.items() if k != PAGE_KEY}
            self._publish(DN_PATCH, json.dumps(patch))
            if self._moved and self.local and PAGE_KEY in self.state:  # the editor's page change, a gesture of its own
                self._turn(self.state[PAGE_KEY])
        else:
            self._publish(DN_PATCH, json.dumps(self.state))
        self._moved = False

    def _worn(self) -> str | None:
        """The theme payload of a document that carries no colours itself (assist.py); None: they are in it."""
        return None

    def _send_theme(self, payload: str) -> None:
        if payload != self._theme:
            self._theme = payload
            self.hass.async_create_task(self.panel.transport.async_publish(self.panel.topic(DN_THEME), payload))

    def _with_clock(self, state: dict[str, Any]) -> dict[str, Any]:
        """A state a stamped glass takes: it carries the session's clock, so the glass's counter passes it."""
        if not self.stamped:
            return state
        return {**state, stamps.WIRE_O: stamps.EDITOR, stamps.WIRE_N: self.clock.tick().n}

    async def async_update(self, spec: dict[str, Any], page: int, glass: str | None) -> None:
        self.spec, self.glass = spec, glass
        self._touch()
        self._moved = self._asked is not None and page != self._asked
        self._asked = page
        # An edit keeps the page the glass was turned to; only a page the editor itself moved to is a gesture.
        await self.async_show(page if self._moved or self.shown is None else self.shown)
        screen_wake.async_shown(self.hass, self.panel)  # an edit is somebody looking (HA-283)

    @callback
    def _touch(self) -> None:
        if self._idle_unsub:
            self._idle_unsub()
        self._idle_unsub = async_call_later(self.hass, IDLE, callback(lambda _now: self.async_end("idle")))

    def snapshot(self) -> dict[str, Any]:
        """Where the session is, for the next device to continue from: the page, the clock and what it has applied."""
        page = self.page if self.shown is None else self.shown
        return {"page": page, "clock": self.clock.n, "seen": {k: [s.o, s.n] for k, s in self.table.seen.items()}}

    def adopt(self, snap: dict[str, Any], asked: int) -> None:
        """Continue another device's session: its clock and records, and the page it showed. `asked` is the page the
        editor itself is on, which this does not count as the editor having moved."""
        self.clock.n = snap["clock"] % stamps.MOD
        self.table.seen = {k: stamps.Stamp(o, n) for k, (o, n) in snap["seen"].items()}
        self.shown = snap["page"]
        self._asked = asked

    @callback
    def tapped(self, payload: str) -> None:
        """Someone at the panel tapped: it pages or is named, and the editor hears that the panel is in use."""
        self._notify({"tapped": True})
        self.hass.async_create_task(self.async_emit(payload))

    @callback
    def async_end(self, reason: str) -> None:
        """Stop, tell the editor why, and put the panel's own screen back."""
        if self.closed:
            return
        self.async_close()
        if self._idle_unsub:
            self._idle_unsub()
        if self.panel.preview is self:
            self.panel.preview = None
            self.hass.data[PREVIEWS].pop(self.panel.panel_id, None)
            self.hass.async_create_task(self.panel.async_restore_glass())
        self._notify({"ended": reason})


def _panel(hass: HomeAssistant, panel_id: str) -> Any:
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, panel_id)
    return entry.runtime_data if entry and entry.state is ConfigEntryState.LOADED else None


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/preview",
        vol.Required("panel_id"): str,
        vol.Required("design"): EDITED,
        vol.Optional("page", default=0): vol.All(int, vol.Range(min=0)),
        vol.Optional("force", default=False): bool,
        vol.Optional("mine", default=False): bool,  # the editor's user owns this device: a recent tap is no warning
        vol.Optional("handoff_from"): str,  # the panel whose preview this one continues (PRO-7)
        vol.Optional("glass"): vol.In(("light", "dark")),  # the editor's glass: the preview wears it too
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_preview(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Events `{would_run}`, `{tapped}`, `{ended: reason}` until unsubscribed; refused `in_use` unless `force`."""
    panel = _panel(hass, msg["panel_id"])
    if panel is None:
        messages.send_error(connection, msg["id"], "not_loaded", "panel_not_set_up", panel_id=msg["panel_id"])
        return
    if not msg["force"] and (why := in_use(hass, panel, msg["mine"])):
        connection.send_error(msg["id"], "in_use", why)
        return
    try:
        _design, spec = _spec_from(hass, msg)
    except (DesignError, vol.Invalid) as err:
        _design_error(connection, msg["id"], err)
        return
    ref = panel.display.as_dict()  # the panel's own glass, whatever board the design was laid out for

    @callback
    def notify(event: dict[str, Any]) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], event))

    if (old := hass.data[PREVIEWS].get(panel.panel_id)) is not None:
        old.async_end("replaced")
    snap = None
    if (src := hass.data[PREVIEWS].get(msg.get("handoff_from") or "")) is not None and src.panel is not panel:
        snap = src.snapshot()
        src.async_end("moved")  # the device it leaves gets its own screen back
    session = PreviewSession(hass, panel, notify, spec=spec, ref=ref, area_id=None, context=connection.context(msg))
    if snap is not None:
        session.adopt(snap, msg["page"])
    hass.data[PREVIEWS][panel.panel_id] = session
    panel.asks.end()
    panel.preview = session
    connection.subscriptions[msg["id"]] = lambda: session.async_end("closed")
    connection.send_result(msg["id"])
    try:
        await session.async_update(spec, msg["page"], msg.get("glass"))
    except (SpecError, LumiLangError, vol.Invalid) as err:
        notify({"error": str(err)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/preview_update",
        vol.Required("panel_id"): str,
        vol.Required("design"): EDITED,
        vol.Optional("page", default=0): vol.All(int, vol.Range(min=0)),
        vol.Optional("glass"): vol.In(("light", "dark")),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_preview_update(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The editor's latest design (it debounces its edits) onto the preview it runs."""
    session = hass.data[PREVIEWS].get(msg["panel_id"])
    if session is None:
        messages.send_error(connection, msg["id"], websocket_api.ERR_NOT_FOUND, "no_preview", panel_id=msg["panel_id"])
        return
    try:
        await session.async_update(_spec_from(hass, msg)[1], msg["page"], msg.get("glass"))
    except (SpecError, LumiLangError, vol.Invalid, DesignError) as err:
        send_translated(connection, msg["id"], "invalid_design", err)
        return
    connection.send_result(msg["id"])


@callback
def async_setup(hass: HomeAssistant) -> None:
    hass.data[PREVIEWS] = {}
    for command in (ws_preview, ws_preview_update):
        websocket_api.async_register_command(hass, command)
