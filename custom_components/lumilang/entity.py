"""The entity every panel platform shares."""

from __future__ import annotations

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .panel import DisplayPanel


class PanelEntity(CoordinatorEntity[DisplayPanel]):
    """An entity of one panel's device."""

    _attr_has_entity_name = True

    def __init__(self, panel: DisplayPanel, key: str) -> None:
        super().__init__(panel)
        self._attr_unique_id = f"{panel.panel_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, panel.panel_id)})

    @property
    def internal_integration_suggested_object_id(self) -> str | None:
        """The panel's name and the entity's. Home Assistant would put the room first on a panel that has one, so an
        entity a later message adds would be `kitchen_kitchen_panel_temperature` beside `kitchen_panel_screen`."""
        name = self.suggested_object_id
        device = dr.async_get(self.hass).async_get(self.coordinator.device_id or "")
        return f"{device.name_by_user or device.name} {name}" if name and device else None
