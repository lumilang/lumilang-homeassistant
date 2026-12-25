"""A panel's firmware as Home Assistant's update entity: the image the integration ships for its chip, installed on a
press (firmware.py). It never installs unasked: `auto_update` stays False, the update entity's default.
@req OTA-24 @req HA-104
"""

from __future__ import annotations

from typing import Any

from homeassistant.components.update import UpdateDeviceClass, UpdateEntity, UpdateEntityFeature
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LumiLangConfigEntry, firmware
from .const import CONF_TRANSPORT, TRANSPORT_VIRTUAL
from .control import ensure_online
from .entity import PanelEntity

PARALLEL_UPDATES = 1
NOTES = "https://github.com/lumilang/lumilang-firmware/commit/"


async def async_setup_entry(
    hass: HomeAssistant, entry: LumiLangConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    if entry.data.get(CONF_TRANSPORT) == TRANSPORT_VIRTUAL:  # a browser tab runs no firmware
        return
    bundle = await firmware.async_bundle(hass)
    if bundle.versions:  # a copy that ships no firmware has nothing to say about updates
        async_add_entities([FirmwareUpdate(entry.runtime_data, "firmware", bundle)])


class FirmwareUpdate(PanelEntity, UpdateEntity):
    """Installed: what the panel says it runs. Latest: the bundle's image for its chip, None when there is none."""

    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_entity_category = EntityCategory.CONFIG
    _attr_supported_features = UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS

    def __init__(self, panel: Any, key: str, bundle: firmware.Bundle) -> None:
        super().__init__(panel, key)
        self.bundle = bundle

    @property
    def installed_version(self) -> str | None:
        return (self.coordinator.data.health or {}).get("version") or self.coordinator.data.announce.get("fw")

    @property
    def latest_version(self) -> str | None:
        return self.bundle.version_for(self.coordinator.data)

    @property
    def release_url(self) -> str | None:
        build = (self.latest_version or "").rpartition(".")[2]
        return f"{NOTES}{build}" if build and build != "dev" and "+" in (self.latest_version or "") else None

    def version_is_newer(self, latest_version: str, installed_version: str) -> bool:
        refused = latest_version == self.coordinator.firmware_refused  # it said it ran a newer build than this
        return not refused and firmware.newer(latest_version, installed_version)

    async def async_install(self, version: str | None, backup: bool, **kwargs: Any) -> None:
        ensure_online(self.coordinator)
        self._attr_in_progress = True
        self._attr_update_percentage = None
        self.async_write_ha_state()

        def progress(percent: int | None) -> None:
            self._attr_update_percentage = percent
            self.async_write_ha_state()

        try:
            await firmware.async_install(self.hass, self.coordinator, progress)
        finally:
            self._attr_in_progress = False
            self._attr_update_percentage = None
            self.async_write_ha_state()
