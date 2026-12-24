"""The panel's RGB LED as a light (display-fleet DEV-42, HA-94)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.light import ATTR_BRIGHTNESS, ATTR_RGB_COLOR, ColorMode, LightEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LumiLangConfigEntry
from .outputs import OutputEntity, add_outputs
from .panel import DisplayPanel

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: LumiLangConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    entry.async_on_unload(add_outputs(entry.runtime_data, "rgb", Led, async_add_entities))


class Led(OutputEntity, LightEntity):
    _attr_color_mode = ColorMode.RGB

    def __init__(self, panel: DisplayPanel, name: str) -> None:
        super().__init__(panel, name)
        self._attr_supported_color_modes = {ColorMode.RGB}

    @property
    def rgb_color(self) -> tuple[int, int, int] | None:
        rgb = self.reported.get("rgb")
        return tuple(rgb) if isinstance(rgb, list) and len(rgb) == 3 else None  # type: ignore[return-value]

    @property
    def brightness(self) -> int | None:
        level = self.reported.get("br")
        return level if isinstance(level, int) else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        command: dict[str, Any] = {"on": True}
        if ATTR_RGB_COLOR in kwargs:
            command["rgb"] = list(kwargs[ATTR_RGB_COLOR])
        if ATTR_BRIGHTNESS in kwargs:
            command["br"] = kwargs[ATTR_BRIGHTNESS]
        await self.coordinator.async_command_output(self.output, command)
