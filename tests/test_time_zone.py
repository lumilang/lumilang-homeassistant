"""The panel time contract (lumilang-interfaces HA-40): HA publishes the zone, retained, and the time only on events."""

from datetime import timedelta
import json
import time

from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang.panel import CLOCK_EVERY
from custom_components.lumilang.timezone import posix_rule

from .conftest import fire, published


@pytest.mark.parametrize(
    ("tz", "rule"),
    [
        ("Europe/Berlin", "CET-1CEST,M3.5.0,M10.5.0/3"),
        ("UTC", "UTC0"),
        ("America/New_York", "EST5EDT,M3.2.0,M11.1.0"),
        ("Nowhere/Land", None),
        ("../etc/passwd", None),
    ],
)
def test_a_zone_is_its_tzif_footer(tz, rule):
    assert posix_rule(tz) == rule


def _sent(mqtt_mock) -> list:
    return [(json.loads(p), r) for p, r in published(mqtt_mock, "dn/config/time") if r]


def _times(mqtt_mock) -> list:
    """The not-retained messages: each carries the time."""
    return [json.loads(p) for p, r in published(mqtt_mock, "dn/config/time") if not r]


async def test_a_panel_is_told_the_zone_and_each_change_of_it(hass, mqtt_mock, panel_entry):
    tz = hass.config.time_zone
    assert _sent(mqtt_mock) == [({"tz": tz, "posix": posix_rule(tz)}, True)]
    await hass.config.async_update(time_zone="Europe/Berlin")
    await hass.async_block_till_done()
    assert _sent(mqtt_mock)[-1] == ({"tz": "Europe/Berlin", "posix": "CET-1CEST,M3.5.0,M10.5.0/3"}, True)
    await hass.config.async_update(location_name="elsewhere")  # the zone did not change: nothing sent
    await hass.async_block_till_done()
    assert len(_sent(mqtt_mock)) == 2


async def test_the_time_goes_out_on_start_on_coming_online_and_hourly_never_retained(hass, mqtt_mock, entry):
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    tz = hass.config.time_zone
    (first,) = _times(mqtt_mock)
    assert first["tz"] == tz and first["posix"] == posix_rule(tz), "HA starting the panel"
    assert abs(first["utc"] - time.time()) < 5, "with HA's own time"
    fire(hass, "up/status", "online")  # live: the panel has just subscribed
    await hass.async_block_till_done()
    assert len(_times(mqtt_mock)) == 2, "the panel coming online"
    fire(hass, "up/status", "online", retain=True)  # the broker's kept copy is no event
    await hass.async_block_till_done()
    assert len(_times(mqtt_mock)) == 2
    for minute in range(1, 60):  # never per minute
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(minutes=minute))
        await hass.async_block_till_done(wait_background_tasks=True)
    assert len(_times(mqtt_mock)) == 2
    assert timedelta(hours=1) == CLOCK_EVERY
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=1, seconds=1))
    await hass.async_block_till_done(wait_background_tasks=True)  # a timer's job runs as a background task
    assert len(_times(mqtt_mock)) == 3, "once an hour"


async def test_a_panel_known_offline_is_sent_no_time(hass, mqtt_mock, panel_entry):
    fire(hass, "up/status", "offline")
    await hass.async_block_till_done()
    sent = len(_times(mqtt_mock))
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(hours=1, seconds=1))
    await hass.async_block_till_done(wait_background_tasks=True)  # a timer's job runs as a background task
    assert len(_times(mqtt_mock)) == sent


async def test_a_panel_back_after_a_power_cut_is_told_the_time_once(hass, mqtt_mock, panel_entry):
    """It may have no time server: without this its clock stays empty for up to an hour."""
    fire(hass, "up/status", "offline")
    await hass.async_block_till_done()
    sent = len(_times(mqtt_mock))
    fire(hass, "up/status", "online", retain=True)  # the broker's kept copy is no event
    await hass.async_block_till_done()
    assert len(_times(mqtt_mock)) == sent
    fire(hass, "up/status", "offline")
    fire(hass, "up/status", "online")
    await hass.async_block_till_done()
    assert len(_times(mqtt_mock)) == sent + 1
