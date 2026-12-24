"""Every reading a panel sends, as one table: what up/env measures and what up/power says of the battery. @req HA-96

A panel gets an entity when it first sends the reading, so it has none for a sensor it lacks. A second sensor of one
kind arrives as `<key>_2` (up to `_4`) and is its own entity, *Temperature 2*. A key the table lacks is ignored.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
import re
from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.components.sensor import SensorDeviceClass, SensorStateClass
from homeassistant.const import (
    LIGHT_LUX,
    PERCENTAGE,
    EntityCategory,
    UnitOfElectricCurrent,
    UnitOfElectricPotential,
    UnitOfLength,
    UnitOfPressure,
    UnitOfTemperature,
)
from homeassistant.core import callback
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LumiLangConfigEntry
from .entity import PanelEntity
from .panel import DisplayPanel, PanelData

try:
    from homeassistant.const import UnitOfRatio

    PARTS_PER_MILLION: str = UnitOfRatio.PARTS_PER_MILLION
except ImportError:  # an HA without UnitOfRatio, as 2026.2 (hacs.json's minimum)
    from homeassistant.const import CONCENTRATION_PARTS_PER_MILLION as PARTS_PER_MILLION

ORIENTATIONS = ["portrait", "landscape", "portrait_flipped", "landscape_flipped", "face_up", "face_down"]
SOURCE = re.compile(r"(?P<wire>.+?)(?:_(?P<source>[2-4]))?")
MEASUREMENT = SensorStateClass.MEASUREMENT


@dataclass(frozen=True, kw_only=True)
class Reading:
    """One row: the entity a reading becomes. tests/test_readings.py holds the names to the translation files."""

    key: str  # ends the entity's unique id: never changed once released
    english: str
    german: str
    binary: bool = False
    device_class: SensorDeviceClass | BinarySensorDeviceClass | None = None
    state_class: SensorStateClass | None = None
    unit: str | None = None
    shown_unit: str | None = None  # the unit Home Assistant shows at first, when not the panel's
    precision: int | None = None
    options: list[str] | None = None
    category: EntityCategory | None = None
    enabled: bool = True


TABLE: dict[str, Reading] = {
    # up/env (lumilang-firmware DEV-67), by the panel's own keys
    "temp_c": Reading(
        key="temperature",
        english="Temperature",
        german="Temperatur",
        device_class=SensorDeviceClass.TEMPERATURE,
        state_class=MEASUREMENT,
        unit=UnitOfTemperature.CELSIUS,
        precision=1,
    ),
    "rh": Reading(
        key="humidity",
        english="Humidity",
        german="Luftfeuchtigkeit",
        device_class=SensorDeviceClass.HUMIDITY,
        state_class=MEASUREMENT,
        unit=PERCENTAGE,
        precision=0,
    ),
    "hpa": Reading(
        key="pressure",
        english="Air pressure",
        german="Luftdruck",
        device_class=SensorDeviceClass.ATMOSPHERIC_PRESSURE,
        state_class=MEASUREMENT,
        unit=UnitOfPressure.HPA,
        precision=1,
    ),
    "co2_ppm": Reading(
        key="carbon_dioxide",
        english="Carbon dioxide",
        german="Kohlendioxid",
        device_class=SensorDeviceClass.CO2,
        state_class=MEASUREMENT,
        unit=PARTS_PER_MILLION,
        precision=0,
    ),
    "voc_index": Reading(  # an index without a unit: no device class fits
        key="voc_index",
        english="VOC index",
        german="VOC-Index",
        state_class=MEASUREMENT,
        precision=0,
    ),
    "lux": Reading(
        key="illuminance",
        english="Illuminance",
        german="Beleuchtungsstärke",
        device_class=SensorDeviceClass.ILLUMINANCE,
        state_class=MEASUREMENT,
        unit=LIGHT_LUX,
        precision=0,
    ),
    "light_pct": Reading(  # a photoresistor's share of its range, not lux: no device class fits
        key="light_level",
        english="Light level",
        german="Umgebungslicht",
        state_class=MEASUREMENT,
        unit=PERCENTAGE,
        precision=0,
    ),
    "presence": Reading(
        key="presence",
        english="Presence",
        german="Anwesenheit",
        binary=True,
        device_class=BinarySensorDeviceClass.OCCUPANCY,
    ),
    "distance_cm": Reading(
        key="distance",
        english="Distance to person",
        german="Abstand zur Person",
        device_class=SensorDeviceClass.DISTANCE,
        state_class=MEASUREMENT,
        unit=UnitOfLength.CENTIMETERS,
        precision=0,
    ),
    "moved": Reading(
        key="moving",
        english="Moving",
        german="In Bewegung",
        binary=True,
        device_class=BinarySensorDeviceClass.MOVING,
    ),
    "orientation": Reading(
        key="orientation",
        english="Orientation",
        german="Ausrichtung",
        device_class=SensorDeviceClass.ENUM,
        options=ORIENTATIONS,
    ),
    # up/power's `batt` (lumilang-firmware PWR-4, PWR-8), its keys after `battery.`. Only a board that can tell sends
    # one, so a panel that cannot see a fault never says there is none. @req HA-97
    "battery.pct": Reading(
        key="battery",
        english="Battery",
        german="Batterie",
        device_class=SensorDeviceClass.BATTERY,
        state_class=MEASUREMENT,
        unit=PERCENTAGE,
        precision=0,
    ),
    "battery.chg": Reading(
        key="charging",
        english="Charging",
        german="Lädt",
        binary=True,
        device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
    ),
    "battery.ext": Reading(
        key="usb_power",
        english="USB power",
        german="USB-Strom",
        binary=True,
        device_class=BinarySensorDeviceClass.PLUG,
    ),
    "battery.fault": Reading(
        key="charger_fault",
        english="Charger fault",
        german="Ladefehler",
        binary=True,
        device_class=BinarySensorDeviceClass.PROBLEM,
        category=EntityCategory.DIAGNOSTIC,
    ),
    "battery.mv": Reading(
        key="battery_voltage",
        english="Battery voltage",
        german="Batteriespannung",
        device_class=SensorDeviceClass.VOLTAGE,
        state_class=MEASUREMENT,
        unit=UnitOfElectricPotential.MILLIVOLT,
        shown_unit=UnitOfElectricPotential.VOLT,
        precision=2,
        category=EntityCategory.DIAGNOSTIC,
        enabled=False,
    ),
    "battery.ma": Reading(  # into the cell is above 0
        key="battery_current",
        english="Battery current",
        german="Batteriestrom",
        device_class=SensorDeviceClass.CURRENT,
        state_class=MEASUREMENT,
        unit=UnitOfElectricCurrent.MILLIAMPERE,
        precision=0,
        category=EntityCategory.DIAGNOSTIC,
        enabled=False,
    ),
}


def _is_number(raw: Any) -> bool:
    return isinstance(raw, int | float) and not isinstance(raw, bool)


def parse(wire: str) -> tuple[Reading, str | None] | None:
    """The row a key belongs to, and its source's number past the first; None for a key the table lacks."""
    match = SOURCE.fullmatch(wire)
    if match is None or (reading := TABLE.get(match["wire"])) is None:
        return None
    return reading, match["source"]


def value_of(reading: Reading, raw: Any) -> Any:
    """What the entity shows for `raw`; None when it is no value of this reading."""
    if reading.binary:
        return raw if isinstance(raw, bool) else None
    if reading.options is not None:
        return raw if raw in reading.options else None
    return raw if _is_number(raw) else None


def values(data: PanelData) -> dict[str, Any]:
    """Every value the panel last sent, by the table's keys (with `_2` to `_4`)."""
    return {**(data.env or {}), **{f"battery.{key}": raw for key, raw in (data.battery or {}).items()}}


def add_when_sent(
    entry: LumiLangConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    binary: bool,
    entity: Callable[[DisplayPanel, str], Entity],
) -> None:
    """Add each reading's entity with the first message that carries a value of it."""
    panel = entry.runtime_data
    added: set[str] = set()

    @callback
    def add_new() -> None:
        new = []
        for wire, raw in values(panel.data).items():
            if wire in added or (row := parse(wire)) is None or row[0].binary != binary:
                continue
            if value_of(row[0], raw) is not None:
                added.add(wire)
                new.append(entity(panel, wire))
        if new:
            async_add_entities(new)

    # The listener stays: one that removes itself is removed again at unload, which then fails.
    entry.async_on_unload(panel.async_add_listener(add_new))
    add_new()


class ReadingEntity(PanelEntity):
    """One reading; unavailable while the panel is offline or does not send it, so it never stays unknown."""

    def __init__(self, panel: DisplayPanel, wire: str) -> None:
        row = parse(wire)
        assert row is not None
        self.wire, (self.reading, source) = wire, row
        super().__init__(panel, f"{self.reading.key}_{source}" if source else self.reading.key)
        self._attr_translation_key = self.reading.key
        self._attr_translation_placeholders = {"source": f" {source}" if source else ""}
        self._attr_device_class = self.reading.device_class
        self._attr_entity_category = self.reading.category
        self._attr_entity_registry_enabled_default = self.reading.enabled

    @property
    def value(self) -> Any:
        return value_of(self.reading, values(self.coordinator.data).get(self.wire))

    @property
    def available(self) -> bool:
        if not super().available or self.coordinator.data.online is not True:
            return False
        return self.value is not None or (self.reading.key == "distance" and self._nobody(self.coordinator.data.env))

    @staticmethod
    def _nobody(env: Iterable[str] | None) -> bool:
        """A radar leaves the distance out while nobody is there, and still says so in `presence`."""
        return any(key.startswith("presence") for key in env or ())
