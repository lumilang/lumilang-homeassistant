"""The panel's relays as switches (display-fleet DEV-42, HA-94), and a switch per wake source (HA-89)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import LumiLangConfigEntry, wake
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

    @callback
    def add_screen() -> None:  # @req HA-131: offered once the panel's health says it takes DISPLAY
        if "screen_power" not in added and wake.supported(panel):
            added.add("screen_power")
            async_add_entities([ScreenSwitch(panel, "screen_power"), PresenceSwitch(panel, "wake_on_presence")])

    entry.async_on_unload(panel.async_add_listener(add_screen))
    add_screen()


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


class ScreenSwitch(PanelEntity, SwitchEntity):
    """The screen: on lights it (the panel's timers then run as usual), off darkens it until a touch, a key or the
    panel's own sensor wakes it. A presence hold lights it again at its next renewal. @req HA-131"""

    @property
    def available(self) -> bool:
        return super().available and wake.supported(self.coordinator)  # firmware without DISPLAY: unavailable

    @property
    def is_on(self) -> bool | None:
        state = wake.present(self.coordinator)
        return None if state is None else state != "off"

    async def async_turn_on(self, **_kwargs: Any) -> None:
        if self.coordinator.overlay is not None:
            self.coordinator.overlay.dark_after = False
        await wake.async_display(self.coordinator, f"ON {wake.hold(self.coordinator, 0)}")

    async def async_turn_off(self, **_kwargs: Any) -> None:
        # An automation darkens an alert that is up only once it ends (a room found empty as the bell rings).
        alert = self.coordinator.overlay
        if alert is not None:
            alert.dark_after = alert.up and not (self._context and self._context.user_id)  # @req HA-283
            if alert.dark_after:
                return
        await wake.async_display(self.coordinator, "OFF")


class PresenceSwitch(PanelEntity, SwitchEntity, RestoreEntity):
    """Whether the wake sensors keep the screen lit; off lets an automation pause them. @req HA-131"""

    _attr_entity_category = EntityCategory.CONFIG

    @property
    def available(self) -> bool:
        return super().available and wake.supported(self.coordinator)  # the holds need DISPLAY

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (last := await self.async_get_last_state()) is not None and last.state == "off":
            self.coordinator.presence.async_set_enabled(False)

    @property
    def is_on(self) -> bool:
        return self.coordinator.presence.enabled

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.coordinator.presence.attributes

    async def async_turn_on(self, **_kwargs: Any) -> None:
        self.coordinator.presence.async_set_enabled(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **_kwargs: Any) -> None:
        self.coordinator.presence.async_set_enabled(False)
        self.async_write_ha_state()
