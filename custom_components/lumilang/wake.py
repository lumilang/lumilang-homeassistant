"""The panel's screen from Home Assistant: its timers, on and off, and presence sensors that keep it lit. @req HA-131

The firmware's `DISPLAY` control verb (lumilang-firmware UI-13) does the work: `ON <s>` lights the screen and
holds it lit that long, `OFF` darkens it until a touch, key or the panel's own sensor wakes it, `TIMEOUT <dim> <off>`
sets its timers. A panel says it takes the verb by carrying `timeouts` in its health; one that does not is offered
none of this.

Presence: while any chosen sensor is `on`, the screen is held lit for HOLD seconds, renewed every RENEW seconds. When
the last one stops (turns off, becomes unavailable or unknown, or is removed) the screen is held for the off delay
once more, then the panel's own timers dim it and turn it off. An unavailable sensor is never taken for presence: a
dead sensor must not keep a screen lit, and if Home Assistant itself goes away the last hold ends by itself.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_ON
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event, async_track_time_interval

from . import control
from .const import CONF_WAKE_DELAY, CONF_WAKE_SENSORS

if TYPE_CHECKING:
    from .panel import DisplayPanel

_LOGGER = logging.getLogger(__name__)

HOLD = 90  # s one renewal holds the screen lit: a renewal missed on a slow broker does not let it dim
RENEW = timedelta(seconds=60)
DELAY_DEFAULT = 2  # minutes the screen stays lit after the last sensor stops
VERB = "DISPLAY"
HOLD_MAX_S = 1800  # s: the longest a panel holds its screen lit for one DISPLAY ON (UI-13)


def supported(panel: DisplayPanel) -> bool:
    """Whether the panel takes DISPLAY: its health carries `timeouts`."""
    return timeouts(panel) is not None


def timeouts(panel: DisplayPanel) -> tuple[int, int] | None:
    """The dim and off timers in seconds as the panel last reported them (0: never), or None. Health carries
    `timeouts` as [dim, off, held seconds]."""
    value = (panel.data.health or {}).get("timeouts")
    if (
        isinstance(value, list)
        and len(value) >= 2
        and all(isinstance(v, int) and not isinstance(v, bool) for v in value)
    ):
        return value[0], value[1]
    return None


def present(panel: DisplayPanel) -> str | None:
    """`active`, `dim` or `off` from the panel's health; None when it reports none."""
    value = (panel.data.health or {}).get("present")
    return value if value in ("active", "dim", "off") else None


async def async_display(panel: DisplayPanel, args: str) -> str:
    """One DISPLAY line; the panel's `@@DISPLAY {...}` answer. Raises as control.async_command does."""
    return await control.async_command(panel, VERB, args)


@callback
def async_light(hass: HomeAssistant, panel: DisplayPanel, seconds: int) -> None:
    """Light the screen and hold it lit `seconds` (0: no hold, the panel's own timers count from now). Nothing for a
    panel that takes no DISPLAY or is offline; no answer is only logged."""
    if supported(panel) and panel.data.online is not False:
        hass.async_create_task(_async_light(panel, hold(panel, seconds)), eager_start=True)


def hold(panel: DisplayPanel, seconds: int) -> int:
    """The seconds for an `ON` that wants `seconds`. Each ON replaces the panel's hold, so it is never shorter than
    what an alert that is up has left, or a presence hold while someone is there. @req HA-283"""
    if panel.overlay is not None and panel.overlay.up:
        seconds = max(seconds, panel.overlay.left())
    presence = panel.presence
    if presence and presence.enabled and presence.someone:
        seconds = max(seconds, HOLD)
    return min(seconds, HOLD_MAX_S)


async def _async_light(panel: DisplayPanel, seconds: int) -> None:
    try:
        await async_display(panel, f"ON {seconds}")
    except HomeAssistantError as err:  # offline, refused, unanswered
        _LOGGER.debug("%s: the screen was not lit: %s", panel.panel_id, err)


@callback
def async_shown(hass: HomeAssistant, panel: DisplayPanel) -> None:
    """Somebody asked for what now is on the glass: light it, then the panel's own timers count. @req HA-283"""
    async_light(hass, panel, 0)


class PresenceWake:
    """The chosen sensors of one panel, and the holds they ask for."""

    def __init__(self, hass: HomeAssistant, panel: DisplayPanel) -> None:
        self.hass, self.panel = hass, panel
        self.enabled = True
        self._unsubs: list[Callable[[], None]] = []
        self._renew: Callable[[], None] | None = None
        self.someone = False

    @property
    def sensors(self) -> list[str]:
        chosen = self.panel.config_entry.options.get(CONF_WAKE_SENSORS) or []
        return [entity_id for entity_id in chosen if isinstance(entity_id, str)]

    @property
    def delay_s(self) -> int:
        minutes = self.panel.config_entry.options.get(CONF_WAKE_DELAY, DELAY_DEFAULT)
        return max(0, int(float(minutes) * 60))

    @callback
    def async_start(self) -> None:
        self.async_stop()
        if self.sensors:
            self._unsubs.append(async_track_state_change_event(self.hass, self.sensors, self._changed))
        self.someone = self._sensed()
        if self.someone:
            self._begin()

    @callback
    def async_stop(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._stop_renewing()

    @callback
    def async_set_enabled(self, enabled: bool) -> None:
        """The switch: off stops the holds (the screen then follows its own timers); on looks at the sensors again."""
        self.enabled = enabled
        if not enabled:
            self._stop_renewing()
        elif self.someone:
            self._begin()

    def _sensed(self) -> bool:
        return any(
            (state := self.hass.states.get(entity_id)) is not None and state.state == STATE_ON
            for entity_id in self.sensors
        )

    @callback
    def _changed(self, _event: Event[EventStateChangedData]) -> None:
        now = self._sensed()
        if now == self.someone:
            return
        self.someone = now
        if now:
            self._begin()
        elif self.enabled:
            self._stop_renewing()
            async_light(self.hass, self.panel, max(1, self.delay_s))  # the off delay from now, then the panel's timers

    def _begin(self) -> None:
        if not self.enabled:
            return
        async_light(self.hass, self.panel, HOLD)
        if self._renew is None:
            self._renew = async_track_time_interval(self.hass, self._renewal, RENEW)

    @callback
    def _renewal(self, _now: Any) -> None:
        async_light(self.hass, self.panel, HOLD)

    def _stop_renewing(self) -> None:
        if self._renew is not None:
            self._renew()
            self._renew = None

    @property
    def attributes(self) -> dict[str, Any]:
        return {"sensors": self.sensors, "off_delay_min": self.delay_s / 60, "someone_present": self.someone}
