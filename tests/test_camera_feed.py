"""Camera frames: the link, the frame, ETag revalidation, expiry, and the HTTPS recommendation (PLG-95)."""

from __future__ import annotations

import asyncio
from datetime import timedelta
import gc
import hashlib
from http import HTTPStatus
import io
from itertools import pairwise
import json
import logging
import math
import sys
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.util import dt as dt_util
from PIL import Image, ImageDraw, JpegImagePlugin
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.lumilang import camera_feed
from custom_components.lumilang.camera_feed import ISSUE_HTTP, PATH, rgb565
from custom_components.lumilang.const import DOMAIN

from .conftest import fire, published
from .test_init import DOC, device_id


def png(colour=(255, 0, 0), size=(64, 36)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def live() -> AsyncMock:
    """A camera that works: no two snapshots are the same."""
    shades = iter(range(100_000))

    async def take(*_args) -> bytes:
        return png((255, next(shades) % 256, 0))

    return AsyncMock(side_effect=take)


@pytest.fixture
def clock(monkeypatch) -> Clock:
    c = Clock()
    monkeypatch.setattr(camera_feed, "monotonic", c)

    async def sleep(seconds: float) -> None:
        c.now += seconds

    monkeypatch.setattr(camera_feed, "_sleep", sleep)
    return c


@pytest.fixture
def snapshot():
    with patch.object(camera_feed, "_snapshot", AsyncMock(return_value=png())) as mock:
        yield mock


async def urls(hass, internal="http://ha.local:8123", external=None):
    await hass.config.async_update(internal_url=internal, external_url=external)


async def show_camera(hass, mqtt_mock, binding):
    data = {"device_id": device_id(hass), "document": DOC, "bindings": {"cam": binding}}
    await hass.services.async_call(DOMAIN, "show", data, blocking=True)
    return json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])["cam"]


async def rotate(hass) -> None:
    """One rotation, and the debounced patch that carries it."""
    for seconds in (camera_feed.ROTATE_SECONDS, camera_feed.ROTATE_SECONDS + 1):
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
        await hass.async_block_till_done()


def taking(clock: Clock, colour=(255, 0, 0)):
    """A snapshot that takes 1.5 s, so the next may start 3 s after it started (SLOW_FACTOR)."""

    async def snapshot(*_args) -> bytes:
        clock.now += 1.5
        return png(colour)

    return snapshot


def token_path(url: str) -> str:
    return url[url.index(PATH) :].split("?")[0]  # a test asks its own size and format


def test_rgb565_is_one_lvgl_image_in_the_box():
    body = rgb565(png((255, 0, 0), (64, 36)), (32, 32), "contain")
    assert body[:2] == bytes([0x19, 0x12])
    w, h, stride = (int.from_bytes(body[i : i + 2], "little") for i in (4, 6, 8))
    assert (w, h, stride) == (32, 18, 64) and len(body) == 12 + 32 * 18 * 2
    assert body[12:14] == (0xF800).to_bytes(2, "little")
    cover = rgb565(png((0, 0, 255)), (32, 32), "cover")
    assert int.from_bytes(cover[4:6], "little") == 32 == int.from_bytes(cover[6:8], "little")
    assert cover[12:14] == (0x001F).to_bytes(2, "little")


async def test_etag_304_and_the_last_frame_first(hass, mqtt_mock, panel_entry, hass_client_no_auth, clock, snapshot):
    await urls(hass, internal="https://ha.local:8123")
    url = await show_camera(hass, mqtt_mock, {"camera": "camera.door"})
    assert url.startswith("https://ha.local:8123" + PATH + "/")
    client = await hass_client_no_auth()

    snapshot.side_effect = taking(clock)
    first = await client.get(token_path(url))
    assert first.status == HTTPStatus.OK and first.headers["Cache-Control"] == "no-cache"
    body, etag = await first.read(), first.headers["ETag"]
    assert etag == '"' + hashlib.sha256(body).hexdigest() + '"'
    assert int.from_bytes(body[4:6], "little") == 480  # the glass, from the announce

    same = await client.get(token_path(url), headers={"If-None-Match": etag})
    assert same.status == HTTPStatus.NOT_MODIFIED and await same.read() == b"" and same.headers["ETag"] == etag
    assert same.headers["Retry-After"] == "1" and snapshot.await_count == 1  # 1.5 s to go: told, not held

    released = asyncio.Event()  # the new frame waits here, so no scheduling can finish it before the answer

    async def slow_snapshot(*_args):
        await released.wait()
        return png((0, 255, 0))

    snapshot.side_effect = slow_snapshot
    clock.now += 1  # 0.5 s to go: held, slept, then started
    held = asyncio.ensure_future(client.get(token_path(url), headers={"If-None-Match": etag}))
    for _ in range(200):  # the held request reaches the server and starts the fetch
        if snapshot.await_count == 2:
            break
        await asyncio.sleep(0.01)
    assert snapshot.await_count == 2 and not held.done()
    other = await client.get(token_path(url))
    assert other.status == HTTPStatus.OK and other.headers["ETag"] == etag  # without the frame: the last one at once
    released.set()
    fresh = await held
    assert fresh.status == HTTPStatus.OK and fresh.headers["ETag"] != etag


async def test_a_held_request_whose_frame_is_late_is_told_to_ask_again_now(
    hass, mqtt_mock, panel_entry, hass_client_no_auth, clock, snapshot, monkeypatch
):
    url = await show_camera(hass, mqtt_mock, {"camera": "camera.door"})
    client = await hass_client_no_auth()
    etag = (await client.get(token_path(url))).headers["ETag"]
    released = asyncio.Event()

    async def stuck(*_args):
        await released.wait()
        return png((0, 0, 255))

    snapshot.side_effect = stuck
    monkeypatch.setattr(camera_feed, "HOLD_SECONDS", 0.05)
    late = await client.get(token_path(url), headers={"If-None-Match": etag})
    assert late.status == HTTPStatus.NOT_MODIFIED and late.headers["Retry-After"] == "0"
    released.set()
    await hass.async_block_till_done(wait_background_tasks=True)


async def test_a_fetch_that_failed_is_tried_again_on_the_next_request(
    hass, mqtt_mock, panel_entry, hass_client_no_auth, clock, snapshot
):
    snapshot.side_effect = ValueError("no snapshot")
    url = await show_camera(hass, mqtt_mock, {"camera": "camera.door"})
    client = await hass_client_no_auth()
    assert (await client.get(token_path(url))).status == HTTPStatus.SERVICE_UNAVAILABLE
    again = await client.get(token_path(url))
    assert again.headers["Retry-After"] == "2" and snapshot.await_count == 1  # a failed source rests 2 s
    clock.now += 2
    assert (await client.get(token_path(url))).headers["Retry-After"] == "4"  # then 4 s, doubling to a minute
    snapshot.side_effect = None
    snapshot.return_value = png()
    clock.now += 4
    assert (await client.get(token_path(url))).status == HTTPStatus.OK
    assert snapshot.await_count == 4  # its proportions, not known yet, are read beside the picture


async def test_a_binding_pace_slows_the_picture(hass, mqtt_mock, panel_entry, hass_client_no_auth, clock, snapshot):
    url = await show_camera(hass, mqtt_mock, {"camera": "camera.door", "pace": 30})
    client = await hass_client_no_auth()
    etag = (await client.get(token_path(url))).headers["ETag"]
    clock.now += 10
    again = await client.get(token_path(url), headers={"If-None-Match": etag})
    assert again.status == HTTPStatus.NOT_MODIFIED and again.headers["Retry-After"] == "15"  # half a stand
    assert snapshot.await_count == 1


async def test_a_still_camera_answers_as_often_as_a_live_one(
    hass, mqtt_mock, panel_entry, hass_client_no_auth, clock, snapshot
):  # @req HA-170
    """Its picture may stand for days, but the design takes one off that nobody answered for in 30 s."""
    with patch.object(camera_feed.CameraFeed, "_live", return_value=False):
        url = await show_camera(hass, mqtt_mock, {"camera": "camera.door", "pace": 60})
        client = await hass_client_no_auth()
        etag = (await client.get(token_path(url))).headers["ETag"]
        clock.now += 10
        again = await client.get(token_path(url), headers={"If-None-Match": etag})
    assert again.status == HTTPStatus.NOT_MODIFIED and again.headers["Retry-After"] == "15"


async def test_expired_revoked_and_unknown_links(hass, mqtt_mock, panel_entry, hass_client_no_auth, clock, snapshot):
    await urls(hass, internal="https://ha.local:8123")
    url = await show_camera(hass, mqtt_mock, {"camera": "camera.door", "width": 240, "height": 135})
    client = await hass_client_no_auth()
    assert (await client.get(PATH + "/nope")).status == HTTPStatus.NOT_FOUND

    clock.now += camera_feed.ROTATE_SECONDS
    await rotate(hass)
    rotated = json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])["cam"]
    assert rotated != url
    assert (await client.get(token_path(url))).status == HTTPStatus.OK  # the old link lives out its time

    clock.now += camera_feed.LINK_SECONDS - camera_feed.ROTATE_SECONDS
    snapshot.return_value = png((0, 0, 255))  # a camera's picture moves on
    assert (await client.get(token_path(url))).status == HTTPStatus.GONE
    assert (await client.get(token_path(rotated))).status == HTTPStatus.OK
    assert ("camera.door", (240, 135), "contain", camera_feed.CENTER, 0.0) in hass.data[DOMAIN]["camera"].slots

    await hass.services.async_call(DOMAIN, "clear", {"device_id": device_id(hass)}, blocking=True)
    assert (await client.get(token_path(rotated))).status == HTTPStatus.GONE
    clock.now += camera_feed.GONE_SECONDS
    assert (await client.get(token_path(rotated))).status == HTTPStatus.NOT_FOUND


async def test_https_preferred_and_http_raises_the_repair(hass, mqtt_mock, panel_entry, clock, snapshot):
    issues = ir.async_get(hass)
    await urls(hass, internal="http://ha.local:8123", external="https://ha.example.org")
    assert (await show_camera(hass, mqtt_mock, {"camera": "camera.door"})).startswith("https://ha.example.org/")
    assert issues.async_get_issue(DOMAIN, ISSUE_HTTP) is None

    await urls(hass, internal="http://ha.local:8123")
    assert (await show_camera(hass, mqtt_mock, {"camera": "camera.door"})).startswith("http://ha.local:8123/")
    assert issues.async_get_issue(DOMAIN, ISSUE_HTTP) is not None

    await urls(hass, internal="https://ha.local:8123")
    await rotate(hass)
    assert json.loads(published(mqtt_mock, "dn/lumilang/state")[-1][0])["cam"].startswith("https://ha.local:8123/")
    assert issues.async_get_issue(DOMAIN, ISSUE_HTTP) is None


async def test_http_link_is_served(hass, mqtt_mock, panel_entry, hass_client_no_auth, clock, snapshot):
    await urls(hass, internal="http://ha.local:8123")
    url = await show_camera(hass, mqtt_mock, {"camera": "camera.door", "fit": "cover"})
    assert (await (await hass_client_no_auth()).get(token_path(url))).status == HTTPStatus.OK


async def test_no_snapshot_is_503_and_diagnostics_hide_it(hass, mqtt_mock, panel_entry, hass_client_no_auth, clock):
    await urls(hass, internal="https://ha.local:8123")
    with patch.object(camera_feed, "_snapshot", AsyncMock(side_effect=OSError("down"))):
        url = await show_camera(hass, mqtt_mock, {"camera": "camera.door"})
        answer = await (await hass_client_no_auth()).get(token_path(url))
    assert answer.status == HTTPStatus.SERVICE_UNAVAILABLE and answer.headers["Retry-After"] == "2"
    from custom_components.lumilang.diagnostics import async_get_config_entry_diagnostics

    diag = await async_get_config_entry_diagnostics(hass, panel_entry)
    assert diag["panel"]["state"]["cam"] == "**REDACTED**" and diag["camera"]["links"] == 1
    assert url.split("?")[0].rsplit("/", 1)[1] not in json.dumps(diag, default=str)


async def test_config_flow_line_recommends_https(hass):
    from custom_components.lumilang.config_flow import _async_camera_https

    await urls(hass, internal="http://ha.local:8123")
    assert camera_feed.HTTPS_DOCS in await _async_camera_https(hass)
    await urls(hass, internal="https://ha.local:8123")
    assert await _async_camera_https(hass) == ""


async def test_the_panel_asks_size_and_format_and_one_fetch_serves_both(
    hass, mqtt_mock, panel_entry, hass_client_no_auth, clock, snapshot
):
    await urls(hass, internal="https://ha.local:8123")
    url = await show_camera(hass, mqtt_mock, {"camera": "camera.door", "fit": "cover"})
    client = await hass_client_no_auth()

    raw = await client.get(token_path(url) + "?w=200&h=100&fmt=raw")
    body = await raw.read()
    assert raw.status == HTTPStatus.OK and raw.headers["Content-Type"] == "application/octet-stream"
    assert (int.from_bytes(body[4:6], "little"), int.from_bytes(body[6:8], "little")) == (200, 100)
    assert len(body) == 12 + 200 * 100 * 2

    jpeg = await client.get(token_path(url) + "?w=200&h=100&fmt=jpeg")
    picture = Image.open(io.BytesIO(await jpeg.read()))
    assert jpeg.status == HTTPStatus.OK and jpeg.headers["Content-Type"] == "image/jpeg"
    assert (picture.format, picture.size, picture.info.get("progressive")) == ("JPEG", (200, 100), None)
    assert jpeg.headers["ETag"] != raw.headers["ETag"]

    snapshot.side_effect = taking(clock)  # so the jpeg asked for right after it is not yet due again
    clock.now += 1
    await client.get(token_path(url) + "?w=200&h=100&fmt=raw")
    await hass.async_block_till_done(wait_background_tasks=True)
    calls = snapshot.await_count
    again = await client.get(token_path(url) + "?w=200&h=100&fmt=jpeg", headers={"If-None-Match": jpeg.headers["ETag"]})
    assert again.status == HTTPStatus.NOT_MODIFIED and snapshot.await_count == calls  # one fetch made both
    assert calls == 2  # the first, made in the other format too when that was asked for, and the next one
    assert snapshot.await_args.args[2:] == (None, None)  # a source smaller than the box is not asked to grow


@pytest.mark.parametrize(
    "query", ["?fmt=png", "?w=0&h=10", "?w=10", "?w=a&h=1", "?w=2049&h=1", "?w=1100&h=1000", "?w=10&h=10&fmt="]
)
async def test_a_request_out_of_bounds_is_refused(hass, mqtt_mock, panel_entry, hass_client_no_auth, snapshot, query):
    url = await show_camera(hass, mqtt_mock, {"camera": "camera.door"})
    answer = await (await hass_client_no_auth()).get(token_path(url) + query)
    assert answer.status == HTTPStatus.BAD_REQUEST and await answer.text()
    assert snapshot.await_count == 0


async def test_panels_share_a_picture_and_a_link_asks_few_sizes(
    hass, mqtt_mock, panel_entry, hass_client_no_auth, clock, snapshot
):
    feed = camera_feed.async_feed(hass)
    first = feed.link("camera.door", (480, 480), "contain")
    second = feed.link("camera.door", (480, 480), "contain")
    snapshot.side_effect = taking(clock)
    client = await hass_client_no_auth()
    for token in (first, second):
        assert (await client.get(f"{PATH}/{token}?w=320&h=240")).status == HTTPStatus.OK
    assert snapshot.await_count == 1
    for side in range(1, camera_feed.SLOTS_PER_LINK + 1):
        answer = await client.get(f"{PATH}/{first}?w={side}&h={side}")
    assert answer.status == HTTPStatus.TOO_MANY_REQUESTS
    assert answer.headers["Retry-After"] == str(camera_feed.ROTATE_SECONDS)

    feed.end(first)
    feed.end(second)
    clock.now += 1
    feed.link("camera.other", (10, 10), "contain")  # prunes what no live link asks for
    assert set(feed.slots) == {("camera.other", (10, 10), "contain", camera_feed.CENTER, 0.0)}


def test_a_source_too_large_is_refused_before_decode():
    huge = io.BytesIO()
    Image.new("1", (8000, 8000)).save(huge, "PNG")
    with pytest.raises(camera_feed.Refused, match="too many pixels"):
        camera_feed.rgb565(huge.getvalue(), (32, 32), "contain")
    with pytest.raises(camera_feed.Refused, match="not an image"):
        camera_feed.rgb565(b"nothing", (32, 32), "contain")


@pytest.mark.parametrize("fmt", ["BMP", "TIFF", "PPM", "TGA", "ICO", "PCX"])
def test_a_format_no_camera_sends_is_no_image(fmt):
    out = io.BytesIO()
    Image.new("RGB", (16, 16)).save(out, fmt)
    with pytest.raises(camera_feed.Refused, match="not an image"):
        rgb565(out.getvalue(), (8, 8), "contain")


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP", "GIF", "MPO"])
def test_what_cameras_and_players_send_is_drawn(fmt):
    out = io.BytesIO()
    more = {"save_all": True, "append_images": [Image.new("RGB", (64, 64))]} if fmt == "MPO" else {}
    Image.new("RGB", (64, 64), (0, 0, 255)).save(out, fmt, **more)
    assert int.from_bytes(rgb565(out.getvalue(), (8, 8), "contain")[-2:], "little") & 0x1F > 25


def lossless_jpeg(width: int, height: int) -> bytes:
    """A grey lossless JPEG (SOF3): the first sample is 63 below the middle, each other one equals its neighbour."""

    def segment(marker: int, body: bytes) -> bytes:
        return bytes((0xFF, marker)) + (len(body) + 2).to_bytes(2) + body

    codes = segment(0xC4, bytes([0, 1, 1, *[0] * 14, 0, 6]))  # "0": no difference; "10": six bits of one follow
    frame = segment(0xC3, bytes([8]) + height.to_bytes(2) + width.to_bytes(2) + bytes([1, 1, 0x11, 0]))
    bits = "10" + "000000" + "0" * (width * height - 1)
    bits += "1" * (-len(bits) % 8)
    pixels = int(bits, 2).to_bytes(len(bits) // 8)
    return b"\xff\xd8" + codes + frame + segment(0xDA, bytes([1, 1, 0, 1, 0, 0])) + pixels + b"\xff\xd9"


def test_only_a_jpeg_that_scales_is_decoded_at_a_reduced_size(monkeypatch):
    """Pillow before 13 writes past its buffer on a lossless one (GHSA-8g5g-8vmr-9782), so draft() never sees it."""
    drafted = []
    monkeypatch.setattr(JpegImagePlugin.JpegImageFile, "draft", lambda self, *_: drafted.append(self.size))
    body = rgb565(lossless_jpeg(256, 256), (16, 16), "contain")
    assert not drafted
    assert body[12:] == ((65 >> 3) << 11 | (65 >> 2) << 5 | 65 >> 3).to_bytes(2, "little") * 256
    out = io.BytesIO()
    for progressive in (False, True):
        Image.effect_noise((256, 256), 80).save(out, "JPEG", progressive=progressive)
        rgb565(out.getvalue(), (16, 16), "contain")
    assert drafted == [(256, 256)] * 2


def test_a_picture_taken_on_its_side_is_drawn_upright():
    upright = Image.new("RGB", (20, 40), (0, 0, 255))
    upright.paste((255, 0, 0), (0, 0, 20, 20))  # red on top
    sideways = upright.transpose(Image.Transpose.ROTATE_90)  # stored as a camera held sideways writes it
    exif = Image.Exif()
    exif[0x0112] = 6  # turn a quarter clockwise to show
    out = io.BytesIO()
    sideways.save(out, "JPEG", exif=exif, quality=95)
    body = camera_feed.rgb565(out.getvalue(), (20, 40), "contain")
    assert int.from_bytes(body[4:6], "little") == 20 and int.from_bytes(body[6:8], "little") == 40
    pixel = lambda row, column: int.from_bytes(body[12 + 2 * (row * 20 + column) :][:2], "little")  # noqa: E731
    top, bottom = pixel(5, 10), pixel(35, 10)
    assert top >> 11 > 25 and bottom & 0x1F > 25


@pytest.mark.parametrize(
    ("colour", "word"),
    [((255, 0, 0), 0xF800), ((0, 255, 0), 0x07E0), ((0, 0, 255), 0x001F), ((255, 255, 255), 0xFFFF), ((0, 0, 0), 0)],
)
def test_rgb565_is_lvgl_little_endian(colour, word):
    body = rgb565(png(colour, (4, 2)), (4, 2), "contain")
    assert body[12:] == word.to_bytes(2, "little") * 8


async def test_one_camera_at_three_sizes_is_asked_once_a_pace(hass, clock):  # @req HA-170
    """Boards of three sizes showing one camera share the snapshot: asked once a pace, large enough for each."""
    asked: list[tuple[float, int, int]] = []

    async def snapshot(_hass, _entity, width=None, height=None) -> bytes:
        asked.append((clock.now, width, height))
        return png(size=(640, 360))

    feed = camera_feed.CameraFeed(hass)
    boxes = [(428, 202), (300, 140), (210, 100)]
    tokens = [feed.link("camera.door", box, "cover", 5.0) for box in boxes]
    with patch.object(camera_feed, "_snapshot", snapshot):
        for _ in range(2):  # at t and t + 5 s: each size asks, and the camera is woken once
            for token in tokens:
                assert (await feed.answer(token, {}, set())).status == HTTPStatus.OK
            clock.now += 5.0
    assert asked == [(1000.0, None, None), (1005.0, 428, 241)]


async def test_sizes_asking_together_share_the_snapshot_under_way(hass, clock):  # @req HA-170
    started = asyncio.Event()
    release = asyncio.Event()
    calls: list[int] = []

    async def snapshot(*_args) -> bytes:
        calls.append(1)
        started.set()
        await release.wait()
        return png()

    feed = camera_feed.CameraFeed(hass)
    tokens = [feed.link("camera.door", box, "cover") for box in [(64, 36), (32, 18), (16, 9)]]  # no pace
    with patch.object(camera_feed, "_snapshot", snapshot):
        answers = [asyncio.ensure_future(feed.answer(token, {}, set())) for token in tokens]
        await started.wait()
        release.set()
        assert [(await a).status for a in answers] == [HTTPStatus.OK] * 3
    assert len(calls) == 1


async def test_a_failure_after_the_asker_gave_up_is_no_error_in_the_log(hass, clock, monkeypatch):  # @req HA-170
    """A camera slower than the fetch may take: the answer says so, and its late failure is nobody's unread error."""
    monkeypatch.setattr(camera_feed, "FETCH_SECONDS", 0.01)
    unread: list[dict] = []
    hass.loop.set_exception_handler(lambda _loop, context: unread.append(context))
    release = asyncio.Event()

    async def snapshot(*_args) -> bytes:
        await release.wait()
        raise HomeAssistantError("Unable to get image")

    feed = camera_feed.CameraFeed(hass)
    with patch.object(camera_feed, "_snapshot", snapshot):
        token = feed.link("camera.door", (64, 36), "cover")
        assert (await feed.answer(token, {}, set())).status == HTTPStatus.SERVICE_UNAVAILABLE
        release.set()
        for _ in range(5):
            await asyncio.sleep(0)
    feed.raws.clear()
    gc.collect()
    assert unread == []


async def test_a_camera_that_keeps_failing_is_told_to_its_tile_then_asked_again(hass, clock):  # @req HA-170
    """Two fetches failed in a row: the tile's key says there is no link; it has one again once a picture came."""
    await urls(hass)
    said: list[dict] = []
    failing = AsyncMock(side_effect=camera_feed.Refused("not an image"))
    with patch.object(camera_feed, "_snapshot", failing):
        link, stop = camera_feed.async_bind(hass, "t0.pic", "camera.door", (64, 36), "cover", 0.0, said.append, True)
        feed = camera_feed.async_feed(hass)
        client_answer = lambda: feed.answer(link[link.index("/api") :].split("?")[0].rsplit("/", 1)[1], {}, set())  # noqa: E731
        assert (await client_answer()).status == HTTPStatus.SERVICE_UNAVAILABLE
        assert said == []  # once is a hiccup
        clock.now += 2.0
        assert (await client_answer()).status == HTTPStatus.SERVICE_UNAVAILABLE
        assert said == [{"t0.pic": ""}]
        assert (await client_answer()).status == HTTPStatus.SERVICE_UNAVAILABLE
        assert said == [{"t0.pic": ""}]  # said once
        clock.now += camera_feed.FAULT_SECONDS + 1
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=camera_feed.FAULT_SECONDS + 1))
        await hass.async_block_till_done(wait_background_tasks=True)
        assert said == [{"t0.pic": ""}]  # still failing: no link, so the panel shows nothing old
        failing.side_effect = None
        failing.return_value = png()
        clock.now += camera_feed.FAILED_MAX_SECONDS
        async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2 * camera_feed.FAULT_SECONDS + 3))
        await hass.async_block_till_done(wait_background_tasks=True)
        assert said[-1]["t0.pic"].startswith("http://ha.local:8123" + PATH + "/") and said[-1]["t0.pic_since"] == ""
        stop()


@pytest.mark.parametrize(
    "fault", [HomeAssistantError("no answer"), TimeoutError(), camera_feed.Refused("not an image")]
)
async def test_an_outage_is_two_lines_in_the_log(hass, clock, caplog, fault):  # @req HA-170
    """Many good pictures, a long outage and many good ones again, at two sizes: a line as it starts, one as it ends."""
    source = live()
    good = source.side_effect
    feed = camera_feed.CameraFeed(hass)

    def lines() -> list[str]:
        said = [r.getMessage() for r in caplog.records if r.levelno >= logging.INFO]
        return [line for line in said if "camera.door" in line]

    async def ask(times: int) -> None:
        for _ in range(times):
            clock.now += camera_feed.FAILED_MAX_SECONDS
            for box in ((64, 36), (32, 18)):
                await feed.answer(feed.link("camera.door", box, "cover"), {}, set())
                await hass.async_block_till_done(wait_background_tasks=True)

    with patch.object(camera_feed, "_snapshot", source):
        await ask(20)
        assert lines() == []
        source.side_effect = fault
        await ask(20)
        assert len(lines()) == 1 and "sends no picture" in lines()[0]
        source.side_effect = good
        await ask(20)
    assert len(lines()) == 2 and lines()[1] == "Camera camera.door sends pictures again"


async def test_a_pause_between_tries_is_no_new_outage_but_one_nobody_saw_end_is(hass, clock, caplog):  # @req HA-170
    feed = camera_feed.CameraFeed(hass)
    started = lambda: caplog.text.count("camera.door sends no picture")  # noqa: E731

    async def outage() -> None:
        token = feed.link("camera.door", (64, 36), "cover")
        for _ in range(camera_feed.FAULT_AFTER):
            clock.now += 10.0
            await feed.answer(token, {}, set())
        feed.end(token)  # its tile was told: no link until the next try
        assert not feed.slots

    with patch.object(camera_feed, "_snapshot", AsyncMock(side_effect=HomeAssistantError("gone"))):
        for _ in range(5):
            await outage()
            clock.now += camera_feed.FAULT_SECONDS
        assert started() == 1
        clock.now += camera_feed.GONE_SECONDS  # nobody asks for it: it may be back meanwhile
        await outage()
    assert started() == 2


async def test_a_camera_that_is_gone_shows_no_old_picture_at_the_next_try(hass, clock):  # @req HA-170
    """The tile was told there is no picture: a new link, 30 s later, gives none either until the camera sends one."""
    source = AsyncMock(return_value=png())
    feed = camera_feed.CameraFeed(hass)
    with patch.object(camera_feed, "_snapshot", source):
        token = feed.link("camera.door", (64, 36), "cover")
        assert (await feed.answer(token, {}, set())).status == HTTPStatus.OK
        source.side_effect = HomeAssistantError("gone")
        for _ in range(camera_feed.FAULT_AFTER):
            clock.now += 10.0
            await feed.answer(token, {}, set())
            await hass.async_block_till_done(wait_background_tasks=True)
        clock.now += camera_feed.FAULT_SECONDS
        later = feed.link("camera.door", (64, 36), "cover")
        assert (await feed.answer(later, {}, set())).status == HTTPStatus.SERVICE_UNAVAILABLE
        source.side_effect, source.return_value = None, png((0, 255, 0))
        clock.now += camera_feed.FAILED_MAX_SECONDS
        assert (await feed.answer(later, {}, set())).status == HTTPStatus.OK


async def test_a_camera_that_answers_is_never_told_to_its_tile(hass, clock, snapshot):  # @req HA-170
    await urls(hass)
    said: list[dict] = []
    link, stop = camera_feed.async_bind(hass, "t0.pic", "camera.door", (64, 36), "cover", 0.0, said.append, True)
    feed = camera_feed.async_feed(hass)
    for _ in range(4):
        assert (await feed.answer(link.split("?")[0].rsplit("/", 1)[1], {}, set())).status == HTTPStatus.OK
        clock.now += 2.0
    assert said == []
    stop()


@pytest.mark.parametrize("pace", [0.0, 5.0])
async def test_a_source_that_keeps_giving_the_same_picture_is_gone(hass, clock, pace):  # @req HA-170
    """What Home Assistant's generic camera does when the camera is off the network: its last picture, for good."""
    await urls(hass)
    said: list[dict] = []
    source = AsyncMock(return_value=png())
    with patch.object(camera_feed, "_snapshot", source):
        link, stop = camera_feed.async_bind(hass, "t0.pic", "camera.door", (64, 36), "cover", pace, said.append, True)
        feed = camera_feed.async_feed(hass)
        token = link.split("?")[0].rsplit("/", 1)[1]
        for _ in range(int(camera_feed.STALE_SECONDS // 5)):
            assert (await feed.answer(token, {}, set())).status == HTTPStatus.OK
            await hass.async_block_till_done(wait_background_tasks=True)
            clock.now += 5.0
        assert said == []
        for _ in range(2):
            await feed.answer(token, {}, set())
            await hass.async_block_till_done(wait_background_tasks=True)
            clock.now += 5.0
        assert said[0] == {"t0.pic": ""} and "No new picture since " in said[1]["t0.pic_since"]
        assert (await feed.answer(token, {}, set())).status == HTTPStatus.SERVICE_UNAVAILABLE
        source.return_value = png((0, 0, 255))
        clock.now += camera_feed.FAILED_MAX_SECONDS
        assert await feed.probe("camera.door", (64, 36), "cover", pace)
        slot = feed.slots[("camera.door", (64, 36), "cover", camera_feed.CENTER, pace)]
        assert slot.error is None  # the tile's own slot was fetched, not a throwaway
        stop()


async def test_a_picture_nobody_asked_for_in_a_while_is_not_served_again(hass, clock):  # @req HA-170
    """A page was away for an hour and the camera is gone: the link gives no picture of an hour ago."""
    source = live()
    feed = camera_feed.CameraFeed(hass)
    with patch.object(camera_feed, "_snapshot", source):
        token = feed.link("camera.door", (64, 36), "cover")
        assert (await feed.answer(token, {}, set())).status == HTTPStatus.OK
        clock.now += camera_feed.STALE_SECONDS + 1
        source.side_effect = HomeAssistantError("gone")
        assert (await feed.answer(token, {}, set())).status == HTTPStatus.SERVICE_UNAVAILABLE


async def test_a_slow_camera_is_given_three_of_its_own_paces(hass, clock):  # @req HA-170
    feed = camera_feed.CameraFeed(hass)
    colour, answers = [0], []
    source = AsyncMock(side_effect=lambda *_: png((colour[0], 0, 0)))
    with patch.object(camera_feed, "_snapshot", source):
        for second in range(0, 400, 5):  # a new picture every 50 s
            colour[0] = second // 50
            answers.append((await feed.answer(feed.link("camera.door", (64, 36), "cover"), {}, set())).status)
            await hass.async_block_till_done(wait_background_tasks=True)
            clock.now += 5.0
    assert set(answers[-30:]) == {HTTPStatus.OK}  # learnt from its first two new pictures on


@pytest.mark.parametrize("entity", ["media_player.tv", "camera.map"])
async def test_a_picture_meant_to_be_still_stays(hass, clock, entity):  # @req HA-170
    if entity == "camera.map":
        er.async_get(hass).async_get_or_create("camera", "local_file", "map", suggested_object_id="map")
    feed = camera_feed.CameraFeed(hass)
    with patch.object(camera_feed, "_snapshot", AsyncMock(return_value=png())):
        for _ in range(5):
            assert (await feed.answer(feed.link(entity, (64, 36), "cover"), {}, set())).status == HTTPStatus.OK
            await hass.async_block_till_done(wait_background_tasks=True)
            clock.now += 3600.0


async def test_a_stopping_home_assistant_takes_the_picture_away(hass, clock):  # @req HA-170
    await urls(hass)
    said: list[dict] = []
    with patch.object(camera_feed, "_snapshot", live()):
        link, stop = camera_feed.async_bind(hass, "t0.pic", "camera.door", (64, 36), "cover", 0.0, said.append, True)
        await camera_feed.async_feed(hass).answer(link.split("?")[0].rsplit("/", 1)[1], {}, set())
        await hass.async_stop()
    assert said[-1]["t0.pic"] == "" and said[-1]["t0.pic_since"].startswith("No new picture since ")
    stop()


def test_cover_takes_every_source_into_every_box():  # @req PLG-98
    """The side that fills the box rounds a hair past the source's: 1920x1080 into 336x189 gave no picture."""
    sources = [(176, 144), (352, 288), (640, 360), (640, 480), (704, 576), (800, 600), (1280, 720), (1280, 960)]
    sources += [(1600, 1200), (1920, 1080), (2304, 1296), (2560, 1440), (2560, 1920), (2688, 1520), (3840, 2160)]
    sources += [(1081, 1919), (641, 361)]
    boxes = [(w, round(w * 9 / 16)) for w in range(96, 1025, 7)] + [(336, 189), (480, 480), (100, 300), (1024, 600)]
    seen = []

    def resize(self, size, resample=None, box=None, reducing_gap=None):
        left, top, right, bottom = box
        assert 0 <= left < right <= self.width and 0 <= top < bottom <= self.height, (self.size, size, box)
        seen.append(size)
        return self

    with patch.object(Image.Image, "resize", resize):
        for source in sources:
            raw = png(size=source)
            for box in boxes:
                camera_feed._picture(raw, box, "cover")
    assert len(seen) == len(sources) * len(boxes)


@pytest.mark.parametrize("source", [(1920, 1080), (3840, 2160)])
def test_a_full_hd_camera_fills_the_box_of_a_square_panel(source):
    assert camera_feed._picture(png(size=source), (336, 189), "cover").size == (336, 189)


async def test_a_source_that_answers_slowly_and_fails_gets_no_longer_limit(hass, clock):  # @req HA-170
    """A camera off the network often fails by timing out: the wait for that is not its own pace."""
    source = live()
    feed = camera_feed.CameraFeed(hass)

    async def hang(*_args) -> bytes:
        clock.now += camera_feed.FETCH_SECONDS
        raise TimeoutError

    with patch.object(camera_feed, "_snapshot", source):
        token = feed.link("camera.door", (64, 36), "cover")
        assert (await feed.answer(token, {}, set())).status == HTTPStatus.OK
        source.side_effect = hang
        clock.now += camera_feed.STALE_SECONDS - camera_feed.FETCH_SECONDS
        for _ in range(2):  # the first answer may still hand out the frame it has
            await feed.answer(token, {}, set())
            await hass.async_block_till_done(wait_background_tasks=True)
        assert (await feed.answer(token, {}, set())).status == HTTPStatus.SERVICE_UNAVAILABLE


async def test_a_camera_that_fails_after_a_pause_is_told_at_once(hass, clock):  # @req HA-170
    """A browser keeps the frame it drew until the link goes: one failed fetch for a page come back to is enough."""
    source, said = live(), []
    feed = camera_feed.CameraFeed(hass)
    with patch.object(camera_feed, "_snapshot", source):
        token = feed.link("camera.door", (64, 36), "cover", on_fault=lambda: said.append(True))
        assert (await feed.answer(token, {}, set())).status == HTTPStatus.OK
        clock.now += camera_feed.STALE_SECONDS + 1
        source.side_effect = HomeAssistantError("gone")
        assert (await feed.answer(token, {}, set())).status == HTTPStatus.SERVICE_UNAVAILABLE
        assert said


async def test_a_long_pace_still_asks_before_the_picture_is_too_old(hass, clock):  # @req HA-170
    """A binding's `pace` only slows a camera so far: else its frame would outlive the limit on a screen."""
    source = live()
    feed = camera_feed.CameraFeed(hass)
    with patch.object(camera_feed, "_snapshot", source):
        sizes: set = set()
        token = feed.link("camera.door", (64, 36), "cover", 3600.0, sizes)
        first = await feed.answer(token, {}, set())
        for _ in range(int(camera_feed.STALE_MOST // camera_feed.ROTATE_SECONDS)):  # the link rotates
            clock.now += camera_feed.ROTATE_SECONDS
            token = feed.link("camera.door", (64, 36), "cover", 3600.0, sizes)
        again = await feed.answer(token, {}, {first.headers["ETag"]})
        await hass.async_block_till_done(wait_background_tasks=True)
        assert again.status in (HTTPStatus.OK, HTTPStatus.NOT_MODIFIED) and source.await_count == 2
        assert int(again.headers.get("Retry-After", 0)) <= camera_feed.STAND_SECONDS / 2


async def test_only_a_live_picture_says_how_long_it_may_stand(hass):  # @req HA-170
    await urls(hass)
    for entity, stands in (("camera.door", True), ("media_player.tv", False)):
        link, stop = camera_feed.async_bind(hass, "t0.pic", entity, (64, 36), "cover", 0.0, lambda _: None)
        assert link.endswith(f"?stand={camera_feed.STAND_SECONDS}") is stands
        stop()


def ball(size: tuple[int, int]) -> Image.Image:
    """A camera's picture with a round ball in its middle."""
    picture = Image.new("RGB", size, (0, 0, 255))
    r, x, y = min(size) // 6, size[0] // 2, size[1] // 2
    ImageDraw.Draw(picture).ellipse((x - r, y - r, x + r, y + r), fill=(255, 0, 0))
    return picture


def squeezing(source: Image.Image, asked: list[tuple[int | None, int | None]], frozen: bool = False):
    """Home Assistant's camera component (the real one needs libturbojpeg) with a stream camera: it and go2rtc give the
    picture in exactly the size asked for, whatever its shape."""

    shades = iter(range(100_000))

    async def image(_hass, _entity, width=None, height=None, **_):
        asked.append((width, height))
        if not frozen:  # no two pictures of a live camera are the same
            source.putpixel((0, 0), (0, len(asked) % 100, next(shades) % 256))
        out = io.BytesIO()
        (source.resize((width, height)) if width and height else source).save(out, "PNG")
        return SimpleNamespace(content=out.getvalue())

    return patch.dict(sys.modules, {"homeassistant.components.camera": SimpleNamespace(async_get_image=image)})


def roundness(picture: Image.Image) -> float:
    """The ball's width by its height."""
    left, top, right, bottom = picture.convert("RGB").getchannel("R").point(lambda v: 255 * (v > 127)).getbbox()
    return (right - left) / (bottom - top)


@pytest.mark.parametrize("source", [(1920, 1080), (640, 480), (1080, 1920)])
@pytest.mark.parametrize("fit", ["cover", "contain", "none"])
@pytest.mark.parametrize("box", [(480, 480), (237, 107), (320, 240), (320, 480)])
async def test_a_stream_cameras_picture_keeps_its_proportions(hass, clock, source, fit, box):  # @req HA-170
    feed, asked = camera_feed.CameraFeed(hass), []
    with squeezing(ball(source), asked):
        for _ in range(3):
            token = feed.link("camera.door", box, fit, 5.0)
            await feed.answer(token, {"fmt": "jpeg"}, set())  # the picture there is; a new one comes behind it
            await hass.async_block_till_done(wait_background_tasks=True)
            answer = await feed.answer(token, {"fmt": "jpeg"}, set())
            if fit != "none":  # its own size, cut: the ball is not in it whole
                assert roundness(Image.open(io.BytesIO(answer.body))) == pytest.approx(1, abs=0.1)
            clock.now += 5
    assert len(asked) == 3 and asked[0] == (None, None)
    if fit == "none":
        assert asked[2] == (None, None)
    else:  # no larger than the picture needs
        scale = (min if fit == "contain" else max)(box[0] / source[0], box[1] / source[1])
        assert asked[2] == (None, None) if scale >= 1 else asked[2] == tuple(math.ceil(s * scale) for s in source)


async def test_a_tile_and_the_full_screen_of_a_square_panel_share_a_round_picture(hass, clock):  # @req HA-170
    """Two shapes at once: the size asked for once was the width of one and the height of the other."""
    feed, asked = camera_feed.CameraFeed(hass), []
    with squeezing(ball((1920, 1080)), asked):
        for _ in range(3):
            for box, fit in (((237, 107), "cover"), ((480, 480), "contain")):
                token = feed.link("camera.door", box, fit, 5.0)
                await feed.answer(token, {"fmt": "jpeg"}, set())
                await hass.async_block_till_done(wait_background_tasks=True)
                answer = await feed.answer(token, {"fmt": "jpeg"}, set())
                assert roundness(Image.open(io.BytesIO(answer.body))) == pytest.approx(1, abs=0.1)
            clock.now += 5


async def looks(hass, feed, box=(480, 480), fit="contain", times=1, clock=None):
    """`times` pictures 5 s apart, each once it is there: the ball's roundness, or None where there is no picture."""
    seen = []
    for n in range(times):
        if n:
            clock.now += 5
        token = feed.link("camera.door", box, fit, 5.0)
        await feed.answer(token, {"fmt": "jpeg"}, set())
        await hass.async_block_till_done(wait_background_tasks=True)
        answer = await feed.answer(token, {"fmt": "jpeg"}, set())
        seen.append(roundness(Image.open(io.BytesIO(answer.body))) if answer.status == HTTPStatus.OK else None)
    return seen


ROUND = pytest.approx(1, abs=0.1)


async def test_a_camera_that_was_turned_is_round_again(hass, clock):  # @req HA-170
    """Asked for a size it gives that size, so its new proportions show only in a picture of its own size."""
    feed = camera_feed.CameraFeed(hass)
    with squeezing(ball((1920, 1080)), []):
        assert await looks(hass, feed, times=2, clock=clock) == [ROUND, ROUND]
    clock.now += camera_feed.SHAPE_SECONDS
    with squeezing(ball((1080, 1920)), []):
        assert (await looks(hass, feed, times=4, clock=clock))[-1] == ROUND


@pytest.mark.parametrize("pause", [120, 700, 86400])
async def test_a_frozen_camera_is_no_live_one_after_a_pause(hass, clock, pause):  # @req HA-170
    """Reading its proportions again says nothing of a new picture."""
    feed = camera_feed.CameraFeed(hass)
    with squeezing(ball((1920, 1080)), [], frozen=True):
        assert (await looks(hass, feed, times=20, clock=clock))[-1] is None
        clock.now += pause
        assert await looks(hass, feed, times=8, clock=clock) == [None] * 8


@pytest.mark.parametrize("known", [True, False])
async def test_a_camera_that_fails_at_its_own_size_still_gives_pictures(hass, clock, known):  # @req HA-170
    feed, shades = camera_feed.CameraFeed(hass), iter(range(100_000))

    async def source(_hass, _entity, width=None, height=None) -> bytes:
        if width is None and not (known and clock.now == 1000):
            raise HomeAssistantError("too slow")
        return png((255, next(shades) % 256, 0), (width or 1920, height or 1080))

    with patch.object(camera_feed, "_snapshot", source):
        await looks(hass, feed)
        clock.now += camera_feed.SHAPE_SECONDS
        assert None not in await looks(hass, feed, times=12, clock=clock)


async def test_a_picture_made_for_somebody_else_does_not_set_the_proportions_for_long(hass, clock):  # @req HA-170
    """Home Assistant's stream gives the last picture again until its next keyframe: here one a dashboard asked for."""
    feed = camera_feed.CameraFeed(hass)
    with squeezing(ball((640, 480)).resize((640, 360)), []):
        await looks(hass, feed, (320, 240))
    with squeezing(ball((640, 480)), []):
        assert (await looks(hass, feed, (320, 240), times=9, clock=clock))[-1] == ROUND
    clock.now += camera_feed.SHAPE_SECONDS
    with squeezing(ball((640, 480)).resize((320, 180)), []):  # and once it is known, one such picture changes nothing
        await looks(hass, feed, (320, 240))
    assert feed.shapes["camera.door"].size == (640, 480)


async def test_a_slow_camera_is_not_gone_when_it_is_first_opened(hass, clock):  # @req HA-170
    """Its picture changes between the first fetch, without a size, and the second, then every 28 s."""
    feed = camera_feed.CameraFeed(hass)

    async def source(_hass, _entity, width=None, height=None) -> bytes:
        return png((255, int((clock.now - 1000 + 26) // 28), 0), (width or 1920, height or 1080))

    with patch.object(camera_feed, "_snapshot", source):
        assert None not in await looks(hass, feed, times=24, clock=clock)


async def test_a_picture_on_its_side_is_asked_for_without_a_size(hass, clock):  # @req HA-170
    """A scaled one may have lost the note that it lies on its side."""
    exif, asked = Image.Exif(), []
    exif[0x0112] = 6

    async def source(_hass, _entity, width=None, height=None) -> bytes:
        asked.append(width)
        out = io.BytesIO()
        ball((1920, 1080)).save(out, "JPEG", exif=exif)
        return out.getvalue()

    with patch.object(camera_feed, "_snapshot", source):
        await looks(hass, camera_feed.CameraFeed(hass), times=3, clock=clock)
    assert asked == [None] * 3


def test_what_is_no_picture_has_no_proportions():
    assert camera_feed._shape(b"no picture") is None


async def watched(hass, clock, feed, seconds: float, box=(320, 240), draws: float = 0.01) -> list[float]:
    """A panel on a link for `seconds`: when each new picture was there. It takes `draws` s to put one on its glass."""
    token, etag, came = feed.link("camera.door", box, "contain"), "", []
    ends = clock.now + seconds
    while clock.now < ends:
        answer = await feed.answer(token, {"fmt": "jpeg"}, {etag} if etag else set())
        if answer.status == HTTPStatus.OK and answer.headers["ETag"] != etag:
            etag = answer.headers["ETag"]
            came.append(clock.now)
        clock.now += max(draws, float(answer.headers.get("Retry-After", 0)))
        await hass.async_block_till_done(wait_background_tasks=True)
    return came


def changing(clock: Clock, every: float, takes: float = 0.0):
    """A camera whose picture is a new one every `every` s, given after `takes` s."""

    async def source(*_args) -> bytes:
        clock.now += takes
        count = int(clock.now / every)
        return png((count * 37 % 256, count * 91 % 256, 0))  # far apart: a JPEG keeps no small difference

    return AsyncMock(side_effect=source)


async def test_a_fast_camera_moves_and_is_not_asked_more_than_a_panel_can_use(hass, clock):  # @req HA-303
    with patch.object(camera_feed, "_snapshot", changing(clock, 0.01)) as source:
        came = await watched(hass, clock, camera_feed.CameraFeed(hass), 10)
    assert 120 <= len(came) <= 10 * camera_feed.MOST_FPS + 1
    assert source.await_count <= 10 * camera_feed.MOST_FPS + 3


async def test_a_slow_camera_rests_as_long_as_it_works(hass, clock):  # @req HA-303
    with patch.object(camera_feed, "_snapshot", changing(clock, 0.01, takes=1.0)) as source:
        came = await watched(hass, clock, camera_feed.CameraFeed(hass), 60)
    assert 25 <= len(came) <= 31 and source.await_count <= 33


async def test_a_camera_that_repeats_its_picture_is_asked_at_its_own_pace(hass, clock):  # @req HA-303
    """New every 2 s: each comes soon after it is there, and the camera is not asked 15 times a second meanwhile."""
    with patch.object(camera_feed, "_snapshot", changing(clock, 2.0)) as source:
        came = await watched(hass, clock, camera_feed.CameraFeed(hass), 60)
    assert len(came) >= 28 and max(b - a for a, b in pairwise(came)) <= 2.6
    assert source.await_count <= 60 * 8


@pytest.mark.parametrize(
    ("every", "takes", "most"),
    [(0.01, 0.5, 33), (0.01, 0.01, 30 * camera_feed.MOST_FPS + 3), (1000.0, 0.2, 30)],
    ids=["slow", "fast", "still"],
)
async def test_panels_of_three_sizes_ask_a_camera_no_more_than_one_does(hass, clock, every, takes, most):  # @req HA-303
    """No pace is written into a design; the sizes still share what the camera gave while it rests."""
    feed = camera_feed.CameraFeed(hass)
    links = [feed.link("camera.door", box, "contain") for box in ((480, 480), (320, 240), (800, 480))]
    with patch.object(camera_feed, "_snapshot", changing(clock, every, takes)) as source:
        while clock.now < 1030:
            for token in links:
                assert (await feed.answer(token, {"fmt": "jpeg"}, set())).status == HTTPStatus.OK
                await hass.async_block_till_done(wait_background_tasks=True)
                clock.now += 0.03
    assert source.await_count <= most


async def test_a_paper_panel_keeps_its_pace_beside_a_faster_one(hass, clock):  # @req HA-303
    """The editor or an LCD panel shows the same camera at the same size: neither speeds the e-paper one up."""
    feed, seen = camera_feed.CameraFeed(hass), set()
    paper, lcd = (feed.link("camera.door", (400, 300), "contain", pace) for pace in (5.0, 0.0))
    with patch.object(camera_feed, "_snapshot", changing(clock, 0.01)):
        while clock.now < 1060:
            await feed.answer(lcd, {"fmt": "jpeg"}, set())
            seen.add((await feed.answer(paper, {"fmt": "jpeg"}, set())).headers["ETag"])
            await hass.async_block_till_done(wait_background_tasks=True)
            clock.now += 0.1
    assert 10 <= len(seen) <= 13


async def test_a_camera_asked_at_a_pace_is_asked_once_not_once_a_size(hass, clock):  # @req HA-303 HA-170
    """Two sizes asked 2 s apart, from a camera whose picture stands still: a battery wakes once in 5 s, not twice."""
    feed = camera_feed.CameraFeed(hass)
    first, second = (feed.link("camera.door", box, "contain", 5.0) for box in ((320, 240), (64, 48)))
    with patch.object(camera_feed, "_snapshot", AsyncMock(return_value=png())) as source:
        while clock.now < 1028:
            for token in (first, second) if clock.now >= 1002 else (first,):
                assert (await feed.answer(token, {}, set())).status == HTTPStatus.OK
                await hass.async_block_till_done(wait_background_tasks=True)
            clock.now += 0.5
    assert 5 <= source.await_count <= 7


async def test_the_same_picture_is_made_once(hass, clock, monkeypatch):  # @req HA-303
    feed, made, encode = camera_feed.CameraFeed(hass), [], camera_feed._encode
    monkeypatch.setattr(camera_feed, "_encode", lambda *args: made.append(1) or encode(*args))
    with patch.object(camera_feed, "_snapshot", AsyncMock(return_value=png())) as source:
        token = feed.link("camera.door", (320, 240), "contain")
        while clock.now < 1020:
            assert (await feed.answer(token, {}, set())).status == HTTPStatus.OK
            await hass.async_block_till_done(wait_background_tasks=True)
            clock.now += 0.5
    assert source.await_count > 5 and len(made) == 1


async def test_making_pictures_takes_at_most_half_a_processor(hass, clock, monkeypatch):  # @req HA-303
    """Each takes 0.25 s here and six sizes are watched: every one still moves, at a sixth of the pace of one alone."""
    feed, made = camera_feed.CameraFeed(hass), []
    encode = camera_feed._encode

    def slow(*args):
        clock.now += 0.25
        made.append(clock.now)
        return encode(*args)

    monkeypatch.setattr(camera_feed, "_encode", slow)
    links = {feed.link("camera.door", box, "contain"): set() for box in ((480 - 8 * n, 480) for n in range(6))}
    with patch.object(camera_feed, "_snapshot", changing(clock, 0.01)):
        while clock.now < 1060:
            for token, etags in links.items():
                etags.add((await feed.answer(token, {"fmt": "jpeg"}, set())).headers["ETag"])
                await hass.async_block_till_done(wait_background_tasks=True)
            clock.now += 0.02
    assert len(made) * 0.25 <= 60 * 0.6
    assert min(len(etags) for etags in links.values()) >= 15


async def test_a_camera_on_a_battery_is_not_woken_all_the_time(hass, clock):  # @req HA-303
    from homeassistant.helpers import device_registry as dr
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry()
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("x", "door")})
    registry = er.async_get(hass)
    registry.async_get_or_create("camera", "x", "1", suggested_object_id="door", device_id=device.id)
    registry.async_get_or_create("sensor", "x", "2", device_id=device.id, original_device_class="battery")
    with patch.object(camera_feed, "_snapshot", changing(clock, 0.01)) as source:
        came = await watched(hass, clock, camera_feed.CameraFeed(hass), 60)
    assert len(came) >= 10 and source.await_count <= 14


async def test_the_tiny_blank_of_an_integration_without_a_picture_is_none(hass, clock):  # @req HA-303
    feed = camera_feed.CameraFeed(hass)
    with patch.object(camera_feed, "_snapshot", AsyncMock(return_value=png((255, 255, 255), (1, 1)))):
        answer = await feed.answer(feed.link("camera.door", (320, 240), "contain"), {}, set())
    assert answer.status == HTTPStatus.SERVICE_UNAVAILABLE and answer.text == "no picture"


def test_a_held_request_ends_long_before_a_panel_gives_up():  # @req HA-303
    """Firmware out there reads for 4 s at most."""
    assert camera_feed.HOLD_SECONDS <= 4 / 2


async def test_an_e_paper_panel_keeps_a_slow_picture(hass):  # @req HA-303
    from custom_components.lumilang import bindings

    for paper, pace in ((False, 0.0), (True, bindings.SLOW_PACE)):
        parsed = bindings.parse_bindings(hass, {"cam": {"camera": "camera.door"}})
        with patch.object(bindings, "async_bind", return_value=("", lambda: None)) as bind:
            bindings.BindingSet(hass, parsed, lambda _diff: None, (400, 300), slow=paper).async_start()
        assert bind.call_args.args[5] == pace


def paces(hass) -> set[float]:
    return {link.pace for link in hass.data[DOMAIN]["camera"].links.values() if link.ends > camera_feed.monotonic()}


@pytest.mark.parametrize(
    ("topic", "said"),
    [
        ("up/health", {"up_ms": 60_000, "heap": 21_000, "heap_min": 21_000}),
        ("up/lumilang/report", {"t": "refused", "what": "image", "why": "no_room"}),
        ("up/lumilang/report", {"t": "refused", "what": "patch", "why": "no_memory"}),
    ],
    ids=["little", "picture", "memory"],
)
async def test_a_panel_short_of_memory_gets_few_pictures_until_it_restarts(  # @req HA-303
    hass, mqtt_mock, panel_entry, freezer, topic, said
):
    await urls(hass)
    fire(hass, "up/health", {"up_ms": 50_000, "heap": 90_000, "heap_min": 12_000})
    first = await show_camera(hass, mqtt_mock, {"camera": "camera.door"})
    assert paces(hass) == {0.0}
    links = hass.data[DOMAIN]["camera"].links
    links.clear()  # the ones before a rotation live on for a while: only new ones are looked at
    fire(hass, topic, said, retain=True)  # an old one the broker kept says nothing of now
    await rotate(hass)
    assert paces(hass) == {0.0}
    links.clear()
    fire(hass, topic, said)
    await rotate(hass)
    assert paces(hass) == {5.0}
    link = json.loads(published(mqtt_mock, "dn/lumilang/patch")[-1][0])["cam"]
    assert link != first
    await show_camera(hass, mqtt_mock, {"camera": "camera.door"})  # another design: still
    alert = {"device_id": device_id(hass), "title": "Door", "camera": "camera.door"}
    await hass.services.async_call(DOMAIN, "alert", alert, blocking=True)
    assert paces(hass) == {5.0} and len(hass.data[DOMAIN]["camera"].links) >= 2
    fire(hass, "up/lumilang/emit", {"v": "alert.dismissed"})
    await hass.async_block_till_done()
    freezer.tick(120)
    links.clear()
    fire(hass, "up/health", {"up_ms": 10_000, "heap": 90_000, "heap_min": 60_000})
    await rotate(hass)
    assert paces(hass) == {0.0}


async def test_a_panel_with_much_memory_keeps_its_pictures_whatever_it_refuses(  # @req HA-303
    hass, mqtt_mock, panel_entry
):
    await urls(hass)
    fire(hass, "up/health", {"up_ms": 50_000, "heap": 6_000_000, "heap_min": 20_000})
    await show_camera(hass, mqtt_mock, {"camera": "camera.door"})
    fire(hass, "up/lumilang/report", {"t": "refused", "what": "image", "why": "no_room"})
    await hass.async_block_till_done()
    assert paces(hass) == {0.0}


async def test_a_camera_without_a_picture_is_tried_afresh_at_the_new_pace(hass):  # @req HA-303
    from custom_components.lumilang import bindings

    await urls(hass)
    said: list[dict] = []
    bound = bindings.BindingSet(hass, bindings.parse_bindings(hass, {"cam": {"camera": "camera.door"}}), said.append)
    bound.async_start()
    bound.values |= {"cam": "", "cam_since": "No new picture since 10:00"}
    bound.async_slow(True)
    assert said[-1]["cam"] and said[-1]["cam_since"] == "" and paces(hass) == {5.0}
    bound.async_slow(True)
    assert len(said) == 1
    bound.async_stop()
    assert paces(hass) == set()


async def test_a_dark_panel_gets_few_pictures_until_it_wakes(hass, mqtt_mock, panel_entry):  # @req HA-303
    await urls(hass)
    fire(hass, "up/health", {"up_ms": 50_000, "heap": 6_000_000, "present": "active"})
    await show_camera(hass, mqtt_mock, {"camera": "camera.door"})
    for present, pace in (("dim", 0.0), ("off", 5.0), ("active", 0.0)):
        hass.data[DOMAIN]["camera"].links.clear()
        fire(hass, "up/health", {"up_ms": 60_000, "heap": 6_000_000, "present": present})
        await rotate(hass)
        assert paces(hass) == {pace}


async def test_no_number_of_pictures_is_refused(hass, clock):  # @req HA-303
    feed = camera_feed.CameraFeed(hass)
    with patch.object(camera_feed, "_snapshot", changing(clock, 0.01)):
        for n in range(300):
            answer = await feed.answer(feed.link(f"camera.c{n}", (64, 36), "contain"), {}, set())
            assert answer.status == HTTPStatus.OK
    assert len(feed.slots) == 300


async def test_one_size_at_two_paces_is_made_once(hass, clock, monkeypatch):  # @req HA-303
    feed, made, encode = camera_feed.CameraFeed(hass), [], camera_feed._encode
    monkeypatch.setattr(camera_feed, "_encode", lambda *args: made.append(1) or encode(*args))
    with patch.object(camera_feed, "_snapshot", changing(clock, 0.01)):
        for pace in (0.0, 5.0):
            answer = await feed.answer(feed.link("camera.door", (320, 240), "contain", pace), {}, set())
            assert answer.status == HTTPStatus.OK
    assert len(made) == 1


async def test_a_failing_camera_is_asked_once_not_once_a_size(hass, clock):  # @req HA-303
    feed = camera_feed.CameraFeed(hass)
    fails = AsyncMock(side_effect=camera_feed.Refused("source unreachable"))
    with patch.object(camera_feed, "_snapshot", fails):
        for width in (320, 240, 160):
            answer = await feed.answer(feed.link("camera.door", (width, 240), "contain"), {}, set())
            assert answer.status == HTTPStatus.SERVICE_UNAVAILABLE and answer.text == "source unreachable"
    assert fails.await_count == 1


@pytest.mark.parametrize(("keeps", "rest"), [(True, 0), (False, 5)])
async def test_a_panel_that_opens_a_connection_for_each_picture_rests(hass, clock, keeps, rest):  # @req HA-303
    feed = camera_feed.CameraFeed(hass)
    token, one = feed.link("camera.door", (320, 240), "contain", rest=5), SimpleNamespace(transport=object())
    with patch.object(camera_feed, "_snapshot", changing(clock, 0.01)):
        await feed.answer(token, {}, set(), one)
        clock.now += 1
        if not keeps:
            one.transport, one = None, SimpleNamespace(transport=object())
        answer = await feed.answer(token, {}, set(), one)
    assert int(answer.headers.get("Retry-After", 0)) == rest


PANEL, PROXY = {"User-Agent": "ESP32 HTTP Client/1.0"}, {"X-Forwarded-For": "10.0.0.9"}


@pytest.mark.parametrize(
    ("headers", "says", "rests"),
    [
        (PANEL | PROXY, {}, [5, 5]),
        (PANEL | PROXY, {"keep": "1"}, [0, 0]),
        ({"User-Agent": "Mozilla/5.0"} | PROXY, {}, [0, 0]),
        (PANEL, {}, [0, 5]),
    ],
    ids=["proxy", "says", "browser", "direct"],
)
async def test_behind_a_proxy_only_the_panels_own_word_counts(hass, clock, headers, says, rests):  # @req HA-303
    """Each request comes over a new connection, the one before is closed: nginx does so for whoever is behind it."""
    feed = camera_feed.CameraFeed(hass)
    token, came = feed.link("camera.door", (320, 240), "contain", rest=5), []
    with patch.object(camera_feed, "_snapshot", changing(clock, 0.01)):
        for _ in rests:
            request = SimpleNamespace(headers=headers, query=says, protocol=SimpleNamespace(transport=object()))
            answer = await camera_feed.CameraView(feed).get(request, token)
            came.append(int(answer.headers.get("Retry-After", 0)))
            request.protocol.transport = None
    assert came == rests


async def test_a_picture_stopped_as_its_turn_comes_gives_its_place_back(hass):  # @req HA-303
    feed = camera_feed.CameraFeed(hass)

    async def decode() -> None:
        async with feed._decoder():
            pass

    async with feed._decoder(), feed._decoder():
        stopped = asyncio.create_task(decode())
        await asyncio.sleep(0)
        assert len(feed.turns) == 1
    stopped.cancel()  # given the place, and not yet run
    with pytest.raises(asyncio.CancelledError):
        await stopped
    assert feed.decoding == 0
    await decode()


async def test_source_pictures_take_a_fixed_room_and_all_are_made(hass, clock, monkeypatch):  # @req HA-303
    feed, decoding = camera_feed.CameraFeed(hass), 2
    monkeypatch.setattr(camera_feed, "HELD_BYTES", 3 * len(png()))
    encode, gate, most = camera_feed._encode, threading.Event(), []

    def held(*args):
        most.append(sum(len(raw.data or b"") for raw in list(feed.raws.values())))
        assert gate.wait(10)
        return encode(*args)

    monkeypatch.setattr(camera_feed, "_encode", held)
    with patch.object(camera_feed, "_snapshot", live()):
        links = [feed.link(f"camera.c{n}", (64, 36), "contain") for n in range(12)]
        asks = [hass.async_create_task(feed.answer(link, {}, set())) for link in links]
        for _ in range(500):
            if len(feed.turns) == len(links) - decoding:
                break
            await asyncio.sleep(0.01)
        assert len(feed.turns) == len(links) - decoding
        gate.set()
        assert {answer.status for answer in await asyncio.gather(*asks)} == {HTTPStatus.OK}
    assert max(most) <= camera_feed.HELD_BYTES


async def test_two_pictures_are_decoded_at_a_time(hass, monkeypatch):  # @req HA-303
    feed, gate, begun, most = camera_feed.CameraFeed(hass), threading.Event(), [], []
    encode = camera_feed._encode

    def held(raw, box, *args):
        begun.append(box[0])
        most.append(feed.decoding)
        assert gate.wait(10)
        return encode(raw, box, *args)

    monkeypatch.setattr(camera_feed, "_encode", held)
    with patch.object(camera_feed, "_snapshot", live()):
        asks = []
        for n in range(1, 7):
            token = feed.link(f"camera.c{n}", (n * 10, 36), "contain")
            asks.append(hass.async_create_task(feed.answer(token, {}, set())))
            for _ in range(500):
                if len(begun) + len(feed.turns) == n:
                    break
                await asyncio.sleep(0.01)
        assert sorted(begun) == [10, 20]
        gate.set()
        assert {answer.status for answer in await asyncio.gather(*asks)} == {HTTPStatus.OK}
    assert len(begun) == 6 and max(most) == 2 and feed.decoding == 0


async def test_the_newest_asked_for_is_decoded_first(hass):  # @req HA-303
    feed, order, free = camera_feed.CameraFeed(hass), [], asyncio.Event()

    async def decode(n: int) -> None:
        async with feed._decoder():
            order.append(n)
            await free.wait()

    asks = [asyncio.create_task(decode(n)) for n in range(6)]
    await asyncio.sleep(0)
    assert order == [0, 1]
    free.set()
    await asyncio.gather(*asks)
    assert order == [0, 1, 5, 4, 3, 2]


async def test_a_picture_for_a_panel_that_is_offline_is_not_kept(hass, clock):  # @req HA-303
    feed = camera_feed.CameraFeed(hass)
    with patch.object(camera_feed, "_snapshot", changing(clock, 0.01)):
        await feed.answer(feed.link("camera.door", (320, 240), "contain"), {}, set())
    assert feed.raws["camera.door"].data
    clock.now += camera_feed.FORMAT_SECONDS
    feed.link("camera.door", (320, 240), "contain")
    assert feed.raws["camera.door"].data is None


@pytest.mark.parametrize(("width", "pace", "rests"), [(320, 0.0, 5.0), (160, 0.0, 5.0), (160, 20.0, 5.0)])
async def test_a_dropped_picture_costs_a_slow_camera_no_rest(
    hass, clock, monkeypatch, width, pace, rests
):  # @req HA-303
    """It needs 2.5 s for each; the same size, another one and another pace ask it again only after its rest."""
    feed, asked = camera_feed.CameraFeed(hass), []
    monkeypatch.setattr(camera_feed, "HELD_BYTES", 1)

    async def slow(_hass, entity, *_size) -> bytes:
        asked.append((entity, clock.now))
        clock.now += 2.5 if entity == "camera.slow" else 0.0
        return png((len(asked) * 37 % 256, 0, 0))

    with patch.object(camera_feed, "_snapshot", slow):
        await feed.answer(feed.link("camera.slow", (320, 240), "contain"), {}, set())
        await feed.answer(feed.link("camera.other", (320, 240), "contain"), {}, set())
        assert feed.raws["camera.slow"].data is None
        token, ends = feed.link("camera.slow", (width, 240), "contain", pace), clock.now + 10
        while clock.now < ends and [entity for entity, _ in asked].count("camera.slow") < 2:
            await feed.answer(token, {}, set())
            await hass.async_block_till_done(wait_background_tasks=True)
            clock.now += 0.1
    first, second = (when for entity, when in asked if entity == "camera.slow")
    assert rests <= second - first < rests + 1


async def test_a_dropped_picture_is_fetched_again_beside_the_decoding(hass, monkeypatch):  # @req HA-303
    """Cameras that no longer answer then keep nobody else from a decoding place."""
    feed, gate, never, calls = camera_feed.CameraFeed(hass), threading.Event(), asyncio.Event(), {}
    encode = camera_feed._encode

    async def once(_hass, entity, *_size) -> bytes:
        calls[entity] = calls.get(entity, 0) + 1
        if calls[entity] > 1:
            await never.wait()
        return png((len(calls) * 20, 0, 0))

    monkeypatch.setattr(camera_feed, "_encode", lambda *args: gate.wait(10) and encode(*args))
    monkeypatch.setattr(camera_feed, "HELD_BYTES", 1)
    with patch.object(camera_feed, "_snapshot", once):
        links = [feed.link(f"camera.c{n}", (64, 36), "contain") for n in range(6)]
        asks = [hass.async_create_task(feed.answer(link, {}, set())) for link in links]

        def silent() -> int:
            return sum(count > 1 for count in calls.values())

        for _ in range(500):  # how many were dropped before they had a turn depends on the order they came in
            if feed.decoding and len(feed.turns) + feed.decoding + silent() == len(asks):
                break
            await asyncio.sleep(0.01)
        gate.set()
        for _ in range(500):
            if silent() + sum(ask.done() for ask in asks) == len(asks):
                break
            await asyncio.sleep(0.01)
        assert silent() > camera_feed.DECODERS and not feed.turns and not feed.decoding
        never.set()
        assert {answer.status for answer in await asyncio.gather(*asks)} == {HTTPStatus.OK}
