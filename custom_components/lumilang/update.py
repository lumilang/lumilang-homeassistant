"""A panel's firmware as Home Assistant's update entity: the image the feed offers for its chip, installed on a
press (firmware.py). It never installs unasked: `auto_update` stays False, the update entity's default.
@req OTA-24 @req HA-104
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.update import UpdateDeviceClass, UpdateEntity, UpdateEntityFeature
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LumiLangConfigEntry, firmware
from .const import CONF_TRANSPORT, TRANSPORT_VIRTUAL
from .control import ensure_online
from .entity import PanelEntity

_LOGGER = logging.getLogger(__name__)
PARALLEL_UPDATES = 1
NOTES = "https://github.com/lumilang/lumilang-firmware/commit/"


async def async_setup_entry(
    hass: HomeAssistant, entry: LumiLangConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    if entry.data.get(CONF_TRANSPORT) == TRANSPORT_VIRTUAL:  # a browser tab runs no firmware
        return
    bundle = await firmware.async_bundle(hass)
    async_add_entities([FirmwareUpdate(entry.runtime_data, "firmware", bundle)])


class FirmwareUpdate(PanelEntity, UpdateEntity):
    """Installed: what the panel says it runs. Latest: the bundle's image for its chip, None when there is none."""

    _attr_device_class = UpdateDeviceClass.FIRMWARE
    _attr_entity_category = EntityCategory.CONFIG
    _attr_supported_features = UpdateEntityFeature.INSTALL | UpdateEntityFeature.PROGRESS

    def __init__(self, panel: Any, key: str, bundle: firmware.Bundle) -> None:
        super().__init__(panel, key)
        self.bundle = bundle

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, firmware.SIGNAL, self._feed_changed))

    @callback
    def _feed_changed(self) -> None:
        self.async_write_ha_state()
        self.hass.async_create_task(self.coordinator.async_firmware_changed())

    async def async_update(self) -> None:
        """Home Assistant's "check for updates": look at the feed now, switched off or not."""
        try:
            await firmware.async_refresh(self.hass)
        except firmware.FeedError as err:
            _LOGGER.warning("Panel firmware: the feed at %s says nothing usable: %s", firmware.FEED, err)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Why there is no offer, or that the panel runs more than the feed has, in plain words."""
        data = self.coordinator.data
        if (why := self.bundle.why_none(data)) is not None:
            return {"note": why if why == firmware.DIRECT else f"No update is offered: {why}."}
        installed, latest = self.installed_version, self.latest_version
        if installed and latest and not self.version_is_newer(latest, installed) and installed != latest:
            return {"note": "This panel runs a newer build than the feed offers; nothing to install."}
        return {}

    @property
    def release_summary(self) -> str | None:
        """What changed, in the manifest's words (a commit of the firmware)."""
        return self.bundle.notes[:255] or None if self.latest_version else None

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
