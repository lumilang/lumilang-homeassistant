"""What a panel shows, how its last render went, its health (up/health) and what it measures (readings.py)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfInformation
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import LumiLangConfigEntry, wake
from .entity import PanelEntity
from .panel import DisplayPanel, PanelData
from .readings import ReadingEntity, add_when_sent

PARALLEL_UPDATES = 0
RENDER_STATES = ["built", "refused"]
SCREEN_STATES = ["on", "dimmed", "off"]
# A boot time that moved less than this is the same boot seen through message latency.
BOOT_JITTER = timedelta(seconds=60)


@dataclass(frozen=True, kw_only=True)
class HealthDescription(SensorEntityDescription):
    """A value read out of the panel's health, or its announce."""

    value: Callable[[PanelData], Any]


def _number(data: PanelData, key: str) -> int | None:
    v = (data.health or {}).get(key)
    return int(v) if isinstance(v, int | float) and not isinstance(v, bool) else None


HEALTH = (
    HealthDescription(
        key="firmware",
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda d: (d.health or {}).get("version") or d.announce.get("fw"),
    ),
    HealthDescription(
        key="free_heap",
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.DATA_SIZE,
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=UnitOfInformation.BYTES,
        suggested_unit_of_measurement=UnitOfInformation.KIBIBYTES,
        suggested_display_precision=0,
        value=lambda d: _number(d, "heap"),
    ),
)
RESTART = HealthDescription(
    key="last_restart",
    entity_category=EntityCategory.DIAGNOSTIC,
    device_class=SensorDeviceClass.TIMESTAMP,
    value=lambda d: _number(d, "up_ms"),
)


async def async_setup_entry(
    hass: HomeAssistant, entry: LumiLangConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    panel = entry.runtime_data
    health = [*(HealthSensor(panel, d) for d in HEALTH), RestartSensor(panel, RESTART)]
    async_add_entities(
        [ScreenSensor(panel, "screen"), RenderSensor(panel, "render"), *health, LastSeenSensor(panel, "last_seen")]
    )

    add_when_sent(entry, async_add_entities, False, ReadingSensor)
    added: set[str] = set()

    @callback
    def add_screen_state() -> None:  # @req HA-131: every panel since 2026-10-15 reports it in its health
        if "screen_state" not in added and wake.present(panel) is not None:
            added.add("screen_state")
            async_add_entities([ScreenStateSensor(panel, "screen_state")])

    entry.async_on_unload(panel.async_add_listener(add_screen_state))
    add_screen_state()

    @callback
    def add_woke_by() -> None:
        if not added and {"wake_src", "wake_allowed"} & set(panel.data.power or {}):
            added.add("woke_by")
            async_add_entities([WokeBySensor(panel, "woke_by")])

    entry.async_on_unload(panel.async_add_listener(add_woke_by))
    add_woke_by()


class ScreenSensor(PanelEntity, SensorEntity):
    """The id of the document on the glass, as the panel reported building it."""

    @property
    def native_value(self) -> str | None:
        return self.coordinator.data.screen


class RenderSensor(PanelEntity, SensorEntity):
    """The panel's last render report: built, or refused and why."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = RENDER_STATES
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> str | None:
        report = self.coordinator.data.report
        t = report and report.get("t")
        return t if t in RENDER_STATES else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        report = self.coordinator.data.report
        return {k: v for k, v in report.items() if k != "t"} if report else None


class HealthSensor(PanelEntity, SensorEntity):
    """One health value; unavailable while the panel is offline (its last will, or a stale health)."""

    entity_description: HealthDescription

    def __init__(self, panel: DisplayPanel, description: HealthDescription) -> None:
        super().__init__(panel, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        return super().available and self.coordinator.data.online is True

    @property
    def native_value(self) -> Any:
        return self.entity_description.value(self.coordinator.data)


class RestartSensor(HealthSensor):
    """When the panel booted: now minus its uptime, kept while each health agrees within BOOT_JITTER."""

    _boot: datetime | None = None
    _up_ms: int | None = None

    @property
    def native_value(self) -> datetime | None:
        up_ms = super().native_value
        # Any update writes the state; only a new health may move the boot, or it drifts with the clock.
        if up_ms is not None and up_ms != self._up_ms:
            boot = dt_util.utcnow() - timedelta(milliseconds=up_ms)
            if self._boot is None or abs(boot - self._boot) > BOOT_JITTER:
                self._boot = boot
        self._up_ms = up_ms
        return self._boot if up_ms is not None else None


class ReadingSensor(ReadingEntity, SensorEntity):
    """A reading with a number or a word for its value. @req HA-96"""

    def __init__(self, panel: DisplayPanel, wire: str) -> None:
        super().__init__(panel, wire)
        self._attr_state_class = self.reading.state_class
        self._attr_native_unit_of_measurement = self.reading.unit
        self._attr_suggested_unit_of_measurement = self.reading.shown_unit
        self._attr_suggested_display_precision = self.reading.precision
        self._attr_options = self.reading.options

    @property
    def native_value(self) -> Any:
        return self.value


class WokeBySensor(PanelEntity, SensorEntity):
    """What woke a sleeper last: the id of a declared source, else the panel's word (timer, key, first). @req HA-89"""

    @property
    def native_value(self) -> str | None:
        power = self.coordinator.data.power or {}
        value = power.get("wake_src") or power.get("wake")
        return value if isinstance(value, str) else None


class LastSeenSensor(PanelEntity, SensorEntity):
    """The panel's last live message, to the minute: what "not heard from since" counts from."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self) -> datetime | None:
        seen = self.coordinator.data.last_seen
        return seen.replace(second=0, microsecond=0) if seen else None


class ScreenStateSensor(PanelEntity, SensorEntity):
    """Whether the panel's screen is on, dimmed or off (up/health `present`). @req HA-131"""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = SCREEN_STATES

    @property
    def native_value(self) -> str | None:
        return {"active": "on", "dim": "dimmed", "off": "off"}.get(wake.present(self.coordinator) or "")
