"""Whether a panel is on the broker, and what it says with a yes or no (readings.py)."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LumiLangConfigEntry
from .entity import PanelEntity
from .readings import ReadingEntity, add_when_sent

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: LumiLangConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([OnlineSensor(entry.runtime_data, "online")])
    add_when_sent(entry, async_add_entities, True, ReadingBinarySensor)


class OnlineSensor(PanelEntity, BinarySensorEntity):
    """up/status, unknown once a panel that publishes health has not been heard for HEALTH_STALE (panel.py)."""

    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.data.online


class ReadingBinarySensor(ReadingEntity, BinarySensorEntity):
    """A reading that is on or off. @req HA-96"""

    @property
    def is_on(self) -> bool | None:
        return self.value
