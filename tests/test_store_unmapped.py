"""An input of a store design nobody connected (HA-76): the panel gets it as missing, never as the design's sample
value, whichever release installed the design; the store's own preview keeps the samples."""

from __future__ import annotations

from datetime import timedelta
import json
from pathlib import Path

from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang.files import FILES, SCREENS_DIR

from .fake_store import ITEM, OLD_VERSION, VERSION

TEMP = {"device_class": "temperature", "unit_of_measurement": "\u00b0C"}
THIRD = "7a3b4c5d-6e7f-4081-9ba2-b3c4d5e6f708"


@pytest.fixture
def sent(mqtt_mock):
    """What the panel holds: the state it was sent last, and every change after it merged in."""

    def held():
        state = {}
        for call in mqtt_mock.async_publish.call_args_list:
            topic, payload = call.args[0], call.args[1]
            if topic == "disp/disp-b2/dn/lumilang/state":
                state = json.loads(payload)
            elif topic == "disp/disp-b2/dn/lumilang/patch":
                state |= json.loads(payload)
        return state

    return held


async def _settle(hass):
    """Past the wait a change is gathered in before it is sent."""
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=5))
    await hass.async_block_till_done()


async def _install(env, version=OLD_VERSION, **more):
    got = await env.ws("designs/store_install", item=ITEM, version=version, panel_id="disp-b2", name="Weather", **more)
    assert got["success"] and got["result"]["shown"], got
    return got["result"]


def _texts(*keys):
    children = [{"type": "label", "id": f"t{at}", "text": f"{{{key}}}"} for at, key in enumerate(keys)]
    return {"lumilang": 1, "id": "weather", "root": {"type": "col", "id": "s", "children": children}}


async def test_an_input_without_an_entity_is_sent_as_missing(hass, store_env, sent):
    got = await _install(store_env)
    assert got["unmapped"] == ["outdoor_temp", "weather"]
    state = sent()
    # null and not left out: the panel merges what it is sent, so a key left out would keep the sample it holds
    assert state["outdoor_temp"] is None and state["weather"] is None


async def test_only_the_input_without_an_entity_is_missing(hass, store_env, sent):
    hass.states.async_set("sensor.garden", "13", TEMP)
    await _install(store_env, mapping={"outdoor_temp": "sensor.garden"})
    state = sent()
    assert state["outdoor_temp"] == 13 and state["weather"] is None


async def test_an_entity_that_becomes_unavailable_is_missing_not_the_sample(hass, store_env, sent):
    hass.states.async_set("sensor.garden", "13", TEMP)
    await _install(store_env, mapping={"outdoor_temp": "sensor.garden"})
    for word in ("unavailable", "unknown"):
        hass.states.async_set("sensor.garden", "13", TEMP)
        await _settle(hass)
        assert sent()["outdoor_temp"] == 13
        hass.states.async_set("sensor.garden", word, TEMP)
        await _settle(hass)
        assert sent()["outdoor_temp"] is None, word


async def test_a_mapping_taken_away_leaves_the_input_missing(hass, store_env, sent):
    hass.states.async_set("sensor.garden", "13", TEMP)
    await _install(store_env, mapping={"outdoor_temp": "sensor.garden"})
    got = await store_env.ws("store/remap", file="weather.lumi.json", mapping={})
    await hass.async_block_till_done()
    assert got["result"]["unmapped"] == ["outdoor_temp", "weather"]
    assert sent()["outdoor_temp"] is None


async def test_a_value_the_design_does_not_offer_as_a_port_stays(hass, store_env, sent):
    hass.states.async_set("sensor.garden", "13", TEMP)
    hass.states.async_set("weather.home", "sunny", {})
    sample = {"outdoor_temp": 12.5, "weather": "sunny", "limit": 30}
    store_env.fake.add_version(
        THIRD, ITEM, _texts("outdoor_temp", "weather", "limit"), sample, store_env.fake.bindings, 4
    )
    await _install(store_env, THIRD, mapping={"outdoor_temp": "sensor.garden", "weather": "weather.home"})
    assert sent()["limit"] == 30


async def test_the_page_a_design_opens_on_is_no_reading(hass, store_env, sent):
    store_env.fake.add_version(THIRD, ITEM, _texts("outdoor_temp", "page"), {"outdoor_temp": 12.5, "page": 1}, None, 4)
    await _install(store_env, THIRD)
    state = sent()
    assert state["page"] == 1 and state["outdoor_temp"] is None


async def test_the_size_of_a_drawing_group_is_no_input(hass, store_env, sent):
    """`w` and `h` are the group's own size in its `binding` and in where its shapes stand, and state keys elsewhere."""
    document = _texts("outdoor_temp")
    shape = {"type": "box", "at": ["{w / 2}", "{half}"], "width": "1mm", "height": "1mm", "hidden": "{h == 1}"}
    group = {"type": "shapes", "width": "10mm", "height": "10mm", "binding": {"half": "{h / 2}"}, "children": [shape]}
    document["root"]["children"].append(group)
    store_env.fake.add_version(THIRD, ITEM, document, {"outdoor_temp": 12.5}, None, 4)
    assert (await _install(store_env, THIRD))["unmapped"] == ["h", "outdoor_temp"]
    assert "w" not in sent()


async def test_every_input_of_a_design_with_more_than_a_pin_lists_is_missing(hass, store_env, sent):
    keys = [f"value_{at:03}" for at in range(70)]
    store_env.fake.add_version(THIRD, ITEM, _texts(*keys), dict.fromkeys(keys, 7), None, 4)
    await _install(store_env, THIRD)
    state = sent()
    assert [key for key in keys if state[key] is not None] == []


async def test_a_design_an_earlier_release_installed_shows_no_sample(hass, store_env, panel_entry, mqtt_mock, sent):
    """0.3.0 wrote the samples into the sidecar beside the pin, and an update starts with that file on the disk."""
    await _install(store_env)
    side = Path(hass.config.path(*SCREENS_DIR)) / "weather.lumi.yaml"
    pin = hass.data[FILES].screens["weather.lumi.json"].sidecar["store"]
    ports = [{"key": key, "direction": "in", "domain": "*", "required": False} for key in ("outdoor_temp", "weather")]
    side.write_text(json.dumps({"store": {**pin, "ports": ports}, "state": {"outdoor_temp": 12.5, "weather": "sunny"}}))
    mqtt_mock.async_publish.reset_mock()
    assert await hass.config_entries.async_reload(panel_entry.entry_id)
    await _settle(hass)
    state = sent()
    assert state["outdoor_temp"] is None and state["weather"] is None


async def test_the_preview_still_gets_the_samples(hass, store_env):
    ports = (await store_env.ws("store/ports", version=VERSION))["result"]["ports"]
    assert {port["key"]: port.get("sample") for port in ports if port["direction"] == "in"} == {
        "outdoor_temp": 12.5,
        "weather": "sunny",
    }
