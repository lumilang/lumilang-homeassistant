"""A panel's rotation and the way it turns, as the panel reports them (display-fleet HW-70, HA-87).

The report is the retained `up/device` (`display.rotation`, `rotate_set`, `rotate_modes`); a turn is `ROTATE` on the
control channel. The panel puts a turn on trial and takes it back unless its glass confirms it (HW-73), so nothing here
calls a turn done: the entities show the report and how the last turn ended, and a turn that did not hold is a Repairs
issue.
"""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, callback
from homeassistant.helpers.event import async_call_later

from . import control, messages, repairs

if TYPE_CHECKING:
    from .panel import DisplayPanel

_LOGGER = logging.getLogger(__name__)

DEGREES = (0, 90, 180, 270)
# HW-73's 30 s countdown, and the time a panel needs to draw it and put a turn back.
TRIAL_WAIT = 45.0

PENDING, CONFIRMED, REVERTED, UNKNOWN = "pending", "confirmed", "reverted", "unknown"


class Turn:
    """The last turn the panel accepted: what was asked, and how it ended."""

    def __init__(self, degrees: int | None, method: str | None) -> None:
        self.degrees, self.method, self.state = degrees, method, PENDING

    @property
    def asked(self) -> str:
        return f"{self.degrees}°" if self.degrees is not None else str(self.method)


class Rotation:
    """One panel's report and its last turn."""

    def __init__(self, panel: DisplayPanel) -> None:
        self.panel = panel
        self.display: dict[str, Any] = {}
        self.turn: Turn | None = None
        self._due: CALLBACK_TYPE | None = None

    # --- what the panel reports ----------------------------------------------

    @property
    def degrees(self) -> int | None:
        value = self.display.get("rotation")
        return value if value in DEGREES else None

    @property
    def method(self) -> str | None:
        """The choice as stored (auto, controller, cpu), not the path in use."""
        value = self.display.get("rotate_set")
        return value if isinstance(value, str) else None

    @property
    def path(self) -> str | None:
        value = self.display.get("rotate_by")
        return value if isinstance(value, str) else None

    @property
    def modes(self) -> list[str]:
        """The choices the panel lists; none for firmware that does not say."""
        listed = self.display.get("rotate_modes")
        return [m for m in listed.split(",") if m] if isinstance(listed, str) else []

    @property
    def attributes(self) -> dict[str, str]:
        return {"confirmation": self.turn.state, "requested": self.turn.asked} if self.turn else {}

    @callback
    def on_device(self, payload: str, retained: bool) -> None:
        try:
            device = json.loads(payload)
        except ValueError:
            return
        display = device.get("display") if isinstance(device, dict) else None
        if not isinstance(display, dict):
            return
        self.display = display
        if self.turn and self.turn.state == UNKNOWN and not retained:
            self._decide()  # a quiet panel is back: its report says what became of the turn
        self.panel.async_update_listeners()

    @callback
    def on_setup(self, payload: str, _retained: bool) -> None:
        """The verdict of a trial, on the images that report one (display-fleet DEV-29)."""
        try:
            note = json.loads(payload)
        except ValueError:
            return
        if not (isinstance(note, dict) and note.get("t") == "setup" and self.turn):
            return
        if self.turn.state in (PENDING, UNKNOWN):
            if note.get("confirmed") is True:
                self._end(CONFIRMED)
            elif note.get("reverted") is True:
                self._end(REVERTED)

    # --- turning ---------------------------------------------------------------

    async def async_turn(self, degrees: int | None = None, method: str | None = None) -> None:
        """Ask for `degrees` and/or `method`; an error where the panel refuses or does not answer."""
        panel = self.panel
        asked = " ".join(str(word) for word in (degrees, method) if word is not None)
        line = await control.async_command(panel, "ROTATE", asked, unanswered="rotation_no_answer")
        try:
            result = json.loads(line.partition(" ")[2]).get("result")
        except (ValueError, AttributeError):
            result = "unreadable"
        if result != "ESP_OK":
            raise messages.error("rotation_refused", panel=panel.config_entry.title, result=result)
        self.stop()
        self.turn = Turn(degrees, method)
        self._due = async_call_later(panel.hass, TRIAL_WAIT, self._deadline)
        panel.async_update_listeners()

    @callback
    def _deadline(self, _now: Any) -> None:
        self._due = None
        if self.turn and self.turn.state == PENDING:
            self._decide()
            self.panel.async_update_listeners()

    def _decide(self) -> None:
        """No verdict came: the panel has either kept the turn or put it back, and its report shows which."""
        turn = self.turn
        if self.panel.data.online is not True:
            turn.state = UNKNOWN
        elif (turn.degrees is None or turn.degrees == self.degrees) and (
            turn.method is None or turn.method == self.method
        ):
            self._end(CONFIRMED)
        else:
            self._end(REVERTED)

    def _end(self, state: str) -> None:
        self.stop()
        self.turn.state = state
        panel, entry = self.panel, self.panel.config_entry
        if state == REVERTED:
            _LOGGER.warning("%s: rotation to %s reverted: not confirmed on the panel", entry.title, self.turn.asked)
            repairs.async_rotation_reverted(panel.hass, entry.entry_id, entry.title, self.turn.asked)
        elif state == CONFIRMED:
            repairs.async_rotation_kept(panel.hass, entry.entry_id)
        panel.async_update_listeners()

    def stop(self) -> None:
        if self._due:
            self._due()
            self._due = None
