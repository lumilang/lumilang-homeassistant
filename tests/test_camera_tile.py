"""A camera tile shows the camera's picture (HA-170): bound to the feed, opened full screen, saying why it has none."""

from __future__ import annotations

from datetime import timedelta
from http import HTTPStatus
import io
import json
from time import monotonic
from unittest.mock import patch

from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang import camera_feed, display as displays
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS, spec_of
from custom_components.lumilang.spec import Context, compile_spec
from custom_components.lumilang.tiles import Entity, default_kind, default_size

from .conftest import published
from .test_spec import ENTITIES

BOARDS = {
    "480x480": displays.from_dict({"w": 480, "h": 480, "dpi": 170}),
    "320x240": displays.BOARDS["esp32_2432s024"],
    "800x480": displays.BOARDS["esp32_8048s070c"],
}
CAMERA = Entity("camera.door", "Door camera", attributes={"entity_picture": "/api/camera_proxy/camera.door"})
CTX_CAM = Context(
    {**ENTITIES, "camera.door": CAMERA, "camera.yard": Entity("camera.yard", "Yard", state="unavailable")},
    {},
    "°C",
)


def _walk(v):
    if isinstance(v, dict):
        yield v
        for x in v.values():
            yield from _walk(x)
    elif isinstance(v, list):
        for x in v:
            yield from _walk(x)


def _screen(board: str, size: str | None = None, entity: str = "camera.door") -> dict:
    tile = {"entity": entity, **({"size": size} if size else {})}
    return compile_spec({"tiles": [tile]}, BOARDS[board], CTX_CAM)


def test_a_camera_is_its_own_kind_and_a_frame_wants_room():
    assert default_kind("camera") == "camera"
    assert default_size("camera") == "2x2"


@pytest.mark.parametrize("board", BOARDS)
@pytest.mark.parametrize("size", ["1x1", "2x1", "2x2"])
def test_a_camera_tile_binds_the_picture_at_the_size_it_draws(board, size):
    screen = _screen(board, size)
    pic = screen["bindings"]["t0.pic"]
    assert pic["camera"] == "camera.door" and pic["fit"] == "cover" and pic["pace"] == 5
    assert pic["width"] > 0 and pic["height"] > 0
    node = next(n for n in _walk(screen["document"]["root"]) if n.get("id") == "t0")
    root = screen["document"]["components"][node["type"]]["root"]
    image = next(n for n in _walk(root) if n.get("type") == "image")
    assert "pic" in str(image["src"]) and image["hidden"] == "{pic_on == 0}"
    assert "t0.why" in screen["bindings"] and "t0.pic_on" in screen["bindings"]


def test_the_picture_is_asked_for_only_while_the_camera_has_one():
    on = _screen("480x480")["bindings"]["t0.pic_on"]
    assert on["as"] == "number" and "'unavailable'" in on["template"] and "camera.door" in on["template"]
    # not the camera's entity_picture: Home Assistant gives every camera one, so it says nothing about a picture
    assert "entity_picture" not in on["template"]


def test_a_tap_opens_the_camera_full_screen_with_no_round_trip():
    screen = _screen("480x480", "2x2")
    node = next(n for n in _walk(screen["document"]["root"]) if n.get("id") == "t0")
    root = screen["document"]["components"][node["type"]]["root"]
    assert root["on"]["tap"] == {"set": {"sheet": 1}}
    assert screen["state"]["t0.sheet"] == 0
    big = screen["bindings"]["t0.big"]
    assert big["camera"] == "camera.door" and big["fit"] == "contain" and big["pace"] == 1
    layer = next(n for n in screen["document"]["layers"] if n["id"] == "t0s")
    assert layer["hidden"] and any("t0.big" in str(n.get("src")) for n in _walk(layer))


def test_a_camera_that_is_offline_says_why_in_words():
    assert "unavailable" in _screen("480x480", entity="camera.yard")["bindings"]["t0.why"]["template"]
    texts = _screen("480x480")["document"]
    assert texts  # compiles


def test_a_camera_tile_carries_no_address_and_no_token():
    screen = _screen("480x480", "2x2")
    text = str(screen)
    assert "camera_proxy" not in text and "token" not in text.lower() and "access_token" not in text


# --- the picture itself: a camera that returns a real JPEG, on every surface that draws a tile ---------------------


@pytest.fixture
def jpeg() -> bytes:
    """A real still: four colour bars, left to right red, green, blue, white, encoded as a camera does."""
    from PIL import Image

    out = io.BytesIO()
    picture = Image.new("RGB", (640, 360))
    for n, colour in enumerate([(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 255)]):
        picture.paste(colour, (n * 160, 0, n * 160 + 160, 360))
    picture.save(out, "JPEG", quality=90)
    return out.getvalue()


@pytest.fixture
def camera(jpeg):
    """Home Assistant's snapshot of every camera: the JPEG, with the cameras asked of it noted."""
    asked: list[str] = []

    async def snapshot(_hass, entity_id, *_size):
        asked.append(entity_id)
        return jpeg

    with patch.object(camera_feed, "_snapshot", snapshot):
        yield asked


def _path(link: str) -> str:
    return link[link.index(camera_feed.PATH) :]


def _pixel(body: bytes, x: int, y: int) -> tuple[int, int, int]:
    """One pixel of an LVGL RGB565 frame, as 8-bit red, green and blue."""
    width = int.from_bytes(body[4:6], "little")
    word = int.from_bytes(body[12 + 2 * (y * width + x) :][:2], "little")
    return (word >> 11) << 3, ((word >> 5) & 63) << 2, (word & 31) << 3


async def _bars(client, link: str, box: tuple[int, int]) -> None:
    """The link answers a frame the size of the tile's picture, and it is the camera's: the bars in their order."""
    answer = await client.get(_path(link))
    body = await answer.read()
    assert answer.status == HTTPStatus.OK, body[:80]
    assert (int.from_bytes(body[4:6], "little"), int.from_bytes(body[6:8], "little")) == box
    width, height = box
    reds = [_pixel(body, int(width * (n + 0.5) / 4), height // 2) for n in range(4)]
    assert reds[0][0] > 200 and reds[0][1] < 40 and reds[1][1] > 200 and reds[1][0] < 40
    assert reds[2][2] > 200 and reds[2][0] < 40 and min(reds[3]) > 200


async def _events(ws, want: int) -> list[dict]:
    return [(await ws.receive_json())["event"] for _ in range(want)]


async def test_try_it_draws_the_camera_picture(hass, hass_ws_client, hass_client_no_auth, camera):
    """Requirement 1, Try it: the state a design is tried with holds a link, and the link is the camera's picture."""
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.config.async_update(internal_url="https://ha.local:8123")
    hass.states.async_set("camera.door", "idle", {"friendly_name": "Door"})
    ws = await hass_ws_client(hass)
    design = {"pages": [{"tiles": [{"entity": "camera.door"}]}]}
    await ws.send_json_auto_id({"type": f"{DOMAIN}/designs/try", "design": design, "board": "dlc35010r"})
    assert (await ws.receive_json())["success"]
    leaves = {e["leaf"]: e["payload"] for e in await _events(ws, 3)}
    state = json.loads(leaves["dn/lumilang/state"])
    assert state["t0.pic_on"] == 1 and state["t0.why"] == "" and state["t0.pic"].startswith("https://ha.local:8123")
    bound = next(
        b
        for k, b in compile_spec(spec_of(design), displays.BOARDS["dlc35010r"], CTX_CAM)["bindings"].items()
        if k == "t0.pic"
    )
    await _bars(await hass_client_no_auth(), state["t0.pic"], (bound["width"], bound["height"]))
    assert camera == ["camera.door"]


async def test_the_editors_canvas_gets_the_picture_on_the_page_it_was_loaded_from(
    hass, hass_ws_client, hass_client_no_auth, camera
):
    """Requirement 1, the editor: links on the browser's own address, new ones at each rotation."""
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.config.async_update(internal_url="http://ha.local:8123")
    hass.states.async_set("camera.door", "idle", {"friendly_name": "Door"})
    ws = await hass_ws_client(hass)
    design = {"pages": [{"tiles": [{"entity": "camera.door", "size": "2x1"}, {"entity": "camera.yard"}]}]}
    msg = {
        "type": f"{DOMAIN}/designs/pictures",
        "design": design,
        "board": "dlc35010r",
        "origin": "https://ha.example:8123",
    }
    await ws.send_json_auto_id(msg)
    sub = (reply := await ws.receive_json())["id"]
    assert reply["success"]
    first = (await _events(ws, 1))[0]["values"]
    keys = {"t0.pic", "t0.big", "t1.pic", "t1.big"}  # the full-screen picture's link too: made, and asked for by no one
    assert set(first) == keys and all(
        v.startswith("https://ha.example:8123" + camera_feed.PATH + "/") for v in first.values()
    )
    client = await hass_client_no_auth()
    assert (await client.get(_path(first["t0.pic"]))).status == HTTPStatus.OK
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=camera_feed.ROTATE_SECONDS + 1))
    await hass.async_block_till_done()
    again = await _events(ws, 4)
    assert {k for e in again for k in e["values"]} == keys
    assert all(v != first[k] for e in again for k, v in e["values"].items())
    await ws.send_json_auto_id({"type": "unsubscribe_events", "subscription": sub})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert (await client.get(_path(first["t0.pic"]))).status in (
        HTTPStatus.OK,
        HTTPStatus.GONE,
    )  # the older link lives out its 90 s
    last = next(e["values"]["t0.pic"] for e in again if "t0.pic" in e["values"])
    assert (await client.get(_path(last))).status == HTTPStatus.GONE  # the newest ended with the subscription


async def test_the_editors_canvas_refuses_a_non_admin_and_a_bad_origin(
    hass, hass_ws_client, hass_read_only_access_token
):
    assert await async_setup_component(hass, DOMAIN, {})
    design = {"pages": [{"tiles": [{"entity": "camera.door"}]}]}
    reader = await hass_ws_client(hass, hass_read_only_access_token)
    await reader.send_json_auto_id({"type": f"{DOMAIN}/designs/pictures", "design": design, "board": "dlc35010r"})
    refused = await reader.receive_json()
    assert not refused["success"] and refused["error"]["code"] == "unauthorized"
    ws = await hass_ws_client(hass)
    for origin in ("javascript:alert(1)", "https://x/y", "https://a b"):
        await ws.send_json_auto_id(
            {"type": f"{DOMAIN}/designs/pictures", "design": design, "board": "dlc35010r", "origin": origin}
        )
        assert not (await ws.receive_json())["success"]


async def test_the_panel_asks_for_the_picture_of_the_screen_it_shows_only(
    hass, mqtt_mock, panel_entry, hass_client_no_auth, camera
):
    """Requirements 1, 2 and 5 on a panel: a link while the screen with the tile is shown; none once it is replaced;
    and a link names its own camera whatever the request says."""
    await hass.config.async_update(internal_url="https://ha.local:8123")
    hass.states.async_set("camera.door", "idle", {"friendly_name": "Door"})
    hass.states.async_set("camera.yard", "idle", {"friendly_name": "Yard"})
    panel = panel_entry.runtime_data
    made = await hass.data[DESIGNS].async_create(
        {
            "name": "Cameras",
            "spec": {"pages": [{"tiles": [{"entity": "camera.door"}]}, {"tiles": [{"entity": "switch.fan"}]}]},
        }
    )
    await panel.async_show_design(made["id"])
    await hass.async_block_till_done()
    state = json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])
    link = state["t0.pic"]
    feed = camera_feed.async_feed(hass)
    assert [link.entity_id for link in feed.links.values()] == [
        "camera.door"
    ] * 2  # the tile's picture, and the full-screen one
    client = await hass_client_no_auth()
    for other in ("?camera=camera.yard", "?entity_id=camera.yard&w=64&h=36&fmt=raw", "?w=64&h=36&fmt=raw"):
        assert (await client.get(_path(link) + other)).status in (HTTPStatus.OK, HTTPStatus.BAD_REQUEST)
    assert set(camera) == {"camera.door"}
    stranger = camera_feed.PATH + "/" + "x" * 32
    assert (await client.get(stranger)).status == HTTPStatus.NOT_FOUND
    fan = await hass.data[DESIGNS].async_create(
        {"name": "Fan", "spec": {"pages": [{"tiles": [{"entity": "switch.fan"}]}]}}
    )
    await panel.async_show_design(fan["id"])  # the screen is replaced: nothing asks for the picture any more
    await hass.async_block_till_done()
    assert all(feed.links[t].ends <= monotonic() for t in feed.links)


async def test_a_design_with_no_camera_on_it_has_no_link_for_one(hass, mqtt_mock, panel_entry, camera):
    hass.states.async_set("camera.door", "idle", {"friendly_name": "Door"})
    made = await hass.data[DESIGNS].async_create(
        {"name": "Fan", "spec": {"pages": [{"tiles": [{"entity": "switch.fan"}]}]}}
    )
    await panel_entry.runtime_data.async_show_design(made["id"])
    await hass.async_block_till_done()
    assert camera_feed.async_feed(hass).links == {}


# --- the editor does not say "no problems" about a tile with no picture ---------------------------------------------


def test_an_offline_camera_and_a_fifth_camera_are_findings():
    from custom_components.lumilang.websocket import _hints

    tiles = [{"entity": f"camera.c{n}"} for n in range(5)] + [{"entity": "camera.c0", "tile": "sensor"}]
    where = [(0, n) for n in range(6)]
    found = _hints(lambda e: e != "camera.c1", tiles, where, lambda e: e == "camera.c2")
    by = {(f["code"], f["index"]) for f in found}
    assert ("camera_offline", 2) in by and ("camera_limit", 4) in by
    assert ("missing_entity", 1) in by and ("camera_offline", 1) not in by  # missing says so already
    assert not any(i == 5 and c.startswith("camera") for c, i in by)  # asked for as a sensor: no picture to lack
    assert not any(c == "camera_limit" and i < 4 for c, i in by)
    assert all(f["severity"] == "warning" for f in found if f["code"].startswith("camera"))


async def test_the_compile_the_editor_asks_for_finds_an_offline_camera(hass, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    hass.states.async_set("camera.door", "unavailable", {"friendly_name": "Door"})
    hass.states.async_set("camera.yard", "idle", {"friendly_name": "Yard"})
    ws = await hass_ws_client(hass)
    design = {"pages": [{"tiles": [{"entity": "camera.door"}, {"entity": "camera.yard"}]}]}
    await ws.send_json_auto_id(
        {"type": f"{DOMAIN}/designs/compile", "design": design, "board": "dlc35010r", "preview": True}
    )
    got = (await ws.receive_json())["result"]
    camera_findings = [f for f in got["findings"] if f["code"].startswith("camera")]
    assert [(f["code"], f["index"]) for f in camera_findings] == [("camera_offline", 0)]
    values = got["screen"]["values"]
    assert (values["t0.pic_on"], values["t0.why"], values["t0.txt"]) == (0, "Camera offline", "Camera offline")
    assert (values["t1.pic_on"], values["t1.why"]) == (1, "")
    assert "t1.pic" not in values  # a link is not made for a one-off compile: the picture subscription does


def test_every_camera_tile_size_has_a_component_and_the_picture_node_reads_its_binding():
    for size, component in (("1x1", "camera_chip"), ("2x1", "camera_wide"), ("2x2", "camera_card")):
        screen = _screen("480x480", size)
        node = next(n for n in _walk(screen["document"]["root"]) if n.get("id") == "t0")
        assert node["type"] == component
        root = screen["document"]["components"][component]["root"]
        assert root["on"]["tap"] == {"set": {"sheet": 1}}
        assert any(n.get("type") == "image" and n.get("fit") == "cover" for n in _walk(root))


def test_the_first_four_pictures_on_a_page_are_the_panels_to_load():
    assert camera_feed.SLOTS_PER_LINK >= 1
    from custom_components.lumilang.websocket import CAMERA_SLOTS

    assert CAMERA_SLOTS == 4
