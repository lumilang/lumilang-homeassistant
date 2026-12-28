"""A panel's screens in turn, one per time slot (display-fleet HA-93).

A panel that sleeps between wakes shows what the broker holds when it wakes, so the turn is made here, by the clock:
the screen of a slot is the slot's number modulo the screens, whether or not a panel woke in the slot before, and the
retained document and state are published at the slot's start. A screen another call puts on the glass ends the cycle
at its next slot. Nothing the panel reports is read. @req HA-93
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import CALLBACK_TYPE, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
import voluptuous as vol

from . import calendar_screen, weather_screen
from .const import ATTR_DEVICE_ID, DOMAIN
from .lumilang import LumiLangError
from .messages import english
from .spec import SpecError

if TYPE_CHECKING:
    from .panel import DisplayPanel

_LOGGER = logging.getLogger(__name__)

SERVICE = "cycle"
FIELD_SCREENS = "screens"
FIELD_MINUTES = "minutes"
DEFAULT_MINUTES = 15
WEATHER, CALENDAR, RETIRED = "weather", "calendar", "waste"
FIELD_ICONS = "icons"
FIELD_WEATHER = "weather"
SCREEN_TYPES = (WEATHER, CALENDAR)

_WEATHER_STEP = vol.Schema({vol.Required("type"): WEATHER, vol.Required(ATTR_ENTITY_ID): cv.entity_domain("weather")})
_CALENDAR_STEP = vol.Schema(
    {
        vol.Required("type"): CALENDAR,
        vol.Required(ATTR_ENTITY_ID): cv.entity_domain("calendar"),
        vol.Optional(FIELD_ICONS, default=dict): calendar_screen.ICONS_SCHEMA,
        vol.Optional(FIELD_WEATHER): cv.entity_domain("weather"),
    }
)


def _step(value: Any) -> dict[str, Any]:
    """One screen of the list by its type; the removed waste screen is refused with what to use instead."""
    kind = value.get("type") if isinstance(value, dict) else None
    if kind == RETIRED:
        raise vol.Invalid(english("cycle_waste_removed"))
    if kind not in SCREEN_TYPES:
        raise vol.Invalid(english("cycle_screen_type", type=kind))
    return (_WEATHER_STEP if kind == WEATHER else _CALENDAR_STEP)(value)


STEP_SCHEMA = _step
CYCLE_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): vol.All(cv.ensure_list, [cv.string]),
        vol.Required(FIELD_SCREENS): vol.All(cv.ensure_list, [STEP_SCHEMA]),
        vol.Optional(FIELD_MINUTES, default=DEFAULT_MINUTES): vol.All(vol.Coerce(int), vol.Range(min=5, max=1440)),
    }
)


class Cycle:
    """One panel's screens and the minutes each holds the glass; kept over a restart."""

    def __init__(self, panel: DisplayPanel) -> None:
        self.panel = panel
        self.steps: list[dict[str, Any]] = []
        self.minutes = DEFAULT_MINUTES
        self._store: Store[dict[str, Any]] = Store(panel.hass, 1, f"{DOMAIN}.{panel.config_entry.entry_id}.cycle")
        self._due: CALLBACK_TYPE | None = None
        self._slot_start = 0.0

    async def async_start(self) -> None:
        """After the panel restored its own screen: the slot's screen goes out again, whatever was saved."""
        stored = await self._store.async_load()
        if not stored:
            return
        self.steps, self.minutes = [s for s in stored["screens"] if s.get("type") in SCREEN_TYPES], stored["minutes"]
        if any(s.get("type") == RETIRED for s in stored["screens"]):
            _LOGGER.error("%s: %s", self.panel.panel_id, english("cycle_waste_removed"))
        if len(self.steps) < len(stored["screens"]):  # a type a later version dropped: its slots go, once
            _LOGGER.warning(
                "%s: a screen of a type that no longer exists is dropped from the cycle", self.panel.panel_id
            )
            if self.steps:
                await self._store.async_save({"screens": self.steps, "minutes": self.minutes})
            else:
                await self._store.async_remove()
        if not self.steps:
            return
        now = dt_util.utcnow().timestamp()
        self._arm(now)
        await self._async_try(now, resumed=True)

    async def async_set(self, steps: list[dict[str, Any]], minutes: int) -> None:
        """Turn through `steps` from now on; none ends the cycle. A first screen that fails leaves the old cycle."""
        before = self.steps, self.minutes
        self.stop()
        self.steps, self.minutes = steps, minutes
        now = dt_util.utcnow().timestamp()
        try:
            if steps:
                await self._async_show(now)
        except (SpecError, LumiLangError, vol.Invalid, HomeAssistantError) as err:
            self.steps, self.minutes = before
            if self.steps:
                self._arm(now)
            raise SpecError(str(err)) from err
        if steps:
            await self._store.async_save({"screens": steps, "minutes": minutes})
            self._arm(now)
        else:
            await self._store.async_remove()

    def stop(self) -> None:
        if self._due:
            self._due()
            self._due = None

    def _arm(self, after: float) -> None:
        length = self.minutes * 60
        self._slot_start = (after // length + 1) * length
        self._due = async_track_point_in_utc_time(
            self.panel.hass, self._tick, dt_util.utc_from_timestamp(self._slot_start)
        )

    @callback
    def _tick(self, _now: Any) -> None:
        at = max(self._slot_start, dt_util.utcnow().timestamp())  # a timer that ran late shows the slot it is in
        self._arm(at)
        if not (self.panel.screen or {}).get("cycle"):
            _LOGGER.info("%s: another screen replaced the cycle, which ends", self.panel.panel_id)
            self.stop()
            self.steps = []
            self.panel.hass.async_create_task(self._store.async_remove())
            return
        self.panel.hass.async_create_task(self._async_try(at))

    async def _async_try(self, at: float, resumed: bool = False) -> None:
        """A slot's screen that cannot be shown is logged, and the next slot tries again."""
        try:
            await self._async_show(at, resumed, refresh=True)
        except (SpecError, LumiLangError, vol.Invalid, HomeAssistantError) as err:
            _LOGGER.warning("%s: the cycle's screen is not shown: %s", self.panel.panel_id, err)

    async def _async_show(self, at: float, resumed: bool = False, refresh: bool = False) -> None:
        """The screen of the slot holding `at` (seconds since the epoch); `resumed`: sent again whether it changed."""
        panel = self.panel
        step = self.steps[int(at // (self.minutes * 60)) % len(self.steps)]
        if step["type"] == CALENDAR:
            document, bindings, state = await calendar_screen.async_build(panel.hass, step, at)
        else:
            document, bindings, state = await weather_screen.async_build(panel.hass, step[ATTR_ENTITY_ID])
        shown = panel.screen or {}
        again = (shown.get("source") or shown.get("document")) == document
        mine = {"cycle": True, "own": True}
        await panel.async_show(
            document, bindings, state, {}, republish=resumed or not again, extra=mine, refresh=refresh
        )
