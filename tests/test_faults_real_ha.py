"""Faults found by using the integration in a real Home Assistant 2026.12 (R-ha-real-check). @req HA-240"""

from __future__ import annotations

from types import SimpleNamespace
from typing import ClassVar

from custom_components.lumilang.spec import device_entry_ids, ours


class _Device2612:
    """A device as Home Assistant 2026.12 hands it out: reading the set it deprecated logs a warning."""

    config_entry_id = "entry-a"

    @property
    def config_entries(self):
        raise AssertionError("DeviceEntry.config_entries is deprecated")


class _Device20262:
    config_entries: ClassVar[set[str]] = {"entry-a", "entry-b"}


def test_device_entries_read_without_the_deprecated_set():
    assert device_entry_ids(_Device2612()) == {"entry-a"}
    assert device_entry_ids(_Device20262()) == {"entry-a", "entry-b"}


def test_ours_asks_the_entry_of_the_device():
    asked = []
    hass = SimpleNamespace(
        config_entries=SimpleNamespace(async_get_entry=lambda i: asked.append(i) or SimpleNamespace(domain="lumilang"))
    )
    entity = SimpleNamespace(platform="other")
    assert ours(hass, entity, _Device2612()) is True and asked == ["entry-a"]


def _build(entity_id, dpi, **attrs):
    from custom_components.lumilang import tiles

    e = tiles.Entity(entity_id, "Outside Humidity", None, None, attrs, "54")
    return tiles.Build("t0", e, "1x1", 30.0, e.name, "mdi:water-percent", dpi=dpi)


def test_a_one_row_reading_and_clock_that_do_not_fit_the_glass_leave_out_what_does_not(  # @req HA-240
):
    """At 96 dpi a one-row tile holds 34 px: the big value under a name, and the date under the time, were cut off."""
    from custom_components.lumilang import tiles

    for dpi, reading, clock in (
        (96, "readout", "clock_time"),
        (100, "readout", "clock_time"),
        (104, "reading", "clock"),
        (165, "reading", "clock"),
    ):
        humidity = tiles.sensor(_build("sensor.humidity", dpi, unit_of_measurement="%"), 1)
        assert humidity.node["type"] == reading, dpi
        assert tiles.clock(_build("", dpi), 1).node["type"] == clock, dpi
        # a wider tile is two rows high: the big value is never dropped there
        tall = _build("sensor.humidity", dpi, unit_of_measurement="%")
        tall.size = "2x2"
        assert tiles.sensor(tall, 2).node["type"] != "readout", dpi


def test_the_one_row_room_the_tiles_assume_is_the_grids():  # @req HA-240
    from custom_components.lumilang import spec, tiles

    assert tiles.ROW_INNER_MM == spec.ROW_H - 2 * spec.TILE_PAD
