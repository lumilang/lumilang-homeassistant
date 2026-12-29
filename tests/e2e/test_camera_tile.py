"""A camera tile asks for the camera (HA-170), on a real Home Assistant with its generated scene cameras (fake_camera).

What a panel is given is the link in its state: fetched here as the firmware's fetch does, it must be the scene as one
LVGL frame the size of the box the tile draws. The browser's renderer (render.wasm and panel.js, which draw the
editor's canvas, Try it and the browser panel) does not fetch a picture link yet, so what these show there is the
tile's frame with the loading box: the screenshots go to $E2E_ARTIFACTS. The editor must not say "No issues" for a
camera that has none.
"""

from __future__ import annotations

from collections.abc import Iterator
import io
import os
from typing import Any
from urllib.request import urlopen

from PIL import Image
from playwright.sync_api import Page
import pytest

from .fixtures import wait_for
from .test_usability import _editor, _tile
from .test_virtual import add_virtual
from .test_virtual_panel import ChromePanel, chrome  # noqa: F401 - chrome is a fixture
from .touch import tap

SCENE_COLOURS = 40  # distinct colours (the 565 words, 4 bits a channel) a generated scene has; a solid frame has one


def keep(page: Page, name: str) -> bytes:
    shot = page.screenshot()
    if out := os.environ.get("E2E_ARTIFACTS"):
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, name), "wb") as f:
            f.write(shot)
    return shot


def frame_of(base: str, link: str) -> tuple[tuple[int, int], int]:
    """The LVGL RGB565 frame a link serves on the stack at `base` (HA's own address for a panel is not the stack's
    port): its width and height, and how many distinct colours it holds."""
    with urlopen(base + link[link.index("/api/lumilang/camera/") :], timeout=60) as answer:
        body = answer.read()
    width, height = int.from_bytes(body[4:6], "little"), int.from_bytes(body[6:8], "little")
    assert len(body) == 12 + 2 * width * height
    words = {int.from_bytes(body[12 + 2 * n :][:2], "little") >> 1 & 0x7BEF for n in range(0, width * height, 7)}
    return (width, height), len(words)


@pytest.fixture
def cameras(ha) -> Iterator[Any]:
    entry_id, _ = add_virtual(ha)  # the menu's entry is what loads lumilang and its commands on a fresh HA
    made: list[str] = []

    def make(*tiles: dict) -> str:
        pages = [{"title": "Cameras", "tiles": list(tiles)}]
        made.append(ha.ws(type="lumilang/designs/create", name="Cameras", board="dlc35010r", pages=pages)["id"])
        return made[-1]

    yield make
    for design_id in made:
        ha.ws(type="lumilang/designs/delete", design_id=design_id)
    ha.rest("DELETE", f"/api/config/config_entries/entry/{entry_id}")


def test_the_editor_draws_the_camera_tile_and_calls_an_offline_camera_a_problem(stack, ha, chrome, cameras):  # noqa: F811
    tiles = [{"entity": "camera.fake_front_door", "size": "2x1"}, {"entity": "camera.fake_unavailable", "size": "2x1"}]
    page = _editor(chrome, stack, cameras(*tiles))
    try:
        _tile(page, 1).wait_for()
        keep(page, "camera-editor.png")
        wait_for(lambda: page.get_by_text("1 issue").count(), "the offline camera counted as an issue", 30)
        page.get_by_text("1 issue").click()
        page.get_by_text("is unavailable in Home Assistant right now").first.wait_for(timeout=10_000)
        assert page.get_by_text("No issues").count() == 0
        keep(page, "camera-editor-issue.png")
    finally:
        page.context.close()


def test_try_it_opens_the_camera_full_screen_on_a_tap(stack, ha, chrome, cameras):  # noqa: F811
    page = _editor(chrome, stack, cameras({"entity": "camera.fake_nursery"}))
    try:
        page.get_by_role("button", name="Try it").click()
        page.wait_for_timeout(2000)
        before = keep(page, "camera-try.png")
        glass = page.locator(".glass").first.bounding_box()  # the tile fills the page: its middle is on the tile
        tap(page, glass["x"] + glass["width"] / 2, glass["y"] + glass["height"] / 2)
        page.wait_for_timeout(2000)
        after = keep(page, "camera-try-full.png")
        crop = (glass["x"], glass["y"], glass["x"] + glass["width"], glass["y"] + glass["height"])
        was, now = (Image.open(io.BytesIO(s)).convert("RGB").crop(crop) for s in (before, after))
        assert was.tobytes() != now.tobytes()  # the tile became the full-screen sheet: its close key and the name
    finally:
        page.context.close()


def test_a_panel_is_given_the_cameras_picture_at_the_tiles_box(stack, ha, chrome):  # noqa: F811
    p = ChromePanel(stack, ha, chrome)  # adds the virtual panel: its entry loads lumilang
    try:
        spec = {"title": "Cameras", "tiles": [{"entity": "camera.fake_garden"}]}
        ha.call("lumilang.show", device_id=p.device_id, spec=spec)
        wait_for(lambda: "/api/lumilang/camera/" in str(p.state.get("t0.pic")), "a link in the panel's state", 30)
        size, colours = frame_of(stack.url, p.state["t0.pic"])
        assert colours > SCENE_COLOURS and size[0] > size[1] > 0  # the scene, in a box wider than tall
        assert p.doc["id"] and "camera_proxy" not in str(p.doc) and "token" not in str(p.doc)
        keep(p.page, "camera-panel.png")
        wait_for(lambda: p.state.get("t0.pic_on") == 1, "the picture on in the panel's state", 30)
        ha.call("lumilang.show", device_id=p.device_id, spec={"title": "Light", "tiles": ["light.kitchen"]})
        wait_for(lambda: "t0.pic" not in p.state, "the camera's link gone from the panel's state", 30)
    finally:
        p.close()
