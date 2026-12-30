"""Identify: the panel's whole glass flashes in the accent colour with its name, so it can be found on the wall.

The firmware has no identify verb (display-fleet panel/CONTROL.md), so this is HA's: a full-screen LumiLang layer over
what the panel shows (as an alert goes over it, alerts.py), shown and hidden by one state key. A colour glass flashes
it a few times and then holds it; e-paper, where one refresh takes seconds, holds it without flashing. A tap anywhere
on it ends it early; the screen underneath keeps its nodes and state.
"""

from __future__ import annotations

from collections.abc import Callable
import json
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util.hass_dict import HassKey

from . import alerts, icons, styles, wake
from .const import DN_DOC, DN_PATCH, DN_STATE
from .control import ensure_online
from .lumilang import check_document
from .panel import DisplayPanel
from .spec import SpecError
from .values import check

IDENTIFIES: HassKey[dict[str, Identify]] = HassKey("lumilang_identify")
LAYER = "df_identify"
VERB = "identify.done"
# (seconds, shown) after the layer first goes up: three flashes, then held.
FLASHES: tuple[tuple[float, int], ...] = ((0.5, 0), (0.9, 1), (1.4, 0), (1.8, 1), (2.3, 0), (2.7, 1))
HOLD = 10.0  # s the layer stays up on a colour glass, flashes included
HOLD_PAPER = 20.0  # s on e-paper: no flashing, and a refresh to show and to hide it


def layer(name: str, hint: str) -> dict[str, Any]:
    """The identify layer: the whole glass in the accent colour, the panel's name in the middle."""
    return {
        "id": LAYER,
        "anchor": "fill",
        "dismiss": "button",
        "hidden": check(LAYER, "==", 0),
        "root": {
            "type": "button",
            "id": f"{LAYER}_ok",
            "width": "fill",
            "height": "fill",
            "style": {"background-color": "accent", "color": "on-accent", "padding": "4mm"},
            "on": {"tap": {"set": {LAYER: 0}, "emit": VERB}},
            "children": [
                {
                    "type": "col",
                    "width": "fill",
                    "height": "fill",
                    "align": "center",
                    "gap": "2mm",
                    "children": [
                        {"type": "spacer"},
                        {
                            "type": "label",
                            "style": {"font": "icon", "color": "on-accent"},
                            "text": icons.pick("mdi:target", ""),
                        },
                        {
                            "type": "label",
                            "width": "fill",
                            "style": {"font": "title", "color": "on-accent", "text-align": "center", "max-lines": 2},
                            "text": name,
                        },
                        {
                            "type": "label",
                            "width": "fill",
                            "style": {"font": "body", "color": "on-accent", "text-align": "center", "max-lines": 2},
                            "text": hint,
                        },
                        {"type": "spacer"},
                    ],
                }
            ],
        },
    }


class Identify:
    """One panel's identify: what it went over, and the timers that flash and end it."""

    def __init__(self, hass: HomeAssistant, panel: DisplayPanel) -> None:
        self.hass = hass
        self.panel = panel
        self.up = False
        self.under: dict[str, Any] | None = None
        self.sent: str | None = None  # the document payload it put up
        self._timers: list[Callable[[], None]] = []
        self._unsub = panel.async_add_emit_listener(self._emitted)
        panel.config_entry.async_on_unload(self.close)

    async def async_start(self, hint: str) -> None:
        ensure_online(self.panel)
        self._cancel()
        screen = self.panel.screen
        alert = self.hass.data.get(alerts.ALERTS, {}).get(self.panel.panel_id)
        base = screen["document"] if screen else None
        # an alert that is up stays up under it
        doc = alert.glass(base) if alert is not None and alert.up else base or alerts.BARE
        layers = [lay for lay in doc.get("layers") or [] if lay.get("id") != LAYER]
        if len(layers) >= alerts.MAX_LAYERS:
            raise SpecError(f"the screen has {alerts.MAX_LAYERS} layers already, the most a panel builds")
        look, style = self.panel.look, self.panel.style
        mode = self.panel.theme_mode(look, style) if style != styles.STANDARD else "dark"
        lay = styles.layer(layer(self.panel.config_entry.title, hint), style, mode)
        layered = {**doc, "layers": [*layers, lay]}
        check_document(layered)
        if self.panel.preview is not None:  # the editor's preview gives the glass back, as for an alert
            self.panel.preview.async_end("identify")
        # State first: the panel builds the document with the layer already up.
        await self._set(1, screen)
        self.sent = await self.panel.async_doc_payload(layered)
        await self.panel.async_send(DN_DOC, self.sent, retain=True)
        self.panel.declare(layered)
        self.up, self.under = True, screen
        wake.async_light(self.hass, self.panel, 0)  # a dark panel would flash for nobody (HA-283)
        if self.panel.display.paper:
            steps: tuple[tuple[float, int], ...] = ()
            hold = HOLD_PAPER
        else:
            steps, hold = FLASHES, HOLD
        for at, shown in steps:
            self._timers.append(async_call_later(self.hass, at, self._flash(shown)))
        self._timers.append(async_call_later(self.hass, hold, self._done))

    async def _set(self, shown: int, screen: dict[str, Any] | None) -> None:
        if screen is not None:
            await self.panel.async_patch({LAYER: shown})
            return
        # No screen of HA's: the bare document's own state, the alert's key kept if one is up under it.
        state = {LAYER: shown}
        alert = self.hass.data.get(alerts.ALERTS, {}).get(self.panel.panel_id)
        if alert is not None and alert.up:
            state.update(alert.state)
        text = json.dumps(state, separators=(",", ":"))
        await self.panel.async_send(DN_PATCH, text, qos=0)
        await self.panel.async_send(DN_STATE, text, retain=True)

    def _flash(self, shown: int) -> Callable[[Any], None]:
        @callback
        def flash(_now: Any) -> None:
            if self.up and self._still_ours():
                self.hass.async_create_task(self._set(shown, self.under), eager_start=True)

        return flash

    def _still_ours(self) -> bool:
        """Nothing replaced the glass since (a new screen, an alert, a preview)."""
        return self.panel.screen is self.under and self.panel.sent.get(DN_DOC) == self.sent

    @callback
    def _done(self, _now: Any = None) -> None:
        self.hass.async_create_task(self.async_end(), eager_start=True)

    async def async_end(self) -> None:
        self._cancel()
        if self.up and self._still_ours():
            alert = self.hass.data.get(alerts.ALERTS, {}).get(self.panel.panel_id)
            if self.under is None and not (alert is not None and alert.up):
                await self.panel.async_clear()  # the panel's own placeholder again
            else:
                await self._set(0, self.under)
        self.up, self.under, self.sent = False, None, None

    @callback
    def _emitted(self, data: dict[str, Any]) -> None:
        if self.up and data["verb"] == VERB:
            self.hass.async_create_task(self.async_end(), eager_start=True)

    def _cancel(self) -> None:
        while self._timers:
            self._timers.pop()()

    @callback
    def close(self) -> None:
        self._cancel()
        self._unsub()
        self.hass.data.get(IDENTIFIES, {}).pop(self.panel.panel_id, None)


async def async_identify(hass: HomeAssistant, panel: DisplayPanel, hint: str) -> None:
    """Flash `panel`'s glass with its name; pressed again, it starts over."""
    found = hass.data.setdefault(IDENTIFIES, {})
    if (ident := found.get(panel.panel_id)) is None:
        ident = found[panel.panel_id] = Identify(hass, panel)
    await ident.async_start(hint)
