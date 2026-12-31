"""HA-299: what a panel says a new design for it starts from."""

from __future__ import annotations

from homeassistant.const import EVENT_THEMES_UPDATED
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
import pytest

from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS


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


@pytest.mark.parametrize("allowed", [[], ["https://pictures.example/a.png"]])
async def test_the_addresses_its_pictures_may_use_go_along(hass, kitchen, hass_ws_client, allowed):
    """None allowed is a limit too, and the design made of it holds it."""  # @req HA-299 HA-287
    pages = [{"tiles": [{"entity": "light.ceiling"}]}]
    await kitchen.async_show_spec({"pages": pages})
    assert "pictures" not in await shows(hass, hass_ws_client)  # the person's own: no limit
    await kitchen.async_show_spec({"pages": pages, "pictures": allowed})
    got = await shows(hass, hass_ws_client)
    assert got["pictures"] == allowed

    client = await hass_ws_client(hass)

    async def call(**msg):
        await client.send_json_auto_id(msg)
        answer = await client.receive_json()
        assert answer["success"], answer
        return answer["result"]

    made = await call(type=f"{DOMAIN}/designs/create", name="Kitchen", board="dlc35010r")
    edited = {"pages": got["pages"], "pictures": got["pictures"]}
    await call(type=f"{DOMAIN}/designs/update", design_id=made["id"], base_rev=made["rev"], design=edited)
    assert hass.data[DESIGNS].get(made["id"])["spec"]["pictures"] == allowed


async def test_an_unconfirmed_screens_tiles_are_not_taken_over(hass, kitchen, hass_ws_client):  # @req HA-299 HA-147
    pages = [{"title": "X", "tiles": [{"entity": "switch.coffee", "name": "Light"}]}]
    await kitchen.async_show_spec({"theme": "ha_light", "pages": pages}, unconfirmed=True)
    got = await shows(hass, hass_ws_client)
    assert [t["entity"] for t in got["pages"][0]["tiles"]] == ["light.ceiling", "switch.coffee"]
    assert got["pages"][0]["title"] == "Kitchen" and got["theme"] == "ha_light"
    await kitchen.async_confirm(kitchen.unconfirmed)
    assert (await shows(hass, hass_ws_client))["pages"] == pages
