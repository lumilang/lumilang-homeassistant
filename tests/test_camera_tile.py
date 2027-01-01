"""A camera tile shows the camera's picture (HA-170): bound to the feed, opened full screen, saying why it has none."""

from __future__ import annotations

from datetime import timedelta
from http import HTTPStatus
import io
import json
from pathlib import Path
from time import monotonic
from unittest.mock import AsyncMock, patch

from homeassistant.helpers.network import NoURLAvailableError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from PIL import Image
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang import camera_feed, display as displays, tiles
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.designs import DESIGNS, spec_of
from custom_components.lumilang.spec import Context, compile_spec
from custom_components.lumilang.tiles import Entity, camera_opens, default_kind, default_size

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
    assert "pic" in str(image["src"]) and image["hidden"] == "{pic_on == 0 || pic == '' || pic_age > 30}"
    assert "t0.why" in screen["bindings"] and "t0.pic_on" in screen["bindings"]


@pytest.mark.parametrize("size", ["1x1", "2x1", "2x2"])
def test_a_panel_cut_off_from_home_assistant_shows_no_old_picture(size):  # @req HA-170
    """Nothing Home Assistant sends reaches it: the panel counts the seconds since the last answer, and what stands in
    the picture's place shows exactly while the picture does not. An older firmware leaves the key at -1."""
    screen = _screen("800x480", size)
    node = next(n for n in _walk(screen["document"]["root"]) if n.get("id") == "t0")
    nodes = list(_walk(screen["document"]["components"][node["type"]]["root"]))
    image = next(n for n in nodes if n.get("type") == "image")
    assert image["age"] == "pic_age" and screen["state"]["t0.pic_age"] == -1
    assert camera_feed.STAND_SECONDS == 30 and image["hidden"].endswith("pic_age > 30}")
    assert [n["hidden"] for n in nodes if "pic_age <= 30" in str(n.get("hidden"))] == [
        "{pic_on == 1 && pic != '' && pic_age <= 30}"
    ]
    full = [n for layer in screen["document"].get("layers", []) for n in _walk(layer)]
    if big := next((n for n in full if n.get("type") == "image"), None):
        assert big["age"] == "t0.big_age" and big["hidden"] == "{t0.big == '' || t0.big_age > 30}"
        assert screen["state"]["t0.big_age"] == -1
        assert any(n.get("hidden") == "{t0.big != '' && t0.big_age <= 30}" for n in full)
    assert big or size != "1x1"


@pytest.mark.parametrize("language", ["en", "de"])
def test_a_picture_without_an_answer_says_for_how_long_and_blames_no_camera(language):  # @req HA-170
    """Cut off, the panel cannot know which end failed. What Home Assistant says of the camera keeps its own words."""
    texts = json.loads((Path(tiles.__file__).parent / "translations" / f"{language}.json").read_text("utf-8"))
    ctx = Context(CTX_CAM.entities, CTX_CAM.translations, CTX_CAM.temp_unit, texts["config_panel"]["panel"])
    screen = compile_spec({"tiles": [{"entity": "camera.door", "size": "2x2"}]}, BOARDS["800x480"], ctx)
    assert screen["state"]["t0.old"] == {"en": "No new picture for", "de": "Kein neues Bild seit"}[language]
    doc = screen["document"]
    for nodes, old, age, none in (
        (doc["components"], "{old}", "pic_age", "pic_on == 0 || pic == ''"),
        (doc["layers"], "{t0.old}", "t0.big_age", "t0.big == ''"),
    ):
        said = next(n for n in _walk(nodes) if str(n.get("text")).startswith(old))
        assert said["text"] == f"{old} {{{age} < 120 ? {age} : floor({age} / 60)}}{{{age} < 120 ? ' s' : ' min'}}"
        assert said["hidden"].endswith(f"!= '' || {none}}}")  # in turn with what Home Assistant says of the camera
        assert any(str(n.get("hidden")).endswith(f"!= '' || !({none})}}") for n in _walk(nodes))


def test_the_picture_is_asked_for_only_while_the_camera_has_one():
    on = _screen("480x480")["bindings"]["t0.pic_on"]
    assert on["as"] == "number" and "'unavailable'" in on["template"] and "camera.door" in on["template"]
    # not the camera's entity_picture: Home Assistant gives every camera one, so it says nothing about a picture
    assert "entity_picture" not in on["template"]


def test_a_tap_opens_the_camera_full_screen_with_no_round_trip():
    screen = _screen("800x480", "2x2")
    node = next(n for n in _walk(screen["document"]["root"]) if n.get("id") == "t0")
    root = screen["document"]["components"][node["type"]]["root"]
    assert root["on"]["tap"] == {"set": {"sheet": 1}}
    assert screen["state"]["t0.sheet"] == 0
    big = screen["bindings"]["t0.big"]
    assert big["camera"] == "camera.door" and big["fit"] == "contain" and big["pace"] == 1
    layer = next(n for n in screen["document"]["layers"] if n["id"] == "t0s")
    assert layer["hidden"] and any("t0.big" in str(n.get("src")) for n in _walk(layer))


def _opens(screen: dict, tid: str = "t0") -> bool:
    """Whether the tile opens full screen; a tile that does not has nothing left of it: no tap, layer, link or state."""
    doc = screen["document"]
    node = next(n for n in _walk(doc["root"]) if n.get("id") == tid)
    tapped = any("on" in n for n in _walk(doc["components"][node["type"]]["root"]))
    layered = any(n["id"] == f"{tid}s" for n in doc.get("layers", []))
    left = {tapped, layered, f"{tid}.big" in screen["bindings"], f"{tid}.sheet" in screen["state"]}
    assert len(left) == 1, left
    return left.pop()


CAM = {"entity": "camera.door"}
FAN = {"entity": "switch.fan"}


@pytest.mark.parametrize(
    ("board", "spec", "opens"),
    [
        # The tile fills a landscape glass: the same picture in the same size.
        ("800x480", {"pages": [{"fill": True, "tiles": [CAM]}]}, False),
        ("800x480", {"layout": "focus", "tiles": [CAM]}, False),
        ("320x240", {"tiles": [CAM]}, False),
        # Clearly larger.
        ("800x480", {"tiles": [CAM]}, True),
        ("320x240", {"tiles": [CAM | {"size": "1x1"}]}, True),
        ("320x240", {"tiles": [CAM | {"size": "2x1"}]}, True),
        # As large, but the tile cuts off much: a strip, a half page, a square glass; not where it shows all of it.
        ("800x480", {"layout": "hero", "tiles": [CAM, FAN]}, True),
        ("800x480", {"layout": "split", "tiles": [CAM, FAN]}, True),
        ("800x480", {"pages": [{"fill": True, "tiles": [CAM, FAN]}]}, True),
        ("480x480", {"layout": "focus", "tiles": [CAM]}, True),
        ("480x480", {"layout": "focus", "tiles": [CAM | {"fit": "contain"}]}, False),
        ("480x480", {"layout": "focus", "tiles": [CAM | {"fit": "fill"}]}, False),
    ],
)
def test_a_tile_opens_full_screen_only_where_that_shows_more(board, spec, opens):  # @req HA-170
    assert _opens(compile_spec(spec, BOARDS[board], CTX_CAM)) is opens


@pytest.mark.parametrize(
    ("box", "fit", "opens"),
    [
        ((400, 225), "cover", True),  # 1.3 times it is 520 wide
        ((401, 226), "contain", False),
        ((520, 235), "cover", False),  # cuts 20 % of its height
        ((520, 230), "cover", True),
        ((520, 100), "fill", True),
    ],
)
def test_what_counts_as_showing_more(box, fit, opens):  # @req HA-170
    assert camera_opens(box, (520, 400), fit) is opens


def test_a_glass_without_touch_has_no_full_screen_picture():  # @req HA-170
    glass = displays.from_dict({"w": 800, "h": 480, "dpi": 133, "touch": False})
    assert not _opens(compile_spec({"tiles": [CAM]}, glass, CTX_CAM))


def test_a_tap_on_the_open_picture_or_its_reason_closes_it_and_the_x_stays():  # @req HA-170
    layer = next(n for n in _screen("800x480")["document"]["layers"] if n["id"] == "t0s")
    taps = [n for n in _walk(layer) if n.get("on")]
    assert [n["id"] for n in taps] == ["t0s_x", "t0s_pic"]
    assert all(n["on"] == {"tap": {"set": {"t0.sheet": 0}}} for n in taps)
    picture, reason = taps[1]["children"]
    assert picture["type"] == "image" and reason["children"]


def test_the_covered_tile_has_no_link_and_its_fit_is_still_read():  # @req HA-170
    for size in ("1x1", "2x1", "2x2"):
        doc = _screen("800x480", size)["document"]
        node = next(n for n in _walk(doc["root"]) if n.get("id") == "t0")
        image = next(n for n in _walk(doc["components"][node["type"]]) if n.get("type") == "image")
        assert image["src"] == "{sheet == 1 ? '' : pic}"
        assert camera_feed.picture_styles(doc)["t0.pic"] == ("cover", None)


def test_a_camera_that_is_offline_says_why_in_words():
    assert "unavailable" in _screen("480x480", entity="camera.yard")["bindings"]["t0.why"]["template"]
    texts = _screen("480x480")["document"]
    assert texts  # compiles


def test_a_camera_tile_carries_no_address_and_no_token():
    screen = _screen("480x480", "2x2")
    text = str(screen)
    assert "camera_proxy" not in text and "token" not in text.lower() and "access_token" not in text


# --- the picture itself: a camera that returns a real JPEG, as a panel is given it ---------------------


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
    return link[link.index(camera_feed.PATH) :].split("?")[0]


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


async def test_try_it_is_given_a_link_that_serves_the_camera_picture(hass, hass_ws_client, hass_client_no_auth, camera):
    """The state Try it sends holds a link, and the link serves the camera's picture, in the box the tile draws.

    (The browser's renderer does not fetch it yet: HA-170 not covered.)"""
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.config.async_update(internal_url="https://ha.local:8123")
    hass.states.async_set("camera.door", "idle", {"friendly_name": "Door"})
    ws = await hass_ws_client(hass)
    design = {"pages": [{"tiles": [{"entity": "camera.door"}]}]}
    await ws.send_json_auto_id({"type": f"{DOMAIN}/designs/try", "design": design, "board": "dlc35010r"})
    assert (await ws.receive_json())["success"]
    leaves = {e["leaf"]: e["payload"] for e in await _events(ws, 3)}
    state = json.loads(leaves["dn/lumilang/state"])
    assert (
        state["t0.pic_on"] == 1
        and state["t0.why"] == "Camera sends no picture"
        and state["t0.pic"].startswith("https://ha.local:8123")
    )
    bound = next(
        b
        for k, b in compile_spec(spec_of(design), displays.BOARDS["dlc35010r"], CTX_CAM)["bindings"].items()
        if k == "t0.pic"
    )
    await _bars(await hass_client_no_auth(), state["t0.pic"], (bound["width"], bound["height"]))
    assert camera == ["camera.door"]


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
            "spec": {"pages": [{"tiles": [CAM | {"size": "2x1"}]}, {"tiles": [FAN]}]},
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


def test_a_fifth_camera_on_a_page_is_a_finding():
    from custom_components.lumilang.websocket import _hints

    tiles = [{"entity": f"camera.c{n}"} for n in range(5)] + [{"entity": "camera.c0", "tile": "sensor"}]
    found = _hints(lambda e: e != "camera.c1", tiles, [(0, n) for n in range(6)])
    by = {(f["code"], f["index"]) for f in found}
    assert ("camera_limit", 4) in by and ("missing_entity", 1) in by
    assert not any(i == 5 and c.startswith("camera") for c, i in by)  # asked for as a sensor: no picture to lack
    assert not any(c == "camera_limit" and i < 4 for c, i in by)
    assert all(f["severity"] == "warning" for f in found if f["code"].startswith("camera"))


async def test_the_compile_the_editor_asks_for_says_why_an_offline_camera_has_no_picture(hass, hass_ws_client):
    """Requirement 4: the tile says why, and the editor does not call the design problem-free: the wiring check that
    names an unavailable entity (HA-11) covers the camera tile as it does any other."""
    assert await async_setup_component(hass, DOMAIN, {})
    hass.states.async_set("camera.door", "unavailable", {"friendly_name": "Door"})
    hass.states.async_set("camera.yard", "idle", {"friendly_name": "Yard"})
    ws = await hass_ws_client(hass)
    design = {"pages": [{"tiles": [{"entity": "camera.door"}, {"entity": "camera.yard"}]}]}
    await ws.send_json_auto_id(
        {"type": f"{DOMAIN}/designs/compile", "design": design, "board": "dlc35010r", "preview": True}
    )
    got = (await ws.receive_json())["result"]
    assert [(f["code"], f["index"]) for f in got["findings"] if f.get("index") == 0] == [("binding_unavailable", 0)]
    assert not [f for f in got["findings"] if f.get("index") == 1]
    values = got["screen"]["values"]
    assert (values["t0.pic_on"], values["t0.why"], values["t0.txt"]) == (0, "Camera offline", "Camera offline")
    assert (values["t1.pic_on"], values["t1.why"]) == (
        1,
        "Camera sends no picture",
    )  # shown only while its link is empty
    assert "t1.pic" not in values  # a link is made for a panel that shows the screen, not for a one-off compile


def test_every_camera_tile_size_has_a_component_and_the_picture_node_reads_its_binding():
    for size, component in (("1x1", "camera_chip"), ("2x1", "camera_wide"), ("2x2", "camera_card")):
        screen = _screen("800x480", size)
        node = next(n for n in _walk(screen["document"]["root"]) if n.get("id") == "t0")
        assert node["type"] == component
        root = screen["document"]["components"][component]["root"]
        assert root["on"]["tap"] == {"set": {"sheet": 1}}
        assert any(n.get("type") == "image" and n.get("fit") == "cover" for n in _walk(root))


def test_the_first_four_pictures_on_a_page_are_the_panels_to_load():
    assert camera_feed.SLOTS_PER_LINK >= 1
    from custom_components.lumilang.websocket import CAMERA_SLOTS

    assert CAMERA_SLOTS == 4


async def test_a_camera_that_sends_nothing_takes_the_picture_off_the_panels_tile(
    hass, mqtt_mock, panel_entry, hass_client_no_auth
):
    """Requirement 4 for a camera that is there and gives no picture: the tile's link goes empty, which the document
    answers with the reason; it comes back after FAULT_SECONDS so the panel asks again."""
    await hass.config.async_update(internal_url="https://ha.local:8123")
    hass.states.async_set("camera.door", "idle", {"friendly_name": "Door"})
    made = await hass.data[DESIGNS].async_create(
        {"name": "Door", "spec": {"pages": [{"tiles": [{"entity": "camera.door"}]}]}}
    )
    await panel_entry.runtime_data.async_show_design(made["id"])
    await hass.async_block_till_done()
    link = json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])["t0.pic"]
    client, feed = await hass_client_no_auth(), camera_feed.async_feed(hass)

    async def nothing(*_args):
        raise camera_feed.Refused("not an image")

    mqtt_mock.async_publish.reset_mock()
    with patch.object(camera_feed, "_snapshot", nothing):
        for _ in range(camera_feed.FAULT_AFTER):
            assert (await client.get(_path(link))).status == HTTPStatus.SERVICE_UNAVAILABLE
            for slot in feed.slots.values():
                slot.fetched = monotonic() - 100  # the failing source's wait is over
    await hass.async_block_till_done()
    for seconds in (5, 6):  # the debounced patch that carries it
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
        await hass.async_block_till_done()
    sent = [
        json.loads(p) for p, _ in published(mqtt_mock, "dn/lumilang/patch") + published(mqtt_mock, "dn/lumilang/state")
    ]
    assert any(m.get("t0.pic") == "" for m in sent), sent


async def test_the_editors_canvas_gets_a_link_now_and_at_each_rotation_and_none_after_it_closes(
    hass, hass_ws_client, hass_client_no_auth, camera
):
    """Requirement 1, the editor's canvas (HA-170): the links of the cameras of the open design, at once and at each
    rotation, that serve the camera's picture, and end with the subscription."""
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.config.async_update(internal_url="http://ha.local:8123")
    hass.states.async_set("camera.door", "idle", {"friendly_name": "Door"})
    ws = await hass_ws_client(hass)
    design = {"pages": [{"tiles": [CAM | {"size": "2x1"}, {"entity": "camera.yard", "size": "1x1"}]}]}
    await ws.send_json_auto_id({"type": f"{DOMAIN}/designs/pictures", "design": design, "board": "dlc35010r"})
    sub = (reply := await ws.receive_json())["id"]
    assert reply["success"]
    first = (await _events(ws, 1))[0]["values"]
    keys = {"t0.pic", "t0.big", "t1.pic", "t1.big"}  # the full-screen picture's link too: made, and asked for by no one
    assert set(first) == keys and all(
        v.startswith("http://ha.local:8123" + camera_feed.PATH + "/") for v in first.values()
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
    last = next(e["values"]["t0.pic"] for e in again if "t0.pic" in e["values"])
    assert (await client.get(_path(last))).status == HTTPStatus.GONE  # the newest ended with the subscription
    assert camera_feed.async_feed(hass).diagnostics()["links"] == 0  # all ended


async def test_the_editor_is_told_why_a_camera_has_no_picture_until_it_has_one(
    hass, hass_ws_client, hass_client_no_auth
):
    """Requirement 4 in the editor: per tile, from the first failure on, also once the link went empty."""
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.config.async_update(internal_url="http://ha.local:8123")
    hass.states.async_set("camera.door", "idle", {"friendly_name": "Door"})
    ws, client = await hass_ws_client(hass), await hass_client_no_auth()
    design = {"pages": [{"tiles": [{"entity": "camera.door", "size": "2x1"}]}]}
    await ws.send_json_auto_id({"type": f"{DOMAIN}/designs/pictures", "design": design, "board": "dlc35010r"})
    assert (await ws.receive_json())["success"]
    link = (await _events(ws, 1))[0]["values"]["t0.pic"]
    feed = camera_feed.async_feed(hass)

    async def fetch(answer) -> int:
        for slot in feed.slots.values():
            slot.fetched = monotonic() - 100  # the failing source's wait is over
        for raw in feed.raws.values():
            raw.at = monotonic() - 100
        with patch.object(camera_feed, "_snapshot", answer):
            return (await client.get(_path(link))).status

    nothing = AsyncMock(side_effect=camera_feed.Refused("not an image"))
    drawn = io.BytesIO()
    Image.new("RGB", (64, 48), "red").save(drawn, "PNG")
    picture = AsyncMock(return_value=drawn.getvalue())
    assert await fetch(nothing) == HTTPStatus.SERVICE_UNAVAILABLE
    assert (await _events(ws, 1))[0] == {"values": {}, "reasons": {"t0.pic": "not an image"}}
    assert await fetch(nothing) == HTTPStatus.SERVICE_UNAVAILABLE
    assert (await _events(ws, 1))[0] == {"values": {"t0.pic": ""}}  # no link, and the reason is not taken back
    assert await fetch(picture) == HTTPStatus.OK
    assert (await _events(ws, 1))[0] == {"values": {}, "reasons": {"t0.pic": None}}
    # One miss with a picture on the glass is no missing picture; the second in a row takes it away, and is.
    assert await fetch(nothing) == HTTPStatus.OK
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await fetch(picture) == HTTPStatus.OK
    await hass.async_block_till_done(wait_background_tasks=True)
    for said in (HTTPStatus.OK, HTTPStatus.SERVICE_UNAVAILABLE):  # the old picture goes with the second miss
        assert await fetch(nothing) == said
        await hass.async_block_till_done(wait_background_tasks=True)
    assert (await _events(ws, 1))[0]["reasons"] == {"t0.pic": "not an image"}  # the next event after None: no miss told


async def test_the_editor_is_told_when_home_assistant_has_no_address_for_a_link(hass, hass_ws_client, camera):
    assert await async_setup_component(hass, DOMAIN, {})
    hass.states.async_set("camera.door", "idle", {"friendly_name": "Door"})
    ws = await hass_ws_client(hass)
    design = {"pages": [{"tiles": [{"entity": "camera.door", "size": "2x1"}]}]}
    with patch.object(camera_feed, "base_url", side_effect=NoURLAvailableError):
        await ws.send_json_auto_id({"type": f"{DOMAIN}/designs/pictures", "design": design, "board": "dlc35010r"})
        assert (await ws.receive_json())["success"]
        told = await _events(ws, 3)
    assert {k: v for e in told for k, v in e.get("reasons", {}).items()} == dict.fromkeys(
        ("t0.pic", "t0.big"), "no address"
    )


async def test_the_editors_canvas_links_are_for_an_admin_and_for_a_design_with_a_camera_only(
    hass, hass_ws_client, hass_read_only_access_token, camera
):
    assert await async_setup_component(hass, DOMAIN, {})
    design = {"pages": [{"tiles": [{"entity": "camera.door"}]}]}
    reader = await hass_ws_client(hass, hass_read_only_access_token)
    await reader.send_json_auto_id({"type": f"{DOMAIN}/designs/pictures", "design": design, "board": "dlc35010r"})
    refused = await reader.receive_json()
    assert not refused["success"] and refused["error"]["code"] == "unauthorized"
    assert camera_feed.async_feed(hass).diagnostics()["links"] == 0  # a refused person gets no link
    ws = await hass_ws_client(hass)
    plain = {"pages": [{"tiles": [{"entity": "switch.fan"}]}]}
    await ws.send_json_auto_id({"type": f"{DOMAIN}/designs/pictures", "design": plain, "board": "dlc35010r"})
    assert (await ws.receive_json())["success"]
    await hass.async_block_till_done()
    assert camera_feed.async_feed(hass).diagnostics()["links"] == 0  # a design with no camera has no link


async def test_the_design_the_editor_saves_and_compiles_holds_no_link(hass, hass_ws_client, camera):
    """The links are made for the browser that has the design open, never written into it or its compile."""
    assert await async_setup_component(hass, DOMAIN, {})
    hass.states.async_set("camera.door", "idle", {"friendly_name": "Door"})
    ws = await hass_ws_client(hass)
    design = {"pages": [{"tiles": [{"entity": "camera.door"}]}]}
    await ws.send_json_auto_id(
        {"type": f"{DOMAIN}/designs/compile", "design": design, "board": "dlc35010r", "preview": True}
    )
    got = (await ws.receive_json())["result"]
    assert camera_feed.PATH not in json.dumps(got)
