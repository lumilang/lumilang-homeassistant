"""The vacuum and lawn mower (display-fleet HA-75): state and battery as texts, the 2x2 tile, and the keys."""

from __future__ import annotations

import json
import os
from pathlib import Path

from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.translation import async_get_translations
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import voluptuous as vol

from custom_components.lumilang import display as displays, robot
from custom_components.lumilang.bindings import BindingSet, parse_bindings
from custom_components.lumilang.panel import ACTIONS_SCHEMA, action_scripts
from custom_components.lumilang.spec import compile_spec
from custom_components.lumilang.tiles import TEXTS, Entity

from .test_spec import CTX, _ok

GOLDEN = Path(__file__).parent / "golden" / "vacuum.robot.2x2.json"
GLASSES = [
    displays.Display(480, 320, 165, nodes=200),
    displays.Display(800, 480, 133, nodes=200),
    displays.Display(320, 240, 167),
    displays.Display(466, 466, 326, "round", nodes=200),
    displays.Display(240, 240, 188, "round"),
    displays.Display(400, 300, 119, color="bwr"),
]
VACUUM_ALL = 8192 | 4 | 16


def _bindings(hass, eid="vacuum.robot", parts=robot.PARTS, **extra):
    return parse_bindings(hass, {f"r.{p}": {"vacuum": eid, "part": p, **extra} for p in parts})


async def _values(hass, **extra):
    bs = BindingSet(hass, _bindings(hass, **extra), lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    bs.async_stop()
    return bs.values


async def _homes_word(hass, state: str) -> str:
    """HA's English word for a vacuum state. The translation cache is shared between tests (the plugin's
    translations_once), so a test loads it itself and never relies on it being empty or full."""
    found = await async_get_translations(hass, "en", "entity_component", {"vacuum"})
    return found.get(f"component.vacuum.entity_component._.state.{state}") or state.capitalize()


async def test_the_state_is_in_homes_words_and_the_battery_comes_from_the_robot_itself(hass):  # @req HA-75
    hass.states.async_set("vacuum.robot", "returning", {"battery_level": 87.4})
    word = await _homes_word(hass, "returning")
    assert await _values(hass) == {"r.state": word, "r.battery": "87%"}


async def test_a_named_battery_entity_wins_over_the_attribute(hass):  # @req HA-75
    hass.states.async_set("vacuum.robot", "docked", {"battery_level": 10})
    hass.states.async_set("sensor.robot_battery", "64")
    assert (await _values(hass, battery_entity="sensor.robot_battery"))["r.battery"] == "64%"


async def test_a_battery_sensor_on_the_robots_device_is_found_without_being_named(hass):  # @req HA-75
    entry = MockConfigEntry(domain="test")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("test", "1")})
    registry = er.async_get(hass)
    registry.async_get_or_create("lawn_mower", "test", "m", suggested_object_id="mower", device_id=device.id)
    registry.async_get_or_create(
        "sensor", "test", "b", suggested_object_id="mower_battery", device_id=device.id, original_device_class="battery"
    )
    registry.async_get_or_create("sensor", "test", "t", suggested_object_id="mower_temp", device_id=device.id)
    hass.states.async_set("lawn_mower.mower", "mowing")
    hass.states.async_set("sensor.mower_battery", "41")
    hass.states.async_set("sensor.mower_temp", "88")
    bs = BindingSet(hass, _bindings(hass, "lawn_mower.mower"), lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    assert bs.values == {"r.state": "Mowing", "r.battery": "41%"}
    bs.async_stop()


@pytest.mark.parametrize("level", [None, "unknown", "unavailable", "abc", "-3", "140", "nan"])
async def test_no_battery_or_one_that_is_no_percentage_reads_a_dash(hass, level):  # @req HA-75
    hass.states.async_set("vacuum.robot", "docked")
    if level is not None:
        hass.states.async_set("sensor.robot_battery", level)
    assert (await _values(hass, battery_entity="sensor.robot_battery"))["r.battery"] == "–"


@pytest.mark.parametrize("state", [None, "unavailable", "unknown"])
async def test_a_robot_that_is_gone_or_has_no_state_reads_it_in_home_assistants_words(hass, state):  # @req HA-75
    if state:
        hass.states.async_set("vacuum.robot", state, {"battery_level": 50})
    assert await _values(hass) == {"r.state": TEXTS["not_found" if state is None else state], "r.battery": "–"}


async def test_a_state_event_reads_at_once(hass):  # @req HA-75
    hass.states.async_set("vacuum.robot", "docked", {"battery_level": 100})
    bs = BindingSet(hass, _bindings(hass), lambda _d: None)
    bs.async_start()
    await hass.async_block_till_done()
    for state, level in (("cleaning", 98), ("returning", 20)):
        hass.states.async_set("vacuum.robot", state, {"battery_level": level})
        await hass.async_block_till_done()
        assert bs.values == {"r.state": await _homes_word(hass, state), "r.battery": f"{level}%"}
    bs.async_stop()


def test_a_binding_says_in_plain_words_what_is_wrong():  # @req HA-75
    with pytest.raises(vol.Invalid, match="a robot takes battery_entity, not count"):
        parse_bindings(None, {"r.x": {"vacuum": "vacuum.robot", "count": 2}})
    with pytest.raises(vol.Invalid):
        parse_bindings(None, {"r.x": {"vacuum": "light.kitchen"}})
    with pytest.raises(vol.Invalid):
        parse_bindings(None, {"r.x": {"vacuum": "vacuum.robot", "battery_entity": "light.kitchen"}})
    assert parse_bindings(None, {"r.x": {"vacuum": "lawn_mower.mower"}})[0].subject == "lawn_mower.mower"


def _robot(domain, features, **attrs):
    eid = f"{domain}.robot"
    return eid, {
        eid: Entity(eid, "Robot", attributes={"friendly_name": "Robot", "supported_features": features, **attrs})
    }


def _compile(eid, entities, glass=GLASSES[0], **tile):
    ctx = type(CTX)(CTX.entities | entities, CTX.translations, CTX.temp_unit)
    return compile_spec({"tiles": [{"entity": eid, "size": "2x2", **tile}]}, glass, ctx)


@pytest.mark.parametrize("domain", ["vacuum", "lawn_mower"])
@pytest.mark.parametrize("glass", GLASSES)
def test_a_robots_2x2_tile_is_two_texts_and_a_tone_with_a_key_each_on_a_touch_glass(domain, glass):  # @req HA-75
    eid, entities = _robot(domain, 7 if domain == "lawn_mower" else VACUUM_ALL)
    screen = _compile(eid, entities, glass)
    _ok(screen)
    if glass.shape == "round":  # three 9 mm keys and their gaps are wider than either round face's tile: the 1x1 tile
        assert "t0.battery" not in screen["bindings"]
        return
    assert set(screen["bindings"]) == {"t0.state", "t0.battery", "t0.tone"}
    assert set(screen["actions"]) == ({"t0.go", "t0.stop", "t0.dock"} if glass.touch else set())


@pytest.mark.parametrize("glass", GLASSES)
def test_a_robot_with_no_key_to_offer_is_the_card_on_every_glass_round_too(glass):  # @req HA-75
    eid, entities = _robot("lawn_mower", 0)
    screen = _compile(eid, entities, glass)
    _ok(screen)
    assert set(screen["bindings"]) == {"t0.state", "t0.battery", "t0.tone"} and not screen["actions"]


@pytest.mark.parametrize(
    ("domain", "features", "services"),
    [
        ("vacuum", VACUUM_ALL, {"go": "vacuum.start", "stop": "vacuum.pause", "dock": "vacuum.return_to_base"}),
        ("lawn_mower", 7, {"go": "lawn_mower.start_mowing", "stop": "lawn_mower.pause", "dock": "lawn_mower.dock"}),
    ],
)
async def test_each_domain_calls_its_own_services_and_a_key_for_the_state_it_is_in_calls_nothing(
    hass, domain, features, services
):  # @req HA-75
    eid, entities = _robot(domain, features)
    screen = _compile(eid, entities)
    asked = []

    async def record(call):
        asked.append(call.service)

    for service in services.values():
        hass.services.async_register(domain, service.split(".")[1], record)
    scripts = action_scripts(hass, ACTIONS_SCHEMA(screen["actions"]), "test")
    idle = {"vacuum": "idle", "lawn_mower": "error"}[domain]
    for verb, service in services.items():
        asked.clear()
        hass.states.async_set(eid, idle)
        await scripts[f"t0.{verb}"].async_run({})
        await hass.async_block_till_done()
        assert asked == [service.split(".")[1]]
    done = {"go": robot.KEYS[domain][0][3][0], "stop": "paused", "dock": "docked"}
    for verb in services:  # the key for the state it is already in: nothing, so a second tap changes nothing
        asked.clear()
        hass.states.async_set(eid, done[verb])
        await scripts[f"t0.{verb}"].async_run({})
        await hass.async_block_till_done()
        assert asked == []


def test_a_robot_that_does_nothing_a_key_stands_for_or_a_glass_without_touch_has_no_keys():  # @req HA-75
    eid, entities = _robot("vacuum", 0)
    assert not _compile(eid, entities)["actions"]
    eid, entities = _robot("vacuum", 8192)
    screen = _compile(eid, entities)
    assert set(screen["actions"]) == {"t0.go"} and '"no_stop": 1' in json.dumps(screen["document"])
    assert not _compile(eid, entities, tap="none")["actions"]


def test_a_vacuum_keeps_its_2x1_tile_and_features_can_turn_the_card_off():  # @req HA-75
    eid, entities = _robot("vacuum", VACUUM_ALL)
    for spec in ({"size": "2x1"}, {"features": []}):
        screen = _compile(eid, entities, **spec)
        assert "robot_card" not in json.dumps(screen["document"]) and "t0.battery" not in screen["bindings"]


def test_robot_golden():
    """The 3.5" 2x2 vacuum tile with its keys; UPDATE_GOLDEN=1 rewrites it after a deliberate change."""
    eid, entities = _robot("vacuum", VACUUM_ALL)
    screen = _compile(eid, entities)
    got = {k: screen[k] for k in ("document", "bindings", "actions", "state")}
    if os.environ.get("UPDATE_GOLDEN"):
        GOLDEN.write_text(json.dumps(got, indent=1, ensure_ascii=False, sort_keys=True) + "\n")
    assert got == json.loads(GOLDEN.read_text())
