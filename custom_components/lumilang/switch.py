"""The panel's relays as switches (display-fleet DEV-42, HA-94), and a switch per wake source (HA-89)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LumiLangConfigEntry
from .entity import PanelEntity
from .outputs import OutputEntity, add_outputs
from .panel import DisplayPanel

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant, entry: LumiLangConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    panel = entry.runtime_data
    entry.async_on_unload(add_outputs(panel, "relay", Relay, async_add_entities))
    added: set[str] = set()

    @callback
    def add_wake_sources() -> None:
        fresh = [source for source in panel.wake_sources if source not in added]
        added.update(fresh)
        if fresh:
            async_add_entities(WakeSource(panel, source) for source in fresh)

    entry.async_on_unload(panel.async_add_listener(add_wake_sources))
    add_wake_sources()


class Relay(OutputEntity, SwitchEntity):
    def __init__(self, panel, name: str) -> None:
        super().__init__(panel, name)
        self._attr_translation_key = "relay"

    async def async_turn_on(self, **_kwargs: Any) -> None:
        await self.coordinator.async_command_output(self.output, {"on": True})


class WakeSource(PanelEntity, SwitchEntity):
    """One source that may wake the panel; off sends it in wake_off, applied at the panel's next wake. @req HA-89"""

    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, panel: DisplayPanel, source: str) -> None:
        super().__init__(panel, f"wake_{source}")
        self.source = source
        self._attr_translation_key = "wake_source"
        self._attr_translation_placeholders = {"n": source}

    @property
    def is_on(self) -> bool:
        return self.source not in self.coordinator.data.wake_off

    async def async_turn_on(self, **_kwargs: Any) -> None:
        await self.coordinator.async_set_wake(self.source, True)

    async def async_turn_off(self, **_kwargs: Any) -> None:
        await self.coordinator.async_set_wake(self.source, False)
