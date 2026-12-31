"""A store design installed with the person's mapping (HA-76): the mapping becomes the sidecar's bindings, unmapped
keys keep their sample values and are listed, a mapping with an error writes nothing, a use is counted only when an
account is linked and the panel showed it, and a newer version is offered, never applied."""

from __future__ import annotations

import copy
import json
from pathlib import Path

from homeassistant.util.yaml import parse_yaml
import pytest

from custom_components.lumilang.assistant_document import scripted
from custom_components.lumilang.files import FILES, SCREENS_DIR

from .fake_store import DOCUMENT, ITEM, OLD_VERSION, SAMPLE, SHARE_TOKEN, SHARED_ITEM, SHARED_VERSION, VERSION

TEMP = {"device_class": "temperature", "unit_of_measurement": "°C"}


def _side(hass, stem="weather") -> dict:
    return parse_yaml((Path(hass.config.path(*SCREENS_DIR)) / f"{stem}.lumi.yaml").read_text())


def _screens(hass) -> list[Path]:
    folder = Path(hass.config.path(*SCREENS_DIR))
    return list(folder.iterdir()) if folder.exists() else []


async def _install(env, version=VERSION, **kw):
    return await env.ws("designs/store_install", item=ITEM, version=version, panel_id="disp-b2", name="Weather", **kw)


async def test_the_mapping_becomes_the_sidecars_bindings_and_the_rest_keeps_its_sample(hass, store_env):
    hass.states.async_set("sensor.garden", "13", TEMP)
    hass.states.async_set("weather.home", "sunny", {})
    got = (await _install(store_env, mapping={"outdoor_temp": "sensor.garden", "weather": "weather.home"}))["result"]
    assert got["shown"] is True and got["unmapped"] == [], "an output port is installed unbound, not listed"
    side = _side(hass)
    assert side["bindings"] == {
        "outdoor_temp": {"entity_id": "sensor.garden", "as": "number"},
        "weather": {"entity_id": "weather.home"},
    }
    assert side["state"] == {"outdoor_temp": 12.5, "weather": "sunny"} and side["store"]["version"] == VERSION


async def test_a_mapping_with_an_error_writes_nothing(hass, store_env):
    hass.states.async_set("sensor.garden", "13", TEMP)
    got = await _install(store_env, mapping={"outdoor_temp": "sensor.garden"})
    assert got["error"]["code"] == "mapping_invalid" and "weather: missing_required" in got["error"]["message"]
    assert not _screens(hass)


async def test_without_a_mapping_an_install_is_as_before(hass, store_env):
    got = (await _install(store_env, version=OLD_VERSION))["result"]
    assert got["unmapped"] == ["outdoor_temp", "weather"] and "bindings" not in _side(hass)


async def test_a_use_is_counted_only_when_linked_and_shown(hass, store_env):
    hass.states.async_set("weather.home", "sunny", {})
    hass.states.async_set("sensor.garden", "13", TEMP)
    mapping = {"outdoor_temp": "sensor.garden", "weather": "weather.home"}
    await _install(store_env, mapping=mapping)
    await hass.async_block_till_done()
    assert not any(r["path"].endswith("/uses") for r in store_env.fake.requests)
    store_env.link()
    await _install(store_env, mapping=mapping)
    await hass.async_block_till_done()
    (use,) = [r for r in store_env.fake.requests if r["path"].endswith("/uses")]
    assert use["body"] == {"kind": "install", "version_id": VERSION}


async def test_a_newer_version_is_offered_with_the_ports_not_yet_mapped(hass, store_env):
    await _install(store_env, version=OLD_VERSION)
    got = (await store_env.ws("store/updates"))["result"]["updates"]
    (one,) = got
    assert one["file"] == "weather.lumi.json" and one["pin"]["version"] == OLD_VERSION
    assert one["latest"] == {"id": VERSION, "seq": 3, "label": "1.2.0", "changelog": "Bigger digits."}
    assert one["new_ports"] == ["outdoor_temp", "weather"] and one["panel_ids"] == ["disp-b2"]
    assert _side(hass)["store"]["version"] == OLD_VERSION, "never applied by itself"
    listed = (await store_env.ws("store/list"))["result"]["items"][0]
    assert listed["installed"]["version"] == OLD_VERSION and listed["update"]["seq"] == 3


THERMOSTAT = {
    "lumilang": 1,
    "id": "thermostat",
    "root": {
        "type": "row",
        "width": "fill",
        "height": "fill",
        "children": [
            {
                "type": "box",
                "id": "sp",
                "width": "34mm",
                "height": "34mm",
                "drag": {"angle": {"set": "sp", "min": 16, "max": 30, "step": 0.5, "min-angle": 135, "max-angle": 45}},
                "on": {"drag-end": "heat.setpoint"},
                "children": [
                    {
                        "type": "arc",
                        "id": "ring",
                        "width": "fill",
                        "height": "fill",
                        "value": {"$": "sp", "min": 16, "max": 30},
                    },
                    {"type": "label", "id": "t", "text": "{has(sp) && sp == sp + 0 ? (fixed(sp, 1)) : '-'}"},
                ],
            }
        ],
    },
}
NO_PORTS = "99999999-9999-4999-8999-999999999999"


async def test_a_design_without_ports_installed_on_a_thermostat_reads_its_setpoint_and_sets_it(
    hass, store_env
):  # @req HA-240
    """The Thermostat design names no ports: its dial read the entity's state ("heat_cool") as the setpoint, a dash, and
    nothing it did reached the device."""
    hass.states.async_set(
        "climate.hvac",
        "heat_cool",
        {
            "temperature": 21,
            "current_temperature": 22.5,
            "min_temp": 7,
            "max_temp": 35,
            "target_temp_step": 0.5,
            "supported_features": 1,
        },
    )
    hass.services.async_register("climate", "set_temperature", lambda call: None)
    store_env.fake.add_version(NO_PORTS, ITEM, THERMOSTAT, {"sp": 21.5}, None, seq=4)
    got = (await _install(store_env, version=NO_PORTS, mapping={"sp": "climate.hvac"}))["result"]
    assert got["shown"] is True and got["unmapped"] == []
    side = _side(hass)
    assert side["bindings"]["sp"] == {"entity_id": "climate.hvac", "attribute": "temperature"}
    assert list(side["connect"]["controls"]) == ["heat.setpoint"]
    assert side["connect"]["controls"]["heat.setpoint"]["control"] == "climate.hvac.temperature"
    assert side["store"]["version"] == NO_PORTS, "still the store's design, pinned"


async def test_a_store_design_on_a_panel_offers_no_connect_it_would_refuse(hass, store_env):  # @req HA-240
    """Connect answered "a store design: use its Re-map devices": the panel's row showed the button the design's card
    already hid."""
    await _install(store_env, version=OLD_VERSION)
    panels = (await store_env.ws("panels/list"))["result"]["panels"]
    (kitchen,) = [p for p in panels if p["panel_id"] == "disp-b2"]
    assert kitchen["file"] == "weather.lumi.json" and kitchen["connect"] is None


async def test_a_heat_and_cool_thermostat_reads_its_low_setpoint_and_has_no_button_to_set_it(
    hass, store_env
):  # @req HA-240
    hass.states.async_set(
        "climate.ecobee",
        "heat_cool",
        {"target_temp_low": 21, "target_temp_high": 24, "current_temperature": 23, "supported_features": 2},
    )
    store_env.fake.add_version(NO_PORTS, ITEM, THERMOSTAT, {"sp": 21.5}, None, seq=4)
    got = (await _install(store_env, version=NO_PORTS, mapping={"sp": "climate.ecobee"}))["result"]
    assert got["shown"] is True
    side = _side(hass)
    assert (
        side["bindings"]["sp"] == {"entity_id": "climate.ecobee", "attribute": "target_temp_low"}
        and "connect" not in side
    )


@pytest.mark.parametrize("shared", [False, True], ids=["listed", "by a link"])
@pytest.mark.parametrize("node", [False, True], ids=["at the top", "on a node"])
async def test_a_design_with_code_is_refused_and_leaves_nothing(hass, store_env, node, shared):
    """@req HA-76"""
    document = copy.deepcopy(DOCUMENT)
    (document["root"]["children"][1] if node else document)["script"] = "import lumilang"
    item, version = (SHARED_ITEM, SHARED_VERSION) if shared else (ITEM, VERSION)
    if shared:
        await store_env.ws("store/open_share", url=SHARE_TOKEN)
    store_env.fake.add_version(version, item, document, SAMPLE, None, seq=3)
    if shared:
        await store_env.ws("store/open_share", url=SHARE_TOKEN)
    for ask in ("designs/store_install", "store/make"):
        got = await store_env.ws(ask, item=item, version=version, panel_id="disp-b2", name="Weather", mapping={})
        assert got["error"]["code"] == "script", got
    assert (await store_env.ws("store/ports", version=version))["error"]["code"] == "script", "nor is it asked about"
    assert not _screens(hass)


async def test_an_update_that_brings_code_is_not_taken(hass, store_env):
    """@req HA-76"""
    assert (await _install(store_env, version=OLD_VERSION))["result"]["shown"] is True
    before = {p.name: p.read_bytes() for p in _screens(hass)}
    store_env.fake.add_version(VERSION, ITEM, {**DOCUMENT, "script": "import lumilang"}, SAMPLE, None, seq=3)
    assert (await store_env.ws("store/updates"))["result"]["updates"] == []
    assert (await _install(store_env))["error"]["code"] == "script"
    assert {p.name: p.read_bytes() for p in _screens(hass)} == before


async def test_a_file_put_in_by_hand_may_hold_code_and_says_so(hass, store_env):
    """@req HA-76"""

    def put() -> None:
        folder = Path(hass.config.path(*SCREENS_DIR))
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "mine.lumi.json").write_text(json.dumps({**DOCUMENT, "script": "import lumilang"}))
        (folder / "plain.lumi.json").write_text(json.dumps(DOCUMENT))

    await hass.async_add_executor_job(put)
    await hass.data[FILES].async_poll()
    rows = (await store_env.ws("screens/list"))["result"]["screens"]
    assert {r["file"]: r["code"] for r in rows} == {"mine.lumi.json": True, "plain.lumi.json": False}


def test_only_a_document_or_a_node_carries_code():
    """A word `script` among values or names is none.  @req HA-76"""
    node = {**DOCUMENT["root"], "script": "x = 1"}
    assert scripted({**DOCUMENT, "script": "x = 1"}) and scripted({**DOCUMENT, "root": node})
    assert not scripted(DOCUMENT) and not scripted({**DOCUMENT, "state": {"script": "mdi:script"}})
