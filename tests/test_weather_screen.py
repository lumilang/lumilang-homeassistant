"""The e-paper weather screen (display-fleet HA-67): the pinned example, bound to a picked weather entity."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

from homeassistant.components.weather import WeatherEntityFeature
from homeassistant.core import SupportsResponse
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.lumilang import weather_screen
from custom_components.lumilang.bindings import BindingSet, parse_bindings
from custom_components.lumilang.const import DOMAIN

from .conftest import published

ROOT = Path(__file__).parent.parent


def test_the_example_is_the_pinned_one():
    """The three files are display-fleet's at the commit scripts/weather_screen.py records (REG-7)."""
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts/weather_screen.py"), "--check"], capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr


def test_it_is_bound_to_the_picked_entity_alone(hass):
    document, bindings, state = weather_screen.build(hass, "weather.town")
    text = json.dumps(bindings)
    assert "weather.home" not in text and "weather.town" in text
    assert "zone.home" in text  # the place is the home zone's, whatever weather entity is picked
    assert state == {"view": 0}  # the example's picture of a day is not shown before the entity answers
    assert document["id"] and parse_bindings(hass, bindings)


def test_a_non_weather_entity_is_refused(hass):
    with pytest.raises(Exception, match="is not a weather entity"):
        weather_screen.build(hass, "sensor.temperature")


def _daily() -> list[dict]:
    conds = ["partlycloudy", "rainy", "sunny", "partlycloudy", "cloudy"]
    return [
        {"datetime": f"2026-10-{5 + i:02d}T10:00:00+00:00", "condition": c, "temperature": 18 - i, "templow": 8 + i}
        for i, c in enumerate(conds)
    ]


def _hourly() -> list[dict]:
    out = []
    for k in range(24):
        h = 14 + k
        out.append(
            {
                "datetime": f"2026-10-{5 + h // 24:02d}T{h % 24:02d}:00:00+00:00",
                "temperature": 10 + (k if k < 12 else 24 - k),
                "precipitation": 2.0 if 6 <= k < 9 else 0,
                "precipitation_probability": 80 if 6 <= k < 9 else 0,
            }
        )
    return out


async def _weather(hass, freezer, language="en") -> list[str]:
    await hass.config.async_set_time_zone("Europe/Berlin")
    hass.config.language = language
    freezer.move_to("2026-10-05 14:20:00+00:00")
    hass.states.async_set(
        "weather.town",
        "cloudy",
        {
            "temperature": 12,
            "humidity": 64,
            "wind_speed": 12,
            "wind_speed_unit": "km/h",
            "friendly_name": "Wetterstation",
            "supported_features": WeatherEntityFeature.FORECAST_HOURLY | WeatherEntityFeature.FORECAST_DAILY,
            "precipitation_unit": "mm",
        },
    )
    hass.states.async_set("zone.home", "0", {"friendly_name": "Musterstadt"})
    asked: list[str] = []

    async def get_forecasts(call):
        asked.append(call.data["type"])
        rows = _hourly() if call.data["type"] == "hourly" else _daily()
        return {call.data["entity_id"]: {"forecast": rows}}

    hass.services.async_register("weather", "get_forecasts", get_forecasts, supports_response=SupportsResponse.ONLY)
    return asked


@pytest.mark.parametrize("language", ["en", "de"])
async def test_the_pinned_bindings_fill_the_document_from_a_weather_entity(hass, freezer, language):
    """Every key the pinned document reads is answered by the pinned bindings, the day halves from one scale."""
    asked = await _weather(hass, freezer, language)
    _doc, bindings, _state = weather_screen.build(hass, "weather.town")
    bs = BindingSet(hass, parse_bindings(hass, bindings), lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    bs.async_stop()
    assert sorted(asked) == ["daily", "hourly"]
    values = bs.values
    assert set(bindings) <= set(values)
    assert values["place"] == "Musterstadt" and values["temp"] == "12°"
    for key in ("hp_a", "hp_b", "hr_a", "hr_b", "ht_a", "ht_b"):
        assert len(values[key]) == 12, key
    assert max(values["hp_a"] + values["hp_b"]) == 100  # the day's warmest hour tops the one scale
    assert any(values["hr_a"] + values["hr_b"])  # the rain hours are bars
    assert values["htitle"] == ("Nächste 24 Stunden" if language == "de" else "Next 24 hours")


async def test_the_service_shows_it_on_a_panel(hass, mqtt_mock, panel_entry, freezer):
    await _weather(hass, freezer)
    panel = panel_entry.runtime_data
    await hass.services.async_call(
        DOMAIN, "show_weather", {"device_id": panel.device_id, "entity_id": "weather.town"}, blocking=True
    )
    await hass.async_block_till_done()
    doc = json.loads(published(mqtt_mock, "dn/lumilang/doc")[-1][0])
    assert doc["id"] == weather_screen.build(hass, "weather.town")[0]["id"]
    state = json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])
    assert state["place"] == "Musterstadt" and len(state["hp_a"]) == 12


async def test_the_service_refuses_other_entities(hass, mqtt_mock, panel_entry):
    with pytest.raises(Exception, match="weather"):
        await hass.services.async_call(
            DOMAIN,
            "show_weather",
            {"device_id": panel_entry.runtime_data.device_id, "entity_id": "sensor.t"},
            blocking=True,
        )


async def test_the_screen_options_offer_it(hass, mqtt_mock, panel_entry, freezer):
    await _weather(hass, freezer)
    result = await hass.config_entries.options.async_init(panel_entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "screen"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"template": "weather"})
    assert result["step_id"] == "entities"
    assert "title" not in result["data_schema"].schema  # one entity, no title
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"entity": "weather.town"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert panel_entry.options["template"] == "weather" and panel_entry.options["entity"] == "weather.town"
    assert panel_entry.runtime_data.screen["bindings"]["cond"]["entity_id"] == "weather.town"
