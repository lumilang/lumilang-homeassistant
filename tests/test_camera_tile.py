"""A camera tile shows the camera's picture (HA-170): bound to the feed, tapped open full screen, saying why when it has none."""

from __future__ import annotations

import pytest

from custom_components.lumilang import display as displays
from custom_components.lumilang.spec import Context, compile_spec
from custom_components.lumilang.tiles import Entity, default_kind, default_size

from .test_spec import CTX, ENTITIES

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
