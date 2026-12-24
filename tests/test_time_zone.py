"""The panel time contract (display-fleet HA-40): HA publishes the zone, retained, and never a time."""

import json

import pytest

from custom_components.lumilang.timezone import posix_rule

from .conftest import published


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
    return [(json.loads(p), r) for p, r in published(mqtt_mock, "dn/config/time")]


async def test_a_panel_is_told_the_zone_and_each_change_of_it(hass, mqtt_mock, panel_entry):
    tz = hass.config.time_zone
    assert _sent(mqtt_mock) == [({"tz": tz, "posix": posix_rule(tz)}, True)]
    await hass.config.async_update(time_zone="Europe/Berlin")
    await hass.async_block_till_done()
    assert _sent(mqtt_mock)[-1] == ({"tz": "Europe/Berlin", "posix": "CET-1CEST,M3.5.0,M10.5.0/3"}, True)
    await hass.config.async_update(location_name="elsewhere")  # the zone did not change: nothing sent
    await hass.async_block_till_done()
    assert len(_sent(mqtt_mock)) == 2
