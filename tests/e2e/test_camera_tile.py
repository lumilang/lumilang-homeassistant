"""A camera tile asks for the camera (HA-170), on a real Home Assistant with its generated scene cameras (fake_camera).

What a panel is given is the link in its state: fetched here as the firmware's fetch does, it must be the scene as one
LVGL frame the size of the box the tile draws. The browser's renderer (render.wasm and panel.js, which draw the
editor's canvas, Try it and the browser panel) fetches the same link through the page's own address: its canvas must
come to hold the scene (pixels counted on the canvas) and, for a camera that cannot make a picture, say why. The
screenshots go to $E2E_ARTIFACTS. The editor must not say "No issues" for a camera that has none.
"""

from __future__ import annotations

from collections.abc import Iterator
import os
import struct
from typing import Any
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

from playwright.sync_api import Locator, Page
import pytest

from .fixtures import wait_for
from .test_usability import _editor, _tile
from .test_virtual import add_virtual
from .test_virtual_panel import ChromePanel, chrome, open_page  # noqa: F401 - chrome is a fixture
from .touch import tap

# Distinct colours (4 bits a channel) in the middle of a canvas, where the one tile on the glass keeps its picture: a
# generated scene holds dozens, the tile's flat frame and its text a handful.
COLOURS = """(canvas, [fx, fy, fw, fh]) => {
  const w = canvas.width, h = canvas.height;
  const box = [w * fx, h * fy, w * fw, h * fh].map(Math.floor);
  const d = canvas.getContext("2d").getImageData(...box).data, seen = new Set();
  for (let i = 0; i < d.length; i += 12) seen.add(((d[i] >> 4) << 8) | ((d[i + 1] >> 4) << 4) | (d[i + 2] >> 4));
  return seen.size;
}"""
PICTURED = 25  # colours in that middle once a scene is on it


MIDDLE = (0.2, 0.25, 0.6, 0.35)  # a canvas the glass fills; the tile is in its middle
CORNER = (0.0, 0.05, 0.35, 0.4)  # the browser panel's page: the first tile is at its top left


def colours(canvas: Locator, where: tuple[float, float, float, float] = MIDDLE) -> int:
    return canvas.evaluate(COLOURS, list(where))


def shows_the_scene(canvas: Locator, what: str, where: tuple[float, float, float, float] = MIDDLE) -> int:
    """Wait until that part of the canvas holds a scene's colours; how many it holds."""
    try:
        wait_for(lambda: colours(canvas, where) > PICTURED, f"{what}: the camera's picture on the canvas", 60)
    except TimeoutError as err:
        raise TimeoutError(f"{err} ({colours(canvas, where)} colours there)") from err
    return colours(canvas, where)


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


LOWER = (0.3, 0.6, 0.4, 0.25)  # empty under one 2x1 tile; the full-screen picture is there while it is open


def opens_and_closes_by_taps(page: Page, canvas: Locator, shot: str) -> None:
    glass = canvas.bounding_box()
    assert glass and colours(canvas, LOWER) < PICTURED
    for _ in range(2):  # closed once, it opens again
        # Both taps at one place, on the tile and on the open picture: neither acts twice, and the closing one does
        # not reach the tile that lies under it.
        tap(page, glass["x"] + glass["width"] / 2, glass["y"] + glass["height"] * 0.3)
        try:
            shows_the_scene(canvas, "the full-screen picture", LOWER)
            page.wait_for_timeout(1500)
            assert colours(canvas, LOWER) > PICTURED  # still open
        finally:
            keep(page, shot)
        tap(page, glass["x"] + glass["width"] / 2, glass["y"] + glass["height"] * 0.3)
        wait_for(lambda: colours(canvas, LOWER) < PICTURED, "the picture closed by the tap on it", 10)
        page.wait_for_timeout(1500)
        assert colours(canvas, LOWER) < PICTURED  # still closed


def test_a_tap_opens_the_camera_full_screen_and_a_tap_on_the_picture_closes_it(stack, ha, chrome, cameras):  # noqa: F811
    # In colour: the nursery's infrared picture has 14 shades there, too few to tell it from text.
    page = _editor(chrome, stack, cameras({"entity": "camera.fake_front_door", "size": "2x1"}))
    try:
        page.get_by_role("button", name="Try it").click()
        page.wait_for_timeout(2000)
        keep(page, "camera-try.png")
        opens_and_closes_by_taps(page, page.locator(".glass canvas").first, "camera-try-full.png")
    finally:
        page.context.close()


def test_on_the_browser_panel_too_a_tap_opens_the_camera_and_a_tap_closes_it(stack, ha, chrome):  # noqa: F811
    p = ChromePanel(stack, ha, chrome)
    try:
        size = {"w": 480, "h": 320, "dpi": 160, "shape": "rect"}
        ha.ws(type="lumilang/virtual/size", panel_id=p.id, size=size)
        wait_for(lambda: p.page.locator("lumilang-panel canvas").count(), "the panel's glass", 60)
        spec = {"title": "Cameras", "tiles": [{"entity": "camera.fake_front_door", "size": "2x1"}]}
        ha.call("lumilang.show", device_id=p.device_id, spec=spec)
        wait_for(lambda: p.state.get("t0.pic_on") == 1, "the picture on in the panel's state", 30)
        p.page.wait_for_timeout(2000)
        opens_and_closes_by_taps(p.page, p.page.locator("lumilang-panel canvas").first, "camera-panel-full.png")
    finally:
        p.close()


def test_a_panel_is_given_the_cameras_picture_at_the_tiles_box(stack, ha, chrome):  # noqa: F811
    p = ChromePanel(stack, ha, chrome)  # adds the virtual panel: its entry loads lumilang
    try:
        spec = {"title": "Cameras", "tiles": [{"entity": "camera.fake_garden"}]}
        ha.call("lumilang.show", device_id=p.device_id, spec=spec)
        wait_for(lambda: "/api/lumilang/camera/" in str(p.state.get("t0.pic")), "a link in the panel's state", 30)
        size, colours = frame_of(stack.url, p.state["t0.pic"])
        assert colours > SCENE_COLOURS and size[0] > size[1] > 0  # the scene, in a box wider than tall
        assert p.doc["id"] and "camera_proxy" not in str(p.doc) and "token" not in str(p.doc)
        wait_for(lambda: p.state.get("t0.pic_on") == 1, "the picture on in the panel's state", 30)
        ha.call("lumilang.show", device_id=p.device_id, spec={"title": "Light", "tiles": ["light.kitchen"]})
        wait_for(lambda: "t0.pic" not in p.state, "the camera's link gone from the panel's state", 30)
    finally:
        p.close()


def test_the_editor_glass_draws_the_cameras_picture(stack, ha, chrome, cameras):  # noqa: F811
    page = _editor(chrome, stack, cameras({"entity": "camera.fake_front_door"}))
    try:
        try:
            seen = shows_the_scene(page.locator(".glass canvas").first, "the editor")
        finally:
            keep(page, "camera-editor-picture.png")
        assert seen > PICTURED
    finally:
        page.context.close()


def test_try_it_draws_the_cameras_picture(stack, ha, chrome, cameras):  # noqa: F811
    page = _editor(chrome, stack, cameras({"entity": "camera.fake_garden"}))
    try:
        page.get_by_role("button", name="Try it").click()
        shows_the_scene(page.locator(".glass canvas").first, "Try it")
        keep(page, "camera-try-picture.png")
    finally:
        page.context.close()


def test_the_browser_panel_draws_the_cameras_picture(stack, ha, chrome):  # noqa: F811
    p = ChromePanel(stack, ha, chrome)
    try:
        wait_for(lambda: p.page.locator("lumilang-panel canvas").count(), "the panel's glass", 60)
        ha.call(
            "lumilang.show",
            device_id=p.device_id,
            spec={"title": "Cameras", "tiles": [{"entity": "camera.fake_front_door"}]},
        )
        wait_for(lambda: "/api/lumilang/camera/" in str(p.state.get("t0.pic")), "a link in the panel's state", 30)
        try:
            shows_the_scene(p.page.locator("lumilang-panel canvas").first, "the browser panel", CORNER)
        finally:
            keep(p.page, "camera-browser-panel.png")
    finally:
        p.close()


def test_a_camera_that_cannot_make_a_picture_says_why_in_the_editor(stack, ha, chrome, cameras):  # noqa: F811
    ha.call("fake_camera.set", entity_id="camera.fake_slow", scenario="slow", delay=40)  # longer than the feed waits
    try:
        page = _editor(chrome, stack, cameras({"entity": "camera.fake_slow"}))
        try:
            wait_for(lambda: page.locator(".picture-fault").count(), "the reason on the glass", 90)
            assert "No picture" in page.locator(".picture-fault").first.inner_text()
            keep(page, "camera-editor-no-picture.png")
            page.get_by_text("1 issue").click()
            page.get_by_text("No picture").first.wait_for(timeout=10_000)
            assert page.get_by_text("No issues").count() == 0
        finally:
            page.context.close()
    finally:
        ha.call("fake_camera.set", entity_id="camera.fake_slow", scenario="slow", delay=10)


def test_each_camera_without_a_picture_is_named_with_its_reason_for_as_long_as_it_lasts(stack, ha, chrome, cameras):  # noqa: F811
    """One camera that fails every time, one that is slow, one offline: the tile's link goes empty after two failures,
    and the reason stays. When the camera gives a picture again, its reason goes."""
    ha.call("fake_camera.set", entity_id="camera.fake_flaky", scenario="flaky", every=1)
    ha.call("fake_camera.set", entity_id="camera.fake_slow", scenario="slow", delay=40)
    try:
        names = ("unavailable", "flaky", "slow")
        page = _editor(chrome, stack, cameras(*({"entity": f"camera.fake_{n}", "size": "2x1"} for n in names)))
        flaky = "Fake flaky: No picture: the camera could not make one (the camera could not be reached)."
        slow = "Fake slow: No picture: the camera could not make one (the camera took too long)."
        try:
            note = page.locator(".picture-fault").first

            def noted() -> bool:
                return bool(note.count()) and note.inner_text() == "No picture: Fake flaky, Fake slow"

            wait_for(noted, "both cameras named on the glass", 90)
            keep(page, "camera-two.png")
            page.get_by_text("3 issues").click(timeout=10_000)  # one a camera, none twice
            page.get_by_text("Fake unavailable is unavailable in Home Assistant right now").first.wait_for()
            assert note.count() == 0  # the list says it, and leaves the small glass free
            keep(page, "camera-two-issues.png")

            def said() -> bool:
                return all(page.locator(".findings").get_by_text(text).count() == 1 for text in (flaky, slow))

            for _ in range(18):  # past the empty link (about 5 s) and the next try (30 s)
                page.wait_for_timeout(2000)
                assert said() and page.get_by_text("No issues").count() == 0
            ha.call("fake_camera.set", entity_id="camera.fake_flaky", scenario="flaky", every=1000)
            wait_for(lambda: page.get_by_text("2 issues").count(), "the reason gone with a picture", 90)
            assert page.locator(".findings").get_by_text(flaky).count() == 0
        finally:
            page.context.close()
    finally:
        ha.call("fake_camera.set", entity_id="camera.fake_flaky", scenario="flaky", every=3)
        ha.call("fake_camera.set", entity_id="camera.fake_slow", scenario="slow", delay=10)


def test_a_camera_that_misses_now_and_then_is_no_issue_while_its_picture_is_there(stack, ha, chrome, cameras):  # noqa: F811
    ha.call("fake_camera.set", entity_id="camera.fake_flaky", scenario="flaky", every=3)
    page = _editor(chrome, stack, cameras({"entity": "camera.fake_flaky"}))
    try:
        page.get_by_text("No issues").wait_for(timeout=60_000)
        page.wait_for_timeout(8000)  # past a first miss, should the camera begin with one
        for _ in range(36):  # 18 s, over one miss in three at a fetch every 5 s
            page.wait_for_timeout(500)
            assert page.locator(".picture-fault").count() == 0 and page.get_by_text("No issues").count() == 1
    finally:
        page.context.close()


PLUG = "http://10.9.8.7/relay/0?turn=on"  # made up; no such address is asked: the browser's requests end in `at_home`
LINKED = {"type": "image", "src": PLUG, "alt": "A plug", "width": 200, "height": 120}


def at_home(page: Page) -> list[str]:
    """Answers for every address in 10/8 with a picture as the renderer takes one; what was asked of it."""
    asked: list[str] = []

    def answer(route: Any) -> None:
        asked.append(route.request.url)
        box = parse_qs(urlsplit(route.request.url).query)
        w, h = int(box["w"][0]), int(box["h"][0])
        dots = b"".join(struct.pack("<H", (x * 31 // w) << 11 | (y * 63 // h) << 5) for y in range(h) for x in range(w))
        body = struct.pack("<BBHHHHH", 0x19, 0x12, 0, w, h, 2 * w, 0) + dots
        route.fulfill(body=body, headers={"Access-Control-Allow-Origin": "*", "Retry-After": "5"})

    page.route("http://10.*/**", answer)
    return asked


def loads_on_a_press(page: Page, asked: list[str], what: str) -> None:
    key = page.get_by_role("button", name="Load picture")
    try:
        key.wait_for(timeout=60_000)
        page.get_by_text(PLUG).first.wait_for(timeout=5_000)  # the whole address
        page.wait_for_timeout(3000)  # the renderer asks again and again meanwhile
        assert asked == [], f"{what} asked an address in the home before the press"
        keep(page, f"home-picture-{what}.png")
        canvas = page.locator(GLASS[what]).first
        before = colours(canvas, WHOLE)
        key.click()
        key.wait_for(state="detached", timeout=10_000)
        wait_for(lambda: colours(canvas, WHOLE) > before + 100, f"{what}: the picture on the glass after the press", 15)
    finally:
        keep(page, f"home-picture-{what}-after.png")
    assert asked and all(url.startswith(PLUG) for url in asked)


GLASS = {
    "try": ".glass canvas",
    "panel": "lumilang-panel canvas",
    "card": "lumilang-card canvas",
}
WHOLE = (0.0, 0.0, 1.0, 1.0)


def test_the_editor_asks_an_address_in_the_home_only_on_a_press(stack, ha, chrome, cameras):  # noqa: F811
    design = cameras({"tile": "lumilang", "node": LINKED, "size": "2x2"})
    page = _editor(chrome, stack, design)
    asked = at_home(page)
    try:
        page.reload()  # from the first request on
        page.get_by_role("button", name="Load picture").wait_for(timeout=60_000)
        assert asked == []
        page.get_by_role("button", name="Try it").click()
        page.wait_for_timeout(500)
        loads_on_a_press(page, asked, "try")
        page.get_by_role("button", name="Edit layout").click()  # the same design: not asked about again
        canvas = page.locator(".glass canvas").first
        wait_for(lambda: canvas.count() and colours(canvas, WHOLE) > 200, "the picture on the canvas too", 30)
        assert page.get_by_role("button", name="Load picture").count() == 0
    finally:
        page.context.close()


def test_the_browser_panel_asks_an_address_in_the_home_only_on_a_press(stack, ha, chrome):  # noqa: F811
    p = ChromePanel(stack, ha, chrome)
    try:
        asked = at_home(p.page)
        wait_for(lambda: p.page.locator("lumilang-panel canvas").count(), "the panel's glass", 60)
        spec = {"title": "Plug", "tiles": [{"tile": "lumilang", "node": LINKED, "size": "2x2"}]}
        ha.call("lumilang.show", device_id=p.device_id, spec=spec)
        loads_on_a_press(p.page, asked, "panel")
    finally:
        p.close()


def test_the_browser_panel_asks_about_a_picture_that_was_there_before_the_page(stack, ha, chrome):  # noqa: F811
    p = ChromePanel(stack, ha, chrome)
    try:
        wait_for(lambda: p.page.locator("lumilang-panel canvas").count(), "the panel's glass", 60)
        spec = {"title": "Plug", "tiles": [{"tile": "lumilang", "node": LINKED, "size": "2x2"}]}
        ha.call("lumilang.show", device_id=p.device_id, spec=spec)
        p.page.get_by_role("button", name="Load picture").wait_for(timeout=30_000)
        asked = at_home(p.page)
        p.page.reload()
        loads_on_a_press(p.page, asked, "panel")
    finally:
        p.close()


def test_a_dashboard_card_asks_an_address_in_the_home_only_on_a_press(stack, ha, chrome, cameras):  # noqa: F811
    screen = cameras({"tile": "lumilang", "node": LINKED, "size": "2x2"})
    card = {"type": "custom:lumilang-card", "screen": screen}
    board = ha.ws(type="lovelace/dashboards/create", url_path="e2e-plug", title="Plug", mode="storage")
    ha.ws(type="lovelace/config/save", url_path="e2e-plug", config={"views": [{"title": "Home", "cards": [card]}]})
    page = open_page(chrome, stack, "/lumilang_displays")
    try:
        asked = at_home(page)
        page.goto(stack.url + "/e2e-plug/0")
        loads_on_a_press(page, asked, "card")
    finally:
        page.context.close()
        ha.ws(type="lovelace/dashboards/delete", dashboard_id=board["id"])
