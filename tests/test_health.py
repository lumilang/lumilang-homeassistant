"""Health entities follow up/health, unavailable while offline (HA-64); what a panel measures is test_readings.py."""

from __future__ import annotations

from datetime import timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.util import dt as dt_util

from .conftest import fire

FIRMWARE = "sensor.kitchen_panel_firmware"
HEAP = "sensor.kitchen_panel_free_heap"
RESTART = "sensor.kitchen_panel_last_restart"


def _states(hass) -> list[str]:
    return [hass.states.get(e).state for e in (FIRMWARE, HEAP, RESTART)]


async def test_each_follows_up_health(hass, panel_entry, freezer: FrozenDateTimeFactory):
    fire(hass, "up/status", "online", retain=True)
    fire(hass, "up/health", {"version": "1.2.0", "up_ms": 90_000, "heap": 102_400})
    await hass.async_block_till_done()
    boot = (dt_util.utcnow() - timedelta(seconds=90)).replace(microsecond=0).isoformat()
    assert _states(hass) == ["1.2.0", "100.0", boot]
    assert hass.states.get(HEAP).attributes["unit_of_measurement"] == "KiB"

    freezer.tick(timedelta(seconds=61))
    fire(hass, "up/health", {"version": "1.2.0", "up_ms": 150_000, "heap": 51_200})
    await hass.async_block_till_done()
    assert _states(hass) == ["1.2.0", "50.0", boot]  # the same boot, its health a second late

    freezer.tick(timedelta(seconds=120))
    fire(hass, "up/lumilang/report", {"t": "built", "id": "d"})  # any other update leaves the boot alone
    await hass.async_block_till_done()
    assert _states(hass)[2] == boot

    fire(hass, "up/health", {"version": "1.3.0", "up_ms": 2_000, "heap": 99_000})
    await hass.async_block_till_done()
    assert _states(hass)[0] == "1.3.0"
    assert _states(hass)[2] == (dt_util.utcnow() - timedelta(seconds=2)).replace(microsecond=0).isoformat()


async def test_unavailable_when_the_last_will_fires(hass, panel_entry):
    fire(hass, "up/status", "online", retain=True)
    fire(hass, "up/health", {"version": "1.2.0", "up_ms": 5, "heap": 1024})
    await hass.async_block_till_done()
    assert "unavailable" not in _states(hass)
    fire(hass, "up/status", "offline")  # the last will, delivered live
    await hass.async_block_till_done()
    assert _states(hass) == ["unavailable"] * 3


async def test_a_retained_health_alone_is_not_now(hass, panel_entry):
    fire(hass, "up/health", {"version": "1.2.0", "up_ms": 5, "heap": 1024}, retain=True)
    await hass.async_block_till_done()
    assert _states(hass) == ["unavailable"] * 3


async def test_firmware_from_the_announce_until_a_health_names_it(hass, panel_entry):
    fire(hass, "up/status", "online", retain=True)
    fire(hass, "up/health", {"up_ms": 5})
    await hass.async_block_till_done()
    assert _states(hass) == ["0.9.1", "unknown", _states(hass)[2]]
