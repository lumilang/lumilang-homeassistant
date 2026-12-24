"""Camera frames (PLG-95) from the harness's fake cameras, several on one screen: sizes, 304s, new frames, failures."""

from __future__ import annotations

from http import HTTPStatus
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from .fixtures import wait_for

PATH = "/api/lumilang/camera/"
BASE = 0x8410  # fake_camera/camera.py: a counter frame's every pixel is BASE + its number
CAMS = ("still", "changing", "4_3", "portrait", "oversized", "flaky", "unavailable", "nursery")
DOC = {
    "lumilang": 1,
    "id": "cameras",
    "root": {"type": "row", "children": [{"type": "image", "src": {"$": c}} for c in CAMS]},
}


class Feed:
    """One camera's link, fetched as a panel does: revalidating by the last ETag it got."""

    def __init__(self, base: str, link: str) -> None:
        self.url = base + link[link.index(PATH) :]
        self.etag: str | None = None

    def get(self) -> tuple[int, bytes]:
        req = Request(self.url, headers={"If-None-Match": self.etag} if self.etag else {})
        try:
            with urlopen(req, timeout=30) as resp:
                status, body, etag = resp.status, resp.read(), resp.headers["ETag"]
        except HTTPError as err:
            status, body, etag = err.code, b"", err.headers.get("ETag")
        self.etag = etag or self.etag
        return status, body

    def next_frame(self) -> bytes:
        """Past the pace, until a frame with a new ETag arrives."""
        time.sleep(1.1)
        return wait_for(lambda: (r := self.get())[0] == HTTPStatus.OK and r[1], "a new frame", 15)


def size(body: bytes) -> tuple[int, int]:
    return int.from_bytes(body[4:6], "little"), int.from_bytes(body[6:8], "little")


def pixel(body: bytes) -> int:
    return int.from_bytes(body[12:14], "little")


@pytest.fixture(scope="module")
def feeds(stack, ha, panel) -> dict[str, Feed]:
    bindings = {c: {"camera": f"camera.fake_{c}", "width": 200, "height": 120, "pace": 1} for c in CAMS}
    ha.call("lumilang.show", device_id=panel.device_id, document=DOC, bindings=bindings)
    wait_for(lambda: all(PATH in str(panel.state.get(c)) for c in CAMS), "a link for every camera")
    return {c: Feed(stack.url, panel.state[c]) for c in CAMS}


def test_every_camera_fits_its_box(feeds):
    got = {c: feeds[c].get() for c in CAMS}
    status = {c: s for c, (s, _b) in got.items()}
    assert status == {**dict.fromkeys(CAMS, HTTPStatus.OK), "unavailable": HTTPStatus.SERVICE_UNAVAILABLE}
    body = {c: b for c, (_s, b) in got.items()}
    assert size(body["still"])[0] == 200 and size(body["still"])[1] in (112, 113)  # 16:9
    assert size(body["4_3"]) == size(body["oversized"]) == size(body["nursery"]) == (160, 120)
    assert size(body["portrait"])[1] == 120 and size(body["portrait"])[0] in (67, 68)
    assert pixel(body["still"]) == BASE
    v = pixel(body["nursery"])
    assert v >> 11 == v & 0x1F and abs(((v >> 5) & 0x3F) - 2 * (v & 0x1F)) <= 1  # grey stays grey


def test_still_revalidates_changing_moves_flaky_holds(ha, feeds):
    still, changing, flaky = feeds["still"], feeds["changing"], feeds["flaky"]
    for feed in (still, changing, flaky):
        feed.get()
    before = ha.state("camera.fake_still")["attributes"]["requests"]
    time.sleep(1.1)
    assert still.get()[0] == HTTPStatus.NOT_MODIFIED  # and a fetch starts behind it
    wait_for(lambda: ha.state("camera.fake_still")["attributes"]["requests"] > before, "the still refetched")
    time.sleep(0.5)  # its frame converted
    assert still.get()[0] == HTTPStatus.NOT_MODIFIED  # the same bytes, so the same ETag

    frame = pixel(changing.next_frame()) - BASE
    assert 1 <= frame <= ha.state("camera.fake_changing")["attributes"]["frame"]

    for _ in range(4):  # the third snapshot fails; the panel keeps the last frame
        time.sleep(1.1)
        assert flaky.get()[0] in (HTTPStatus.OK, HTTPStatus.NOT_MODIFIED)
    assert ha.state("camera.fake_flaky")["attributes"]["requests"] >= 3


def test_a_camera_switches_at_runtime(ha, feeds):
    still = feeds["still"]
    still.get()
    ha.call("fake_camera.set", entity_id="camera.fake_still", scenario="changing", fps=5)
    try:
        assert pixel(still.next_frame()) > BASE
    finally:
        ha.call("fake_camera.set", entity_id="camera.fake_still", scenario="still")
