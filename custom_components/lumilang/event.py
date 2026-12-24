"""A panel's emits: taps, changes and forwarded swipes."""

from __future__ import annotations

from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LumiLangConfigEntry
from .entity import PanelEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant, entry: LumiLangConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([EmitEvent(entry.runtime_data, "emit")])


class EmitEvent(PanelEntity, EventEntity):
    """The last emit; its verb is an attribute, since verbs are the document's own."""

    _attr_event_types = ["emit"]  # noqa: RUF012 - HA declares it a list

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_add_emit_listener(self._emitted))

    @callback
    def _emitted(self, data: dict[str, Any]) -> None:
        self._trigger_event("emit", {k: v for k, v in data.items() if k not in ("device_id", "panel_id")})
        self.async_write_ha_state()
