"""Which screen a panel shows, which page of it and how it is turned, as selects automations can switch."""

from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
import voluptuous as vol

from . import LumiLangConfigEntry, messages
from .entity import PanelEntity
from .rotation import DEGREES

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: LumiLangConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    panel = entry.runtime_data
    async_add_entities([ScreenSelect(panel, "screen_select"), PageSelect(panel, "page")])
    added: set[str] = set()

    @callback
    def add_rotation() -> None:
        """Each appears with the first report that states what it offers; a panel that never does has neither."""
        new: list[SelectEntity] = []
        if "rotation" not in added and panel.rotation.degrees is not None:
            added.add("rotation")
            new.append(RotationSelect(panel, "rotation"))
        if "rotation_method" not in added and panel.rotation.modes:
            added.add("rotation_method")
            new.append(RotationMethodSelect(panel, "rotation_method"))
        if new:
            async_add_entities(new)

    entry.async_on_unload(panel.async_add_listener(add_rotation))
    add_rotation()


class ScreenSelect(PanelEntity, SelectEntity):
    """The panel's screens by name; unknown while a service or file put something else up."""

    @property
    def options(self) -> list[str]:
        return self.coordinator.screens()

    @property
    def current_option(self) -> str | None:
        return self.coordinator.current_screen

    async def async_select_option(self, option: str) -> None:
        try:
            await self.coordinator.async_show_screen(option)
        except (ValueError, vol.Invalid, HomeAssistantError) as err:  # SpecError and LumiLangError are ValueErrors
            raise messages.error("screen_not_shown", option=option, error=err) from err


class PageSelect(PanelEntity, SelectEntity):
    """The page of the screen on the glass, by its title; unavailable while the glass shows no screen with pages."""

    @property
    def available(self) -> bool:
        return super().available and bool(self.coordinator.page_names)

    @property
    def options(self) -> list[str]:
        return self.coordinator.page_names

    @property
    def current_option(self) -> str | None:
        names, page = self.coordinator.page_names, self.coordinator.current_page
        return names[page] if page is not None and page < len(names) else None

    async def async_select_option(self, option: str) -> None:
        names = self.coordinator.page_names
        if option not in names:
            raise messages.error("page_not_found", page=option, pages=", ".join(names) or "-")
        try:
            await self.coordinator.async_page(names.index(option))
        except (ValueError, vol.Invalid, HomeAssistantError) as err:
            raise messages.error("page_not_shown", page=option, error=err) from err


class RotationSelect(PanelEntity, SelectEntity):
    """The panel's rotation as it reports it; a choice is a turn on trial, kept only when the glass confirms it."""

    @property
    def options(self) -> list[str]:
        return [str(degrees) for degrees in DEGREES]

    @property
    def available(self) -> bool:
        return (
            super().available and self.coordinator.data.online is True and self.coordinator.rotation.degrees is not None
        )

    @property
    def current_option(self) -> str | None:
        degrees = self.coordinator.rotation.degrees
        return None if degrees is None else str(degrees)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.coordinator.rotation.attributes

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.rotation.async_turn(degrees=int(option))


class RotationMethodSelect(PanelEntity, SelectEntity):
    """Whether the controller or the CPU turns the picture, among the modes the panel lists."""

    _attr_entity_category = EntityCategory.CONFIG

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.online is True and bool(self.coordinator.rotation.modes)

    @property
    def options(self) -> list[str]:
        return self.coordinator.rotation.modes

    @property
    def current_option(self) -> str | None:
        return self.coordinator.rotation.method

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        rotation = self.coordinator.rotation
        return {**rotation.attributes, **({"path": rotation.path} if rotation.path else {})}

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.rotation.async_turn(method=option)
