"""The person chooses which web addresses a design from elsewhere uses for pictures (HA-287)."""  # @req HA-287

from __future__ import annotations

import json
from pathlib import Path

from homeassistant.helpers import area_registry as ar, entity_registry as er
from homeassistant.util.yaml import dump, parse_yaml
import pytest

from custom_components.lumilang.ai import SETTINGS
from custom_components.lumilang.assist_history import HISTORY
from custom_components.lumilang.const import CONF_STORE, DOMAIN
from custom_components.lumilang.designs import DESIGNS, PicturesAsked
from custom_components.lumilang.files import FILES
from custom_components.lumilang.picture_sources import addresses, held, written_in

from .conftest import published
from .test_screen_connect import client, house, ws  # noqa: F401  (fixtures)
from .test_store import ITEM, PANEL, VER, _blob, _install, fake, ready  # noqa: F401  (fixtures)

A, B = "http://192.168.1.20/a.jpg", "https://example.com/b.jpg"


def doc(*srcs, **more):
    kids = [{"type": "image", "id": f"i{n}", "src": s} for n, s in enumerate(srcs)]
    return {"lumilang": 1, "id": "pics", "root": {"type": "box", "id": "r", "children": kids}, **more}


def srcs(document) -> list:
    return [k["src"] for k in document["root"]["children"]]


def test_only_what_was_said_yes_to_is_kept():
    document = doc(A, B, "mdi:home", {"data": "AAAA"})
    assert addresses(document) == sorted([A, B])
    assert srcs(held(document, None, [])) == ["", "", "mdi:home", {"data": "AAAA"}]
    assert srcs(held(document, None, [B])) == ["", B, "mdi:home", {"data": "AAAA"}]
    assert held(document, None, [A, B]) is document


def test_an_address_reached_through_a_sample_is_asked_and_held_too():
    document = doc("{pic}", "{pic == 1 ? 'mdi:home' : pic}")
    side = {"state": {"pic": A}}
    assert addresses(document, side) == [A]
    assert srcs(held(document, side, [])) == ["", ""]
    assert held(document, side, [A]) is document


@pytest.mark.parametrize(
    ("document", "side"),
    [
        (doc("http://192.168.1.20/{n}.jpg"), {"state": {"n": "a"}}),  # put together
        (doc("{pic}"), {}),  # nothing says where it leads
        (doc("{pic}"), {"bindings": {"pic": "sensor.printer"}}),  # what an entity reports
        (doc("{pic}", script="1"), {"state": {"pic": "mdi:home"}}),  # a script can change it
    ],
)
def test_what_cannot_be_followed_is_not_loaded(document, side):
    assert addresses(document, side) == []
    assert srcs(held(document, side, [A])) == [""]


def test_a_camera_the_house_serves_stays():
    document = doc("{pic}", "{cover}")
    side = {"bindings": {"pic": {"camera": "camera.door"}, "cover": "media_player.tv.entity_picture"}}
    assert addresses(document, side) == []
    assert held(document, side, []) is document


def test_the_address_of_the_icons_is_asked_too():
    document = doc("mdi:home", icons={"provider": "http://192.168.1.20/mdi/"})
    assert addresses(document) == ["http://192.168.1.20/mdi/"]
    assert held(document, None, [])["icons"] == {}
    assert held(document, None, ["http://192.168.1.20/mdi/"]) is document


def test_only_the_drawn_tiles_of_a_spec_are_asked_about():
    node = {"type": "image", "src": A}
    spec = {"title": B, "tiles": [{"tile": "lumilang", "node": node}]}
    found, without = written_in(spec, False)
    assert found == [A]
    assert without == {"title": B, "tiles": [{"tile": "lumilang", "node": {"type": "image", "src": ""}}]}
    assert written_in(spec, True) == ([A], spec)


def _sent(mqtt_mock) -> str:
    """The last document the panel got."""
    return published(mqtt_mock, "dn/lumilang/doc")[-1][0]


def _screen(hass, name: str) -> Path:
    return Path(hass.config.path("lumilang", "screens", name))


@pytest.mark.parametrize("yes", [True, False])
async def test_a_store_install_asks_before_it_shows(hass, fake, ready, mqtt_mock, yes):  # noqa: F811
    fake.blob = _blob(doc(A))
    asked = await _install(hass, ready, fake)
    assert asked["error"] == {"code": "pictures", "message": A}
    assert not _screen(hass, "clock.lumi.json").exists()

    async def install(**more):
        msg = {"item": ITEM, "version": VER, "panel_id": PANEL, "name": "Clock", **more}
        await ready.send_json_auto_id({"type": f"{DOMAIN}/designs/store_install", **msg})
        return await ready.receive_json()

    got = await install(pictures=yes)
    assert got["result"]["shown"] is True, got
    await hass.async_block_till_done()
    assert (A in _sent(mqtt_mock)) is yes
    side = parse_yaml(_screen(hass, "clock.lumi.yaml").read_text())
    assert side.get("pictures") == ([A] if yes else None)
    if yes:  # the same addresses are not asked about twice
        assert "result" in await install()
        assert A in _sent(mqtt_mock)


@pytest.mark.parametrize("yes", [True, False])
async def test_a_copy_of_a_store_design_keeps_the_answer(hass, fake, ready, yes):  # noqa: F811
    """@req HA-284 @req HA-287"""
    fake.blob = _blob(doc(A))
    await hass.data[SETTINGS].async_set(**{CONF_STORE: fake.base})

    async def make(**more):
        msg = {"item": ITEM, "version": VER, "panel_id": PANEL, "name": "Clock", **more}
        await ready.send_json_auto_id({"type": f"{DOMAIN}/store/make", **msg})
        return await ready.receive_json()

    assert (await make())["error"] == {"code": "pictures", "message": A}
    got = await make(pictures=yes)
    entry = hass.data[HISTORY].get(got["result"]["entry_id"])
    assert (A in json.dumps(entry["document"])) is yes


async def test_a_store_file_without_a_yes_is_shown_without_the_address(hass, fake, ready, mqtt_mock):  # noqa: F811
    """A file written before this was asked, or edited since: the panel still gets no address."""
    fake.blob = _blob(doc(A))
    await hass.data[SETTINGS].async_set(**{CONF_STORE: fake.base})
    msg = {"item": ITEM, "version": VER, "panel_id": PANEL, "name": "Clock", "pictures": True}
    await ready.send_json_auto_id({"type": f"{DOMAIN}/designs/store_install", **msg})
    assert "result" in await ready.receive_json()
    path = _screen(hass, "clock.lumi.yaml")
    side = parse_yaml(path.read_text())
    del side["pictures"]
    path.write_text(dump(side))
    await hass.data[FILES].async_poll()
    await hass.async_block_till_done()
    assert A not in _sent(mqtt_mock)


async def test_a_pasted_design_asks_before_it_shows(hass, house, client, mqtt_mock):  # noqa: F811
    asked = {"document": json.dumps(doc(A)), "panel_id": PANEL, "mapping": {}, "allow": []}
    got = await ws(client, "connect", **asked)
    assert got["error"] == {"code": "pictures", "message": A}
    assert not _screen(hass, "screen.lumi.json").exists()
    got = await ws(client, "connect", **asked, pictures=False)
    assert got["result"]["shown"] is True, got
    await hass.async_block_till_done()
    assert A not in _sent(mqtt_mock)


async def test_an_imported_design_asks_about_its_drawn_addresses(hass, client):  # noqa: F811
    text = f'tiles:\n  - tile: lumilang\n    node: {{type: image, src: "{A}"}}\n'

    async def take(**more):
        await client.send_json_auto_id({"type": f"{DOMAIN}/designs/import", "name": "Hall", "yaml": text, **more})
        return await client.receive_json()

    assert (await take())["error"] == {"code": "pictures", "message": A}
    left = await take(pictures=False)
    assert left["result"]["pages"][0]["tiles"][0]["node"]["src"] == ""


@pytest.mark.parametrize(
    "src",
    [
        {"pic": {"entity": "sensor.link", "default": A}},
        {"pic": {"template": "{{ 'http:' ~ '//example.com/a.png' }}"}},
    ],
)
async def test_an_imported_file_without_a_list_loads_no_linked_picture(hass, client, src):  # noqa: F811
    designs = hass.data[DESIGNS]
    tile = {"tile": "lumilang", "node": {"type": "image", "src": "{pic}"}, "bindings": src}
    text = json.dumps({"title": "Hall", "tiles": [tile]})
    try:
        made = await designs.async_import_yaml("Hall", text)
    except PicturesAsked:
        made = await designs.async_import_yaml("Hall", text, pictures=False)
    assert made["spec"]["pictures"] == []


def test_a_bound_address_of_a_drawn_tile_is_asked_about():
    spec = {"tiles": [{"tile": "lumilang", "node": {"type": "box"}, "bindings": {"pic": {"default": A}}}]}
    assert written_in(spec, False) == ([A], spec)


def _garage(hass):
    """A garage door in the room `porch`."""
    area = ar.async_get(hass).async_create("porch")
    entry = er.async_get(hass).async_get_or_create("cover", "demo", "gate", suggested_object_id="gate")
    er.async_get(hass).async_update_entity(entry.entity_id, area_id=area.id)
    hass.states.async_set(entry.entity_id, "closed", {"device_class": "garage"})


@pytest.mark.parametrize("room", ["porch", "this"])
async def test_an_imported_room_with_a_security_device_asks_first(hass, client, room):  # noqa: F811
    _garage(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/designs/import", "name": "Hall", "yaml": f"area: {room}\n"})
    got = await client.receive_json()
    assert got["error"] == {"code": "controls", "message": "cover.gate"}


@pytest.mark.parametrize(
    "tile",
    [
        {"entity": "alarm_control_panel.home", "write": True},
        {"entity": "light.hall", "tap": [{"action": "lock.unlock", "target": {"entity_id": "lock.front"}}]},
        {"entity": "light.hall", "hold": [{"action": "lock.unlock", "target": {"area_id": "hall"}}]},
        {"entity": "light.hall", "tap": [{"action": "homeassistant.toggle", "target": {"area_id": "porch"}}]},
        {"entity": "light.hall", "tap": [{"action": "homeassistant.turn_on", "data": {"entity_id": "all"}}]},
    ],
)
async def test_an_imported_file_that_controls_a_security_device_asks_first(hass, client, tile):  # noqa: F811
    _garage(hass)
    text = json.dumps({"tiles": [tile]})

    async def take(**more):
        await client.send_json_auto_id({"type": f"{DOMAIN}/designs/import", "name": "Hall", "yaml": text, **more})
        return await client.receive_json()

    assert (await take())["error"]["code"] == "controls"
    assert "result" in await take(controls=True)
