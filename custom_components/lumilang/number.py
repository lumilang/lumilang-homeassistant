"""Backlight brightness, for a panel that reports it."""

from __future__ import annotations

import asyncio

from homeassistant.components.number import NumberDeviceClass, NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LumiLangConfigEntry, wake
from .const import DOMAIN
from .entity import PanelEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: LumiLangConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    panel = entry.runtime_data
    if panel.data.announce.get("brightness") or panel.data.brightness is not None:
        async_add_entities([Brightness(panel, "brightness")])
    added: list[bool] = []

    @callback
    def add_timers() -> None:  # @req HA-131: offered once the panel's health says it takes DISPLAY
        if not added and wake.supported(panel):
            added.append(True)
            turn = asyncio.Lock()
            async_add_entities([ScreenTimer(panel, "dim_after", 0, turn), ScreenTimer(panel, "off_after", 1, turn)])

    entry.async_on_unload(panel.async_add_listener(add_timers))
    add_timers()


class Brightness(PanelEntity, NumberEntity):
    """up/brightness is the level, dn/brightness sets it: 1 to 100, the range the firmware takes (its DEV-47 refuses 0
    and writes that only to its own log). @req HA-130"""

    _attr_native_min_value = 1
    _attr_native_max_value = 100
    _attr_native_step = 1
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_mode = NumberMode.SLIDER
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def native_value(self) -> float | None:
        return self.coordinator.data.brightness

    async def async_set_native_value(self, value: float) -> None:
        await self.coordinator.async_set_brightness(int(value))


class ScreenTimer(PanelEntity, NumberEntity):
    """When the screen dims (which=0) or turns off (which=1) after the last touch, in minutes; 0 never. @req HA-131"""

    _attr_native_min_value = 0
    _attr_native_max_value = 1440  # a day, the firmware's limit
    _attr_native_step = 0.5
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_device_class = NumberDeviceClass.DURATION
    _attr_mode = NumberMode.BOX
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, panel, key: str, which: int, turn: asyncio.Lock) -> None:
        super().__init__(panel, key)
        self.which = which
        self._turn = turn  # both timers go in one line: the next starts from what the panel answered this one

    @property
    def available(self) -> bool:
        return super().available and wake.supported(self.coordinator)

    @property
    def native_value(self) -> float | None:
        now = wake.timeouts(self.coordinator)
        return None if now is None else now[self.which] / 60

    async def async_set_native_value(self, value: float) -> None:
        async with self._turn:
            await self._async_set(value)

    async def _async_set(self, value: float) -> None:
        dim, off = wake.timeouts(self.coordinator) or (0, 0)
        seconds = round(value * 60)
        dim, off = (seconds, off) if self.which == 0 else (dim, seconds)
        if dim and off and dim >= off:  # the panel lets off win and sets dim to 0 (never), silently: say so instead
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="timers_overlap",
                translation_placeholders={"dim": f"{dim / 60:g}", "off": f"{off / 60:g}"},
            )
        await wake.async_display(self.coordinator, f"TIMEOUT {dim} {off}")
