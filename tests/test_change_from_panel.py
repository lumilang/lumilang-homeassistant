"""HA-299: what a panel says a new design for it starts from."""

from __future__ import annotations

from homeassistant.const import EVENT_THEMES_UPDATED
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
import pytest

from custom_components.lumilang.const import DOMAIN


@pytest.fixture
async def kitchen(hass, panel_entry):
    """The panel stands in a kitchen with a light and a switch."""
    area = ar.async_get(hass).async_create("Kitchen")
    dr.async_get(hass).async_update_device(panel_entry.runtime_data.device_id, area_id=area.id)
    for domain, name in (("light", "ceiling"), ("switch", "coffee")):
        e = er.async_get(hass).async_get_or_create(domain, "test", name, suggested_object_id=name)
        er.async_get(hass).async_update_entity(e.entity_id, area_id=area.id)
        hass.states.async_set(e.entity_id, "off")
    return panel_entry.runtime_data


async def shows(hass, hass_ws_client) -> dict:
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/look", "panel_id": "disp-b2"})
    return (await client.receive_json())["result"]["shows"]


async def test_a_panel_showing_its_room_names_the_rooms_devices(hass, kitchen, hass_ws_client):  # @req HA-299
    await kitchen.async_show_spec({"area": "this"})
    got = await shows(hass, hass_ws_client)
    assert [p["title"] for p in got["pages"]] == ["Kitchen"]
    assert [t["entity"] for t in got["pages"][0]["tiles"]] == ["light.ceiling", "switch.coffee"]
    assert got["theme"] == "ha_dark"  # what it wears, said for every browser


async def test_its_design_is_given_as_it_is(hass, kitchen, hass_ws_client):  # @req HA-299
    pages = [
        {"title": "A", "tiles": [{"entity": "light.ceiling", "size": "2x2"}]},
        {"title": "B", "tiles": [{"tile": "clock"}]},
    ]
    await kitchen.async_show_spec({"theme": "ha_light", "layout": "list", "pages": pages})
    got = await shows(hass, hass_ws_client)
    assert got["pages"] == pages and got["theme"] == "ha_light" and got["layout"] == "list"


async def test_a_document_has_no_tiles_so_the_room_is_the_start(hass, kitchen, hass_ws_client):  # @req HA-299
    await kitchen.async_show({"lumilang": 1, "id": "d", "root": {"type": "label", "text": "Hi"}})
    assert len((await shows(hass, hass_ws_client))["pages"][0]["tiles"]) == 2


async def test_a_theme_of_home_assistants_own_is_followed_not_fixed(hass, kitchen, hass_ws_client):  # @req HA-299
    await kitchen.async_show_spec({"area": "this"})
    hass.data["frontend_themes"] = {"Sea": {"primary-color": "#123456"}}
    hass.data["frontend_default_theme"] = "Sea"
    hass.bus.async_fire(EVENT_THEMES_UPDATED)
    await hass.async_block_till_done()
    assert (await shows(hass, hass_ws_client))["theme"] == "ha"
