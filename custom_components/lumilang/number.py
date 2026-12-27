"""Backlight brightness, for a panel that reports it."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LumiLangConfigEntry
from .entity import PanelEntity

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: LumiLangConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    panel = entry.runtime_data
    if panel.data.announce.get("brightness") or panel.data.brightness is not None:
        async_add_entities([Brightness(panel, "brightness")])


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
