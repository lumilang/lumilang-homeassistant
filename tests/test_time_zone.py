"""The panel time contract (lumilang-interfaces HA-40): HA publishes the zone, retained, and the time only on events."""

from datetime import UTC, datetime, timedelta
import json

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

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


NOW = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)


async def test_the_time_goes_out_on_start_on_coming_online_and_hourly_never_retained(
    hass, mqtt_mock, entry, freezer
):
    freezer.move_to(NOW)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    tz = hass.config.time_zone
    assert _times(mqtt_mock) == [{"tz": tz, "posix": posix_rule(tz), "utc": NOW.timestamp()}], "HA starting the panel"
    fire(hass, "up/status", "online")  # live: the panel has just subscribed
    await hass.async_block_till_done()
    assert len(_times(mqtt_mock)) == 2, "the panel coming online"
    fire(hass, "up/status", "online", retain=True)  # the broker's kept copy is no event
    await hass.async_block_till_done()
    assert len(_times(mqtt_mock)) == 2
    for _ in range(59):  # never per minute
        freezer.tick(timedelta(minutes=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert len(_times(mqtt_mock)) == 2
    freezer.tick(timedelta(minutes=1, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(_times(mqtt_mock)) == 3, "once an hour"
    assert _times(mqtt_mock)[-1]["utc"] == (NOW + timedelta(hours=1, seconds=1)).timestamp()


async def test_a_panel_known_offline_is_sent_no_time(hass, mqtt_mock, panel_entry, freezer):
    fire(hass, "up/status", "offline")
    await hass.async_block_till_done()
    sent = len(_times(mqtt_mock))
    freezer.tick(timedelta(hours=1, seconds=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(_times(mqtt_mock)) == sent
