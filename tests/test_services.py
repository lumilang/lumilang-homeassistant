"""Services and the screen select: page, patch, switch screens; the blueprints validate."""

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA, async_validate_config_item
from homeassistant.components.blueprint import models
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util.yaml import load_yaml_dict
import pytest

from custom_components.lumilang.const import DOMAIN

from .conftest import published
from .pages import shown

BLUEPRINTS = Path(__file__).parent.parent / "blueprints" / "automation" / "lumilang"
TWO_PAGES = {"pages": [{"title": "A", "tiles": ["light.a"]}, {"title": "B", "tiles": ["light.b"]}]}


async def _call(hass, service: str, **data) -> None:
    await hass.services.async_call(DOMAIN, service, data, blocking=True)


async def test_page_switches_and_wraps(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    await panel.async_show_spec(TWO_PAGES)
    for target, want in (("next", 1), ("next", 0), ("prev", 1), (0, 0)):
        await _call(hass, "page", device_id=panel.device_id, page=target)
        assert panel.screen["page"] == want


SPLIT = {
    "pages": [
        {"title": "Kitchen", "tiles": ["light.a", "light.b", "light.c", "light.d", "light.e", "light.f", "light.h"]},
        {"title": "Lights", "tiles": ["light.g"]},
    ]
}


async def test_page_numbers_are_the_specs_pages_when_a_page_splits(hass, mqtt_mock, panel_entry):
    """Kitchen takes two screens on the 3.5"; page 1 is still Lights (the spec's), from its first screen."""
    panel = panel_entry.runtime_data
    await panel.async_show_spec({**SPLIT, "header": "title"})
    assert panel.screen["pages"] == 3 and panel.screen["starts"] == [0, 2]
    docs = len(published(mqtt_mock, "dn/lumilang/doc"))
    await _call(hass, "page", device_id=panel.device_id, page=1)
    assert panel.screen["page"] == 2
    # Every page is on the panel already: the page key is set, no document sent.
    assert len(published(mqtt_mock, "dn/lumilang/doc")) == docs
    assert json.loads(published(mqtt_mock, "dn/lumilang/patch")[-1][0]) == {"page": 2.01}
    header = shown(panel.screen, panel.display, 2)["root"]["children"][0]
    assert [c["text"] for c in header["children"]] == ["Lights"]
    await _call(hass, "page", device_id=panel.device_id, page=0)
    assert panel.screen["page"] == 0
    # next/prev step the screens, the split ones too.
    await _call(hass, "page", device_id=panel.device_id, page="next")
    assert panel.screen["page"] == 1
    await _call(hass, "show", device_id=panel.device_id, spec=SPLIT, page=1)
    assert panel.screen["page"] == 2


async def test_page_on_a_document_says_why_not(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    await panel.async_show({"lumilang": 1, "id": "d", "root": {"type": "label", "text": "x"}})
    with pytest.raises(ServiceValidationError):
        await _call(hass, "page", device_id=panel.device_id, page="next")


async def test_patch_sets_keys_now_and_for_a_reconnect(hass, mqtt_mock, panel_entry):
    panel = panel_entry.runtime_data
    await panel.async_show({"lumilang": 1, "id": "d", "root": {"type": "label", "text": "{msg}"}})
    await _call(hass, "patch", device_id=panel.device_id, state={"msg": "Dinner is ready"})
    assert json.loads(published(mqtt_mock, "dn/lumilang/patch")[-1][0]) == {"msg": "Dinner is ready"}
    retained, flag = published(mqtt_mock, "dn/lumilang/state")[-1]
    assert json.loads(retained)["msg"] == "Dinner is ready" and flag is True


async def test_screen_select(hass, mqtt_mock, panel_entry):
    hass.config_entries.async_update_entry(panel_entry, options={"template": "lights", "entities": ["light.a"]})
    await hass.async_block_till_done()
    entity_id = "select.kitchen_panel_active_screen"
    assert hass.states.get(entity_id).attributes["options"] == ["room", "configured"]
    await hass.services.async_call(
        "select", "select_option", {"entity_id": entity_id, "option": "configured"}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "configured"
    assert panel_entry.runtime_data.screen["spec"] == {"tiles": ["light.a"]}
    await panel_entry.runtime_data.async_show_spec({"tiles": ["light.b"]})
    assert hass.states.get(entity_id).state == "unknown"


@pytest.mark.parametrize(
    ("name", "inputs"),
    [
        ("button_scene", {"panel": "abc", "verb": "scene_evening", "scene": "scene.evening"}),
        ("weather_screen", {"panel": "abc", "weather": "weather.home"}),
        ("motion_wake", {"motion": "binary_sensor.hall", "brightness": "number.kitchen_panel_brightness"}),
        ("presence_wake", {"presence": "binary_sensor.hall", "screen": "switch.kitchen_panel_screen_on"}),
    ],
)
async def test_blueprints_validate(hass, name, inputs):
    path = BLUEPRINTS / f"{name}.yaml"
    blueprint = models.Blueprint(
        load_yaml_dict(path), expected_domain="automation", path=str(path), schema=AUTOMATION_BLUEPRINT_SCHEMA
    )
    config = {"use_blueprint": {"path": path.name, "input": inputs}}
    substituted = models.BlueprintInputs(blueprint, config).async_substitute()
    assert await async_validate_config_item(hass, "blueprint_test", substituted)
