"""Every reading a panel sends becomes one entity, only on a panel that sends it (readings.py). @req HA-96

The up/env payloads are the ones the firmware writes (lumilang-firmware panel/test: test_reading.c, test_adc_light.c,
test_coprocessor_readings.c, and its radar plugin's test).
"""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
import pytest

from custom_components.lumilang import readings
from custom_components.lumilang.const import DOMAIN

from .conftest import fire

COMPONENT = Path(__file__).resolve().parent.parent / "custom_components" / "lumilang"
ALL = {
    "temp_c": 25.0,
    "temp_c_2": -10.0,
    "rh": 50.0,
    "lux": 3.36,
    "light_pct": 37,
    "hpa": 1013.25,
    "presence": True,
    "distance_cm": 300,
    "moved": False,
    "orientation": "landscape_flipped",
    "co2_ppm": 420,
    "voc_index": 100,
}


def _state(hass, name: str) -> str | None:
    """The state of the panel's sensor or binary sensor `name`; None when there is none."""
    found = [hass.states.get(f"{platform}.kitchen_panel_{name}") for platform in ("sensor", "binary_sensor")]
    return next((state.state for state in found if state), None)


async def _send(hass, env: dict | str, retain: bool = False) -> None:
    fire(hass, "up/env", env, retain=retain)
    await hass.async_block_till_done()


@pytest.fixture
async def online(hass, panel_entry):
    fire(hass, "up/status", "online", retain=True)
    await hass.async_block_till_done()
    return panel_entry


@pytest.mark.parametrize(
    ("file", "language"),
    [("strings.json", "english"), ("translations/en.json", "english"), ("translations/de.json", "german")],
)
def test_the_translation_files_say_the_tables_names(file, language):
    entities = json.loads((COMPONENT / file).read_text("utf-8"))["entity"]
    for reading in readings.TABLE.values():
        strings = entities["binary_sensor" if reading.binary else "sensor"][reading.key]
        assert strings["name"] == getattr(reading, language) + "{source}"
        assert set(strings.get("state", ())) == set(reading.options or ())


def test_no_two_entities_of_a_panel_share_a_name():
    for file in ("en", "de"):
        entities = json.loads((COMPONENT / "translations" / f"{file}.json").read_text("utf-8"))["entity"]
        names = [text["name"] for platform in entities.values() for text in platform.values()]
        assert len(names) == len(set(names)), sorted(name for name in names if names.count(name) > 1)


async def test_each_key_sent_becomes_one_entity(hass, online):
    await _send(hass, ALL)
    got = {}
    for state in hass.states.async_all(["sensor", "binary_sensor"]):
        attributes = state.attributes
        got[state.entity_id] = (
            state.state,
            attributes["friendly_name"].removeprefix("Kitchen panel "),
            attributes.get("device_class"),
            attributes.get("unit_of_measurement"),
            attributes.get("state_class"),
        )
    want = {
        "sensor.kitchen_panel_temperature": ("25.0", "Temperature", "temperature", "°C", "measurement"),
        "sensor.kitchen_panel_temperature_2": ("-10.0", "Temperature 2", "temperature", "°C", "measurement"),
        "sensor.kitchen_panel_humidity": ("50.0", "Humidity", "humidity", "%", "measurement"),
        "sensor.kitchen_panel_illuminance": ("3.36", "Illuminance", "illuminance", "lx", "measurement"),
        "sensor.kitchen_panel_light_level": ("37", "Light level", None, "%", "measurement"),
        "sensor.kitchen_panel_air_pressure": ("1013.25", "Air pressure", "atmospheric_pressure", "hPa", "measurement"),
        "binary_sensor.kitchen_panel_presence": ("on", "Presence", "occupancy", None, None),
        "sensor.kitchen_panel_distance_to_person": ("300", "Distance to person", "distance", "cm", "measurement"),
        "binary_sensor.kitchen_panel_moving": ("off", "Moving", "moving", None, None),
        "sensor.kitchen_panel_orientation": ("landscape_flipped", "Orientation", "enum", None, None),
        "sensor.kitchen_panel_carbon_dioxide": ("420", "Carbon dioxide", "carbon_dioxide", "ppm", "measurement"),
        "sensor.kitchen_panel_voc_index": ("100", "VOC index", None, None, "measurement"),
    }
    assert {entity: got.get(entity) for entity in want} == want
    others = {"screen", "last_render", "firmware", "free_heap", "last_restart", "last_seen", "online"}
    assert {entity.split("kitchen_panel_")[1] for entity in got.keys() - want.keys()} == others


async def test_a_panel_gets_only_what_it_sends(hass, online):
    await _send(hass, {"light_pct": 0})  # a dark room is a reading
    assert _state(hass, "light_level") == "0"
    assert [_state(hass, name) for name in ("illuminance", "temperature", "humidity")] == [None] * 3
    await _send(
        hass, {"light_pct": 5, "soil_pct": 3, "temp_c_9": 1, "temp_c": "warm", "presence": 1, "orientation": "up"}
    )
    assert _state(hass, "light_level") == "5"
    assert [_state(hass, name) for name in ("temperature", "temperature_9", "presence", "orientation")] == [None] * 4
    assert not [entity for entity in hass.states.async_entity_ids() if "soil" in entity]


async def test_a_reading_that_stops_is_unavailable_and_comes_back(hass, online):
    await _send(hass, {"temp_c": 21.5, "rh": 40.0})
    await _send(hass, {"rh": 41.0})  # the thermometer stopped answering
    assert (_state(hass, "temperature"), _state(hass, "humidity")) == (STATE_UNAVAILABLE, "41.0")
    await _send(hass, "not json")
    assert _state(hass, "humidity") == "41.0"
    await _send(hass, {})  # the panel's last sensor is gone
    assert _state(hass, "humidity") == STATE_UNAVAILABLE
    await _send(hass, {"temp_c": 22.0, "rh": 41.0})
    assert _state(hass, "temperature") == "22.0"


async def test_the_distance_is_unknown_only_while_nobody_is_there(hass, online):
    await _send(hass, {"distance_cm": 300, "presence": True})
    await _send(hass, {"presence": False})
    assert (_state(hass, "distance_to_person"), _state(hass, "presence")) == (STATE_UNKNOWN, "off")
    await _send(hass, {"temp_c": 21.0})  # the radar is gone
    assert (_state(hass, "distance_to_person"), _state(hass, "presence")) == (STATE_UNAVAILABLE, STATE_UNAVAILABLE)


async def test_readings_are_unavailable_until_the_panel_is_heard_and_once_it_is_offline(hass, panel_entry):
    await _send(hass, {"lux": 12.0, "moved": True}, retain=True)  # what the broker kept is not now
    assert (_state(hass, "illuminance"), _state(hass, "moving")) == (STATE_UNAVAILABLE, STATE_UNAVAILABLE)
    for status, want in (("online", ("12.0", "on")), ("offline", (STATE_UNAVAILABLE, STATE_UNAVAILABLE))):
        fire(hass, "up/status", status)
        await hass.async_block_till_done()
        assert (_state(hass, "illuminance"), _state(hass, "moving")) == want


async def test_a_panel_that_sent_readings_reloads_and_is_removed(hass, online):
    fire(hass, "up/power", {"v": 1, "mode": "off", "interval_s": 0, "wake_src": "timer", "batt": {"pct": 64, "ma": 12}})
    await _send(hass, ALL)
    assert _state(hass, "woke_by") == "timer"
    assert await hass.config_entries.async_unload(online.entry_id)
    assert await hass.config_entries.async_setup(online.entry_id)
    fire(hass, "up/status", "online", retain=True)
    await _send(hass, {"temp_c": 20.0})
    assert _state(hass, "temperature") == "20.0"
    assert await hass.config_entries.async_remove(online.entry_id)


async def test_an_update_keeps_what_a_panel_measures_and_drops_what_it_never_did(hass, mqtt_mock, entry):
    """Before 1.3 one up/env message, whatever it held, added both climate entities."""
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(entry, minor_version=2)
    registry = er.async_get(hass)
    old = {
        key: registry.async_get_or_create(
            "sensor", DOMAIN, f"disp-b2_{key}", config_entry=entry, suggested_object_id=f"kitchen_panel_{key}"
        )
        for key in ("temperature", "humidity", "last_seen")
    }
    registry.async_update_entity(old["temperature"].entity_id, new_entity_id="sensor.my_own_id", name="Cooker")
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.minor_version == 3
    fire(hass, "up/status", "online", retain=True)
    await _send(hass, {"temp_c": 21.5}, retain=True)
    back = registry.async_get("sensor.my_own_id")
    assert back is not None and (back.id, back.unique_id, back.name) == (
        old["temperature"].id,
        "disp-b2_temperature",
        "Cooker",
    )
    assert hass.states.get("sensor.my_own_id").state == "21.5"
    assert registry.async_get(old["humidity"].entity_id) is None
    assert registry.async_get(old["last_seen"].entity_id).id == old["last_seen"].id

    assert await hass.config_entries.async_reload(entry.entry_id)  # once: a later start takes nothing away
    await hass.async_block_till_done()
    assert registry.async_get("sensor.my_own_id") is not None


async def test_a_reading_first_sent_in_a_room_gets_the_id_its_siblings_have(hass, online):
    """An entity id stays with the person's automations, so the room is never put in front of the panel's name."""
    room = ar.async_get(hass).async_create("Kitchen")
    dr.async_get(hass).async_update_device(online.runtime_data.device_id, area_id=room.id)
    fire(hass, "up/power", {"v": 1, "mode": "off", "interval_s": 0, "wake_src": "timer", "batt": {"pct": 64}})
    fire(hass, "up/out", {"v": 1, "out": {"relay1": {"k": "relay", "on": True, "boot": "off", "start": "off"}}})
    await _send(hass, {"temp_c": 21.5, "temp_c_2": 4.0, "presence": True})
    entries = er.async_entries_for_config_entry(er.async_get(hass), online.entry_id)
    ids = {entry.entity_id.split(".")[1] for entry in entries}
    assert {"kitchen_panel_screen", "kitchen_panel_temperature", "kitchen_panel_temperature_2"} <= ids
    assert {"kitchen_panel_presence", "kitchen_panel_battery", "kitchen_panel_woke_by"} <= ids
    assert not [name for name in ids if not name.startswith("kitchen_panel_")]
