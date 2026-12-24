"""The panel's outputs (up/out, DEV-42): a light per RGB output, a switch per relay, once it reports them."""

from __future__ import annotations

from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import PanelEntity
from .panel import DisplayPanel


class OutputEntity(PanelEntity):
    """One output; it shows what the panel reported, so a command that was refused leaves the state as it was."""

    def __init__(self, panel: DisplayPanel, name: str) -> None:
        super().__init__(panel, name)
        self.output = name
        self._attr_translation_placeholders = {"n": name.removeprefix("relay")}

    @property
    def reported(self) -> dict[str, Any]:
        return (self.coordinator.data.outputs or {}).get(self.output, {})

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.online is True and bool(self.reported)

    @property
    def is_on(self) -> bool:
        return self.reported.get("on") is True

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {k: self.reported[k] for k in ("boot", "start", "why") if isinstance(self.reported.get(k), str)}

    async def async_turn_off(self, **_kwargs: Any) -> None:
        await self.coordinator.async_command_output(self.output, {"on": False})


@callback
def add_outputs(panel: DisplayPanel, kind: str, make: Any, async_add_entities: AddConfigEntryEntitiesCallback):
    """Add an entity for each output of `kind` the first time the panel reports it; returns the listener's remover."""
    added: set[str] = set()

    @callback
    def add() -> None:
        fresh = [n for n, o in (panel.data.outputs or {}).items() if o.get("k") == kind and n not in added]
        added.update(fresh)
        if fresh:
            async_add_entities(make(panel, n) for n in fresh)

    add()
    return panel.async_add_listener(add)
