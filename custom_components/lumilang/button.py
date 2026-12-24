"""A panel's buttons: Restart and Identify on its device, and revert the last AI change."""

from __future__ import annotations

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LumiLangConfigEntry, control, identify, messages
from .const import CONF_TRANSPORT, TRANSPORT_VIRTUAL
from .entity import PanelEntity
from .spec import async_texts

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: LumiLangConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    panel = entry.runtime_data
    buttons: list[ButtonEntity] = [RevertButton(panel, "revert_ai"), IdentifyButton(panel, "identify")]
    if entry.data.get(CONF_TRANSPORT) != TRANSPORT_VIRTUAL:  # a browser tab has nothing to reboot
        buttons.append(RestartButton(panel, "restart"))
    async_add_entities(buttons)


class RevertButton(PanelEntity, ButtonEntity):
    """Available while an AI change can be reverted."""

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.before_ai is not None

    async def async_press(self) -> None:
        await self.coordinator.async_revert_ai()


class RestartButton(PanelEntity, ButtonEntity):
    """Reboots the panel with the firmware's RESTART (display-fleet OTA-6); a refusal or no answer is an error."""

    _attr_device_class = ButtonDeviceClass.RESTART
    _attr_entity_category = EntityCategory.CONFIG

    async def async_press(self) -> None:
        await control.async_restart(self.coordinator)


class IdentifyButton(PanelEntity, ButtonEntity):
    """Flashes the panel's glass with its name (identify.py: HA's, the firmware has no identify verb)."""

    _attr_device_class = ButtonDeviceClass.IDENTIFY
    _attr_entity_category = EntityCategory.CONFIG

    async def async_press(self) -> None:
        texts = await async_texts(self.hass)
        try:
            await identify.async_identify(self.hass, self.coordinator, texts["identify_hint"])
        except ValueError as err:  # SpecError, LumiLangError: the screen leaves no room for its layer
            raise messages.error("identify_not_shown", panel=self.coordinator.config_entry.title, error=err) from err
