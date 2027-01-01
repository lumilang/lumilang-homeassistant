"""A camera's or a media player's picture for a panel (PLG-95, PLG-98).

A binding gets a link that rotates; the panel fetches it with the box it draws and the format it decodes
(`?w=&h=&fmt=raw|jpeg`). Panels that ask for the same picture at the same size share one fetch. A picture is fetched
again when someone asks, as soon as the camera, its own pace and Home Assistant allow (`Slot.wait`); a panel that holds
the newest frame is held up to HOLD_SECONDS for the next one, else told by Retry-After when to ask. Nobody asking,
nothing fetched.

A camera's picture is current only while new ones are confirmed (HA-170): one older than STALE_SECONDS is never served,
and a source that keeps giving the same bytes that long counts as gone (some integrations answer with their last
picture while the camera is off the network). A media player's cover and a camera that shows a file stay.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator, Callable
import contextlib
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import hashlib
from http import HTTPStatus
import io
import logging
import math
import re
import secrets
import struct
from time import monotonic
from typing import Any

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HassJob, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.util import dt as dt_util
from PIL import ExifTags, Image, ImageOps, UnidentifiedImageError

from .const import CAMERA_PATH, DOMAIN, PATCH_DEBOUNCE, PICTURE_STAND_SECONDS
from .pictures import blanked

_LOGGER = logging.getLogger(__name__)

PATH = CAMERA_PATH
HOLD_SECONDS = 1.0  # a request for the frame it holds waits this long for the next; under the panel's 4 s read timeout
LINK_SECONDS = 90  # a link's life; it outlives the next rotation so a panel loading it then still gets the picture
ROTATE_SECONDS = 60
GONE_SECONDS = 600  # an ended link answers 410 this long, then 404; a logged outage is forgotten unasked after it
SLOTS_PER_LINK = 4  # sizes one binding's links may ask for: a rotation and a layout change, with room
FIRST_FRAME_SECONDS = 12.0  # a request with no frame yet waits this long for one
FETCH_SECONDS = 10.0  # one snapshot, at most
# An image element's `fit` (CSS object-fit) and `object-position` (CSS: keywords and percentages).  @req PLG-98
FITS = ("contain", "cover", "fill", "none")
CENTER = (0.5, 0.5)
_ACROSS = {"left": 0.0, "right": 1.0}
_DOWN = {"top": 0.0, "bottom": 1.0}
_PERCENT = re.compile(r"(-?\d+(?:\.\d+)?)%")
_KEY = re.compile(r"\{\s*([\w./]+)\s*\}")
_KEY_UNLESS = re.compile(r"\{[^{}?:']+\? '' : ([\w./]+)\}")  # no link while something covers the image (tiles.py)
MAX_SIDE = 2048
MAX_PIXELS = 1_048_576  # 2 MiB as RGB565: a 1280x720 glass with room
MAX_SOURCE_BYTES = 16 * 1024 * 1024
MAX_SOURCE_PIXELS = 50_000_000  # a source over it is refused before decode (PLG-98)
# What a camera or a player sends; Pillow would else try each decoder it has on one. @req HA-111
SOURCE_FORMATS = ("JPEG", "PNG", "WEBP", "GIF")
# A lossless JPEG's frame marker. Pillow before 13 writes past its buffer when it decodes one at a reduced size
# (GHSA-8g5g-8vmr-9782). Pixel data never holds these bytes; a comment that does costs a decode at full size.
LOSSLESS_JPEG = re.compile(rb"\xff[\xc3\xc7\xcb\xcf]")
JPEG_QUALITY = 75
FORMAT_SECONDS = 60.0  # a format nobody asked for this long is no longer encoded
SHAPE_SECONDS = 600.0  # a camera's proportions are read anew this often: a person may turn it or its picture
SHAPE_SOON = 30.0  # ... and this soon after they were first read or changed, or could not be told
SHAPE_DELAY = 2.5  # s after a picture: Home Assistant's stream gives the one just made again until its next keyframe
MOST_FPS = 15  # pictures a second at most, however fast the camera and the panel are
SLOW_FACTOR = 2  # a picture that took t s is fetched at most every SLOW_FACTOR * t s: a camera rests half the time
WORK_FACTOR = 2  # ... and all pictures together are made in at most half of one processor's time
# A camera that gave the same picture again is asked after this share of the time that picture has stood, at most
# REST_MOST s later: a new one is found soon after it is there, and one that never changes is hardly asked.
REST_SHARE, REST_MOST = 1 / 4, 2.0
LINK_REST = 1  # s from a picture to the next ask of a panel that opens a connection for each (`_Link.via`)
HELD_BYTES = 32 * 1024 * 1024  # source pictures kept over all cameras; one dropped is asked for again when it is needed
DECODERS = 2  # source pictures decoded at a time: one may take 150 MB while it is
BATTERY_PACE = 5.0  # s between the pictures of a camera on a battery, which wakes for each
LEAST_SIDE = 8  # px: an integration without a picture may give a tiny blank one in its place
FAILED_MAX_SECONDS = 60.0  # a source that keeps failing is tried after 2, 4, 8 ... s, at most this
FAULT_AFTER = 2  # fetches failed in a row before a tile is told it has no picture (HA-170)
FAULT_SECONDS = 30.0  # a tile told so asks again after this long: a hidden picture asks for nothing
NO_ADDRESS = "no address"  # why a tile gets no link at all
NO_NEW_PICTURE = "no new picture"  # the source gives the same picture for too long
# A camera's picture unconfirmed this long is not shown; 3x a slower camera's own pace.
STALE_SECONDS = float(PICTURE_STAND_SECONDS)
STALE_MOST = 300.0  # ... at most this
# A panel that sees neither a new frame nor a 304 for this long takes the picture off by itself, so one Home Assistant
# cannot reach shows nothing old. Its next request is at most half of it away.
STAND_SECONDS = PICTURE_STAND_SECONDS
WATCH_SECONDS = STAND_SECONDS / 2  # ... so a picture not asked for this long is not watched
STILL_PLATFORMS = ("local_file",)  # cameras that show a file: the same picture for good
LV_IMAGE_HEADER_MAGIC = 0x19
LV_COLOR_FORMAT_RGB565 = 0x12
ISSUE_HTTP = "camera_http"
HTTPS_DOCS = "https://www.home-assistant.io/integrations/http/#ssl_certificate"

# Byte tables for RGB565: the high byte is rrrrrggg, the low byte gggbbbbb; the fields of a byte never overlap.
RED_HIGH = bytes(value & 0xF8 for value in range(256))
GREEN_HIGH = bytes(value >> 5 for value in range(256))
GREEN_LOW = bytes((value << 3) & 0xE0 for value in range(256))
BLUE_LOW = bytes(value >> 3 for value in range(256))


class Refused(Exception):
    """A picture there is none of, with one of PLG-98's reasons."""


def anchor(position: Any) -> tuple[float, float]:
    """An `object-position` as the shares of the spare width and height left of and above the box's part:
    "top" (0.5, 0), "left top" (0, 0), "25% 75%" (0.25, 0.75). Held inside the picture, else the middle."""
    words = position.split() if isinstance(position, str) else []
    if len(words) == 2 and (words[0] in _DOWN or words[1] in _ACROSS):
        words.reverse()  # "top left"
    if len(words) == 1:
        words = ["center", words[0]] if words[0] in _DOWN else [words[0], "center"]
    if len(words) != 2:
        return CENTER
    out = []
    for word, names in zip(words, (_ACROSS, _DOWN), strict=True):
        if word == "center":
            out.append(0.5)
        elif word in names:
            out.append(names[word])
        elif percent := _PERCENT.fullmatch(word):
            out.append(min(1.0, max(0.0, float(percent[1]) / 100)))
        else:
            return CENTER
    return out[0], out[1]


def picture_styles(doc: Any) -> dict[str, tuple[str | None, str | None]]:
    """(`fit`, `object-position`) of the image element that draws each state key, a component's instances written out
    with their parameters; None where the element says nothing."""
    if not isinstance(doc, dict):
        return {}
    comps = {k: c for k, c in (doc.get("components") or {}).items() if isinstance(c, dict)}
    out: dict[str, tuple[str | None, str | None]] = {}

    def walk(v: Any, prefix: str, params: dict[str, Any], depth: int) -> None:
        if isinstance(v, list):
            for x in v:
                walk(x, prefix, params, depth)
        if not isinstance(v, dict):
            return
        kind, node_id = v.get("type"), v.get("id")

        def given(x: Any) -> Any:
            return params.get(x.get("param")) if isinstance(x, dict) and "param" in x else x

        if kind == "image":
            src = given(v.get("src"))
            name = src.get("$") if isinstance(src, dict) else None
            if isinstance(src, str) and (match := _KEY.fullmatch(src) or _KEY_UNLESS.fullmatch(src)):
                name = match[1]
            if isinstance(name, str):
                said = (given(v.get("fit")), given(v.get("object-position")))
                fit, position = (x if isinstance(x, str) else None for x in said)
                out[name[1:] if name.startswith("/") else prefix + name] = (fit, position)
        if kind in comps and isinstance(node_id, str) and depth < 8:
            own = comps[kind].get("params") or {}
            defaults = own if isinstance(own, dict) else dict.fromkeys(own)  # names, or names with defaults
            inner = {k: v.get(k, default) for k, default in defaults.items()}
            for k, x in inner.items():  # a key the instance hands in is read where the instance stands
                if k in v and isinstance(x, str) and (match := _KEY.fullmatch(x)) and not match[1].startswith("/"):
                    inner[k] = f"{{/{prefix}{match[1]}}}"
            walk(comps[kind].get("root"), f"{prefix}{node_id}.", inner, depth + 1)
        for x in v.values():
            walk(x, prefix, params, depth)

    walk({k: v for k, v in doc.items() if k != "components"}, "", {}, 0)
    return out


def _scaled_size(size: tuple[int, int], box: tuple[int, int], fit: str) -> tuple[int, int]:
    if fit == "fill":
        return box
    if fit == "none":
        return min(size[0], box[0]), min(size[1], box[1])
    scale = (min if fit == "contain" else max)(box[0] / size[0], box[1] / size[1])
    width, height = max(1, round(size[0] * scale)), max(1, round(size[1] * scale))
    return (width, height) if fit == "contain" else (max(width, box[0]), max(height, box[1]))


def _turned(source: Image.Image) -> bool:
    """Whether it is drawn a quarter turn round."""
    return source.getexif().get(ExifTags.Base.Orientation, 1) in (5, 6, 7, 8)


def _shape(raw: bytes) -> tuple[tuple[int, int], bool] | None:
    """The size of `raw` and whether it is `_turned`; None where it is no picture. Blocking."""
    try:
        source = Image.open(io.BytesIO(raw), formats=SOURCE_FORMATS)
        return source.size, _turned(source)
    except (OSError, ValueError, Image.DecompressionBombError):  # `_picture` says what is wrong with it
        return None


def _picture(raw: bytes, box: tuple[int, int], fit: str, at: tuple[float, float] = CENTER) -> Image.Image:
    """`raw` in `box`: inside it (contain), filling it with the edges cut (cover), stretched to it (fill) or at its
    own size (none); `at` (`anchor`) is what `cover` and `none` keep. Blocking."""
    if len(raw) > MAX_SOURCE_BYTES:
        raise Refused("too large")
    try:
        source = Image.open(io.BytesIO(raw), formats=SOURCE_FORMATS)
    except UnidentifiedImageError as err:
        raise Refused("not an image") from err
    except Image.DecompressionBombError as err:
        raise Refused("too many pixels") from err
    if source.width * source.height > MAX_SOURCE_PIXELS:
        raise Refused("too many pixels")
    size = _scaled_size(source.size, box[::-1] if _turned(source) else box, fit)
    if fit != "none" and LOSSLESS_JPEG.search(raw) is None:
        source.draft("RGB", size)  # a JPEG decodes at 1/2, 1/4 or 1/8 where that still covers `size`
    try:
        source.load()
    except OSError as err:
        raise Refused("truncated") from err
    picture = source if source.mode == "RGB" else source.convert("RGB")
    ImageOps.exif_transpose(picture, in_place=True)
    size = _scaled_size(picture.size, box, fit)
    if fit == "none":
        left, top = round((picture.width - size[0]) * at[0]), round((picture.height - size[1]) * at[1])
        return picture.crop((left, top, left + size[0], top + size[1]))
    if fit == "cover":  # one pass from the kept part of the source straight to the box
        scale = max(box[0] / picture.width, box[1] / picture.height)
        # The side that fills the box can round a hair past the source's; Pillow refuses a box outside it.
        spare_x = max(0.0, picture.width - box[0] / scale)
        spare_y = max(0.0, picture.height - box[1] / scale)
        cut = (spare_x * at[0], spare_y * at[1])
        cut += (picture.width - spare_x * (1 - at[0]), picture.height - spare_y * (1 - at[1]))
        return picture.resize(box, Image.Resampling.BILINEAR, box=cut, reducing_gap=2.0)
    return picture if picture.size == size else picture.resize(size, Image.Resampling.BILINEAR, reducing_gap=2.0)


def _lvgl(picture: Image.Image) -> bytes:
    """One LVGL v9 RGB565 image, little-endian, rows unpadded."""
    pixels = picture.tobytes()
    red, green, blue = pixels[0::3], pixels[1::3], pixels[2::3]
    count = len(red)
    body = bytearray(2 * count)
    body[1::2] = (int.from_bytes(red.translate(RED_HIGH)) | int.from_bytes(green.translate(GREEN_HIGH))).to_bytes(count)
    body[0::2] = (int.from_bytes(green.translate(GREEN_LOW)) | int.from_bytes(blue.translate(BLUE_LOW))).to_bytes(count)
    width, height = picture.size
    header = struct.pack("<BBHHHHH", LV_IMAGE_HEADER_MAGIC, LV_COLOR_FORMAT_RGB565, 0, width, height, width * 2, 0)
    return header + bytes(body)


def _jpeg(picture: Image.Image) -> bytes:
    out = io.BytesIO()
    picture.save(out, "JPEG", quality=JPEG_QUALITY, subsampling=2, progressive=False)
    return out.getvalue()


# What a panel may ask for: raw, one LVGL RGB565 image; jpeg, baseline 4:2:0. Encoder and content type.
FORMATS: dict[str, tuple[Callable[[Image.Image], bytes], str]] = {
    "raw": (_lvgl, "application/octet-stream"),
    "jpeg": (_jpeg, "image/jpeg"),
}


def rgb565(raw: bytes, box: tuple[int, int], fit: str, at: tuple[float, float] = CENTER) -> bytes:
    """`raw` (a picture in one of SOURCE_FORMATS) as one LVGL RGB565 image in `box`."""
    return _lvgl(_picture(raw, box, fit, at))


def _encode(
    raw: bytes, box: tuple[int, int], fit: str, at: tuple[float, float], formats: tuple[str, ...]
) -> dict[str, tuple[bytes, str]]:
    """Each format's body and strong ETag, from one decode. Blocking."""
    if (shape := _shape(raw)) and max(shape[0]) < LEAST_SIDE:
        raise Refused("no picture")
    picture = _picture(raw, box, fit, at)
    bodies = {fmt: FORMATS[fmt][0](picture) for fmt in formats}
    return {fmt: (body, f'"{hashlib.sha256(body).hexdigest()}"') for fmt, body in bodies.items()}


async def _snapshot(hass: HomeAssistant, entity_id: str, width: int | None = None, height: int | None = None) -> bytes:
    """The entity's picture as its source gives it; a camera that scales its own is asked for about `width`x`height`."""
    if entity_id.startswith("camera."):
        from homeassistant.components.camera import async_get_image

        return (await async_get_image(hass, entity_id, timeout=int(FETCH_SECONDS), width=width, height=height)).content
    players = hass.data.get("media_player")
    player = players.get_entity(entity_id) if players else None
    content, _type = await player.async_get_media_image() if player else (None, None)
    if not content:
        raise Refused("source unreachable")
    return content


def on_battery(hass: HomeAssistant, entity_id: str) -> bool:
    """Whether the camera's device says how full its battery is."""
    registry = er.async_get(hass)
    entry = registry.async_get(entity_id)
    if entry is None or entry.device_id is None:
        return False
    beside = er.async_entries_for_device(registry, entry.device_id, include_disabled_entities=True)
    return any("battery" in (e.device_class, e.original_device_class) for e in beside)


def base_url(hass: HomeAssistant) -> str:
    """Home Assistant's address for a panel: one with HTTPS where there is one. Raises NoURLAvailableError."""
    try:
        return get_url(hass, require_ssl=True, allow_cloud=False, prefer_external=False)
    except NoURLAvailableError:
        return get_url(hass, allow_cloud=False, prefer_external=False)


Key = tuple[str, tuple[int, int], str, tuple[float, float], float]  # a slot's: camera, box, fit, kept part, pace


Hint = tuple[int | None, int | None]  # the size a source is asked for; (None, None): its own


@dataclass
class _Raw:
    """What a camera's source last gave, or how it failed, shared by every size of it: asked once, not once a size."""

    asked: Hint = (None, None)  # the size its source was asked for
    data: bytes | None = None  # None too once it was dropped to spare memory (`gave`): the times below still hold
    at: float = 0.0  # monotonic start of the last fetch
    took: float = 0.0  # s it took
    digest: bytes = b""  # of `data`
    given: float = 0.0  # monotonic of when that picture was new
    rest: float = 0.0  # s to leave the camera alone because it gave that again
    error: Exception | None = None  # why it gave nothing
    task: asyncio.Task[tuple[bytes, bytes]] | None = None

    def note(self, data: bytes, now: float) -> None:
        digest, self.error = hashlib.sha256(data).digest(), None
        if digest != self.digest:
            self.digest, self.given = digest, now
        self.data, self.took, self.rest = data, now - self.at, min(REST_MOST, REST_SHARE * (now - self.given))

    @property
    def gave(self) -> bool:
        """Whether the last fetch is over and gave a picture, held or not."""
        return self.at > 0 and self.task is None and self.error is None

    def ready(self) -> float:
        """Monotonic of when the camera may be asked again."""
        return self.at + max(1 / MOST_FPS, SLOW_FACTOR * self.took, self.rest)


@dataclass
class Slot:
    """One picture: a camera at one size, fit, kept part and pace, shared by every link that asks for it."""

    entity_id: str
    box: tuple[int, int]
    fit: str
    pace: float  # s between fetches at the least; 0 unless a binding asks for a slower picture
    at: tuple[float, float] = CENTER
    raw: _Raw = field(default_factory=_Raw)  # the camera's own, shared
    made: bytes = b""  # the digest of the source's picture `bodies` were made from
    used: float = 0.0  # `raw.at` of the source's picture it had last
    formats: dict[str, float] = field(default_factory=dict)  # format -> when last asked (monotonic)
    bodies: dict[str, tuple[bytes, str]] = field(default_factory=dict)  # format -> (body, ETag)
    fetched: float | None = None  # monotonic start of the last fetch
    took: float = 0.0  # s the last fetch and encode took
    work: float = 0.0  # s of it that were Home Assistant's own: decoding, scaling and encoding
    crowd: float = 0.0  # s all pictures watched at the last fetch take to make, once each
    cost: float = 0.0  # ... the last one that gave a picture: a time-out says nothing of the camera's own pace
    error: str | None = None
    failures: int = 0  # fetches failed in a row
    confirmed: float = 0.0  # monotonic of the last fetch that gave a picture
    task: asyncio.Task[None] | None = None

    def wait(self, now: float) -> float:
        """Seconds until a fetch may start: 0 when it may now."""
        if self.fetched is None:
            return 0.0
        failing = max(SLOW_FACTOR * self.took, min(FAILED_MAX_SECONDS, 2.0**self.failures)) if self.failures else 0.0
        ready = self.fetched + max(self.pace, 1 / MOST_FPS, WORK_FACTOR * max(self.work, self.crowd), failing)
        if self.raw.gave and self.raw.at == self.used:  # else another size fetched since
            ready = max(ready, self.raw.ready())
        return max(0.0, ready - now)

    def due(self, now: float) -> bool:
        return self.task is None and self.wait(now) == 0.0

    @property
    def key(self) -> Key:
        return (self.entity_id, self.box, self.fit, self.at, self.pace)


@dataclass
class _Link:
    entity_id: str
    box: tuple[int, int]
    fit: str
    pace: float
    ends: float  # monotonic
    at: tuple[float, float] = CENTER
    slots: set[Key] = field(default_factory=set)
    rest: int = LINK_REST  # s between the pictures of an asker that opens a connection for each
    via: Any = None  # the connection of its last request
    on_fault: Callable[[], None] | None = None  # called when its picture keeps failing (async_bind's `fault`)
    on_reason: Callable[[str | None], None] | None = None  # why it has no picture; None: it has one


@dataclass
class _Shape:
    """A camera's own size, as its pictures asked for without a size say; kept while nobody asks."""

    size: tuple[int, int] = (0, 0)  # (0, 0): it gave none
    turned: bool = False  # its pictures say they lie on their side, which a scaled one may no longer say
    due: float = 0.0  # monotonic when it is read anew
    doubts: int = 0  # smaller sizes read in a row

    def learn(self, size: tuple[int, int], turned: bool, now: float) -> None:
        """A smaller size is most likely a picture made for somebody else, which Home Assistant's stream gives again
        until its next keyframe: believed the third time."""
        if (size, turned) == (self.size, self.turned):
            self.due, self.doubts = now + SHAPE_SECONDS, 0
            return
        smaller = size[0] * size[1] < self.size[0] * self.size[1]
        self.due, self.doubts = now + SHAPE_SOON, self.doubts + 1 if smaller else 0
        if not smaller or self.doubts == 3:
            self.size, self.turned, self.doubts = size, turned, 0


@dataclass
class _Seen:
    """When a camera last gave a picture unlike the one before; kept while nobody asks, so a camera that stood still
    meanwhile is told at once."""

    since: float  # monotonic start of the fetch that first gave it
    wall: datetime
    asked: float
    digests: dict[Hint, bytes] = field(default_factory=dict)  # size hint -> what it gave at that size
    gaps: deque[float] = field(default_factory=lambda: deque(maxlen=2))  # s between its last new pictures
    broke: bool = False  # a fetch failed since that picture: the gap to the next is an outage, not its pace

    def note(self, box: Hint, digest: bytes, now: float) -> None:
        watched = now - self.asked < 2 * STALE_SECONDS
        known, self.asked = self.digests.get(box), now
        if known == digest:
            return
        # A size not asked before says nothing of a change; after a pause nobody watched, it starts over.
        if known is None and self.digests and watched:
            if list(self.digests) == [(None, None)]:  # the camera's first picture was asked for without a size
                self.since, self.wall = now, dt_util.utcnow()
            self.digests[box] = digest
            return
        if known is not None and watched and not self.broke:
            self.gaps.append(now - self.since)
        self.digests, self.since, self.wall, self.broke = {box: digest}, now, dt_util.utcnow(), False

    def limit(self) -> float:
        # The shorter of two gaps: one outage does not teach it that the camera is slow.
        return min(STALE_MOST, 3 * min(self.gaps)) if len(self.gaps) == 2 else 0.0


class CameraFeed:
    """The links and pictures of every panel."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.links: dict[str, _Link] = {}
        self.slots: dict[Key, Slot] = {}
        self.raws: dict[str, _Raw] = {}
        self.gone: dict[str, float] = {}  # the cameras the log says are gone -> when last asked for (monotonic)
        self.seen: dict[str, _Seen] = {}
        self.shapes: dict[str, _Shape] = {}
        self.decoding = 0
        self.turns: list[asyncio.Future[None]] = []  # who waits to decode

    @contextlib.asynccontextmanager
    async def _decoder(self) -> AsyncIterator[None]:
        """One of the DECODERS places, the newest asker first: what is looked at now comes before what has waited."""
        if self.decoding < DECODERS:
            self.decoding += 1
        else:
            self.turns.append(turn := self.hass.loop.create_future())
            try:
                await turn
            except asyncio.CancelledError:
                if not turn.cancelled():  # stopped just as it was given the place
                    self._give_place()
                raise
        try:
            yield
        finally:
            self._give_place()

    def _give_place(self) -> None:
        self.turns = [turn for turn in self.turns if not turn.done()]  # the rest were stopped
        if self.turns:
            self.turns.pop().set_result(None)
        else:
            self.decoding -= 1

    def _spare(self) -> None:
        """Keep the newest source pictures, HELD_BYTES in all, and the very newest in any case."""
        room = HELD_BYTES
        held = sorted((raw for raw in self.raws.values() if raw.data), key=lambda raw: raw.at, reverse=True)
        for raw in held:
            if (room := room - len(raw.data or b"")) < 0 and raw is not held[0]:
                raw.data = None

    def _prune(self, now: float) -> None:
        self.links = {token: link for token, link in self.links.items() if now < link.ends + GONE_SECONDS}
        used = {key for link in self.links.values() if now < link.ends for key in link.slots}
        for key in [key for key, slot in self.slots.items() if key not in used and slot.task is None]:
            del self.slots[key]
        for slot in self.slots.values():  # only what somebody watches is held, however many cameras there are
            if slot.bodies and all(now - asked >= FORMAT_SECONDS for asked in slot.formats.values()):
                slot.bodies = {}
        watched = {key[0] for key, slot in self.slots.items() if slot.bodies or slot.task}
        for entity, raw in self.raws.items():
            if entity not in watched and raw.task is None:  # as for a panel that is offline
                raw.data = None
        asked = {key[0] for key in self.slots}
        # An outage outlives the pause between two tries; one nobody asked about for long may have ended unseen.
        gone = {entity: now if entity in asked else at for entity, at in self.gone.items()}
        self.gone = {entity: at for entity, at in gone.items() if now - at < GONE_SECONDS}
        self.raws = {entity: raw for entity, raw in self.raws.items() if entity in asked or raw.task is not None}

    def link(
        self,
        entity_id: str,
        box: tuple[int, int],
        fit: str,
        pace: float = 0.0,
        sizes: set[Any] | None = None,
        on_fault: Callable[[], None] | None = None,
        on_reason: Callable[[str | None], None] | None = None,
        position: str | None = None,
        rest: int = LINK_REST,
    ) -> str:
        """A new token for the picture; `sizes` is shared by a binding's tokens."""
        now = monotonic()
        self._prune(now)
        pace = self._pace(entity_id, pace)
        token = secrets.token_urlsafe(24)
        sizes = set() if sizes is None else sizes
        at = anchor(position) if fit in ("cover", "none") else CENTER  # nothing else cuts: one picture for all
        link = self.links[token] = _Link(
            entity_id, box, fit, pace, now + LINK_SECONDS, at, sizes, rest, None, on_fault, on_reason
        )
        self._slot(link, box)
        return token

    def end(self, token: str) -> None:
        now = monotonic()
        if link := self.links.get(token):
            link.ends = min(link.ends, now)
        self._prune(now)  # its pictures go with it

    def _slot(self, link: _Link, box: tuple[int, int]) -> Slot | None:
        key = (link.entity_id, box, link.fit, link.at, link.pace)
        if key not in link.slots and len(link.slots) >= SLOTS_PER_LINK:
            return None
        slot = self.slots.get(key)
        if slot is None:
            raw = self.raws.setdefault(link.entity_id, _Raw())
            slot = self.slots[key] = Slot(link.entity_id, box, link.fit, link.pace, link.at, raw)
        link.slots.add(key)
        return slot

    def _start(self, slot: Slot) -> asyncio.Task[None]:
        slot.fetched = now = monotonic()
        watched = (s for s in self.slots.values() if s.formats and now - max(s.formats.values()) < WATCH_SECONDS)
        slot.crowd = sum(s.work for s in watched)
        task = self.hass.async_create_background_task(self._fetch(slot), f"{DOMAIN} camera {slot.entity_id}")
        slot.task = None if task.done() else task  # an eager start may have finished it already
        return task

    def _live(self, entity_id: str) -> bool:
        """Whether a picture of it is meant to be of now: a camera, not a cover or a file."""
        if not entity_id.startswith("camera."):
            return False
        entry = er.async_get(self.hass).async_get(entity_id)
        return entry is None or entry.platform not in STILL_PLATFORMS

    def _pace(self, entity_id: str, pace: float) -> float:
        """A binding's pace as its camera bears it: often enough to be confirmed within its limit, not so often that a
        battery is empty."""
        if not self._live(entity_id):
            return pace
        return max(min(pace, STALE_MOST / 3), BATTERY_PACE if on_battery(self.hass, entity_id) else 0.0)

    def _limit(self, slot: Slot) -> float:
        """How long its picture counts as current without a new one."""
        seen = self.seen.get(slot.entity_id)
        own = 3 * max(slot.pace, SLOW_FACTOR * slot.cost)
        return max(STALE_SECONDS, min(STALE_MOST, own), seen.limit() if seen else 0.0)

    def since(self, entity_id: str) -> datetime | None:
        """When the camera's newest picture came, if it ever gave one."""
        seen = self.seen.get(entity_id)
        return seen.wall if seen else None

    async def probe(
        self, entity_id: str, box: tuple[int, int], fit: str, pace: float, position: str | None = None
    ) -> bool:
        """One fetch for a tile told there is no picture: whether there is a new one now."""
        at = anchor(position) if fit in ("cover", "none") else CENTER  # the tile's own slot, as `link` keys it
        raw, pace = self.raws.setdefault(entity_id, _Raw()), self._pace(entity_id, pace)
        slot = self.slots.get((entity_id, box, fit, at, pace)) or Slot(entity_id, box, fit, pace, at, raw)
        if task := slot.task or self._start(slot):
            await asyncio.shield(task)
        return slot.error is None

    def _hint(self, slot: Slot) -> Hint:
        """The size to ask the source for: its own proportions, as small as every picture of it allows. Home Assistant's
        stream and go2rtc squeeze a picture into the very size asked for, so the first is asked for without one."""
        others = (s for s in self.slots.values() if s.entity_id == slot.entity_id and s.formats)
        pictures = [slot, *others]
        shape = self.shapes.get(slot.entity_id)
        if shape is None or shape.turned or any(p.fit == "none" for p in pictures):
            return None, None
        if not all(shape.size):  # it gives no picture of its own size: a squeezed one is better than none
            return max(p.box[0] for p in pictures), max(p.box[1] for p in pictures)
        width, height = shape.size
        sides = [(p.box[0] / width, p.box[1] / height, p.fit) for p in pictures]
        scale = max(min(w, h) if fit == "contain" else max(w, h) for w, h, fit in sides)
        return (None, None) if scale >= 1 else (math.ceil(width * scale), math.ceil(height * scale))

    async def _learn(self, entity_id: str, data: bytes, asked: Hint = (None, None)) -> None:
        """What a picture asked for without a size says of the camera; `asked`: the size of the one made before it."""
        read, now = await self.hass.async_add_executor_job(_shape, data), monotonic()
        shape = self.shapes.setdefault(entity_id, _Shape())
        if read and read[0] == asked:  # that one, given again
            shape.due = now + SHAPE_SOON
        elif read:
            shape.learn(*read, now)

    async def _reread(self, entity_id: str, asked: Hint) -> None:
        """The camera's proportions again, beside its pictures: one that fails or is late takes none of them away."""
        await _sleep(SHAPE_DELAY)
        try:
            await self._learn(entity_id, await _snapshot(self.hass, entity_id), asked)
        except Exception as err:  # whatever a camera's integration raises; the pictures tell of a fault
            _LOGGER.debug("Camera %s: its proportions were not read: %s", entity_id, blanked(str(err)))

    async def _raw(self, slot: Slot) -> tuple[bytes, bytes]:
        """The source's picture and its digest for `slot`: one already under way, or one it has not had from while
        the camera still rests or from less than the slot's pace ago, is shared by every size of the camera; else a
        new snapshot, large enough for every size (`_hint`)."""
        raw = slot.raw
        if raw.task is not None:
            slot.used = raw.at
            return await asyncio.shield(raw.task)
        fresh = raw.data is not None and monotonic() < max(raw.at + slot.pace, raw.ready())
        if fresh and (raw.at != slot.used or any(fmt not in slot.bodies for fmt in slot.formats)):
            slot.used = raw.at
            return raw.data, raw.digest
        # Another size heard it fail.
        if raw.error and raw.at != slot.used and monotonic() < raw.at + FAILED_MAX_SECONDS:
            slot.used = raw.at
            raise raw.error.with_traceback(None)
        raw.asked = self._hint(slot)
        raw.data, raw.error, raw.at = None, None, monotonic()
        slot.used = raw.at

        async def take() -> tuple[bytes, bytes]:
            try:
                data = await _snapshot(self.hass, slot.entity_id, *raw.asked)
                now = monotonic()
                raw.note(data, now)
                self._spare()
                seen = self.seen.setdefault(slot.entity_id, _Seen(now, dt_util.utcnow(), now))
                seen.note(raw.asked, raw.digest, now)
                if raw.asked == (None, None):
                    await self._learn(slot.entity_id, data)
                elif now >= (shape := self.shapes[slot.entity_id]).due:
                    shape.due = now + SHAPE_SECONDS
                    name = f"{DOMAIN} camera {slot.entity_id} proportions"
                    self.hass.async_create_background_task(self._reread(slot.entity_id, raw.asked), name)
                return data, raw.digest
            except Exception as err:
                raw.error = err
                if raw.asked == (None, None):
                    self.shapes.setdefault(slot.entity_id, _Shape())
                if seen := self.seen.get(slot.entity_id):
                    seen.broke = True
                raise
            finally:
                raw.task = None

        task = self.hass.async_create_background_task(take(), f"{DOMAIN} camera {slot.entity_id} source")
        raw.task = None if task.done() else task  # an eager start may have finished it already
        # An asker that gave up first no longer hears of a failure: read here, or Home Assistant logs it as an error.
        task.add_done_callback(lambda done: done.cancelled() or done.exception())
        return await asyncio.shield(task)

    async def _rested(self, slot: Slot) -> None:
        """Before a picture that was dropped is asked for again: the camera gets the rest it would have had."""
        raw = slot.raw
        if raw.gave and raw.data is None:
            ready = max(raw.ready(), raw.at + min(slot.pace, BATTERY_PACE))
            await _sleep(max(0.0, ready - monotonic()))

    def _report(self, slot: Slot) -> None:
        """Tell the tiles that draw this picture, once it has failed FAULT_AFTER times in a row."""
        if not slot.error or slot.failures < FAULT_AFTER:
            return
        now, key = monotonic(), slot.key
        for link in list(self.links.values()):
            if link.on_fault and now < link.ends and key in link.slots:
                link.on_fault()

    def _tell(self, slot: Slot) -> None:
        """What the last fetch came to, for the editors that draw this picture (HA-170): a failure only where there is
        no picture, or none for so long that the tiles take theirs away (`_report`)."""
        if slot.error and slot.bodies and slot.failures < FAULT_AFTER:
            return
        now, key = monotonic(), slot.key
        for link in list(self.links.values()):
            if link.on_reason and key in link.slots and now < link.ends:
                link.on_reason(slot.error)

    def _log(self, slot: Slot, why: str) -> None:
        """One line when a camera's outage starts (when its tiles say so) and one when it is back; none in between."""
        if slot.error and slot.failures >= FAULT_AFTER and slot.entity_id not in self.gone:
            self.gone[slot.entity_id] = monotonic()
            _LOGGER.warning("Camera %s sends no picture: %s", slot.entity_id, why or slot.error)
        elif not slot.error and slot.entity_id in self.gone:
            del self.gone[slot.entity_id]
            _LOGGER.warning("Camera %s sends pictures again", slot.entity_id)

    async def _fetch(self, slot: Slot) -> None:
        """One snapshot, encoded in every format asked for; on failure the last frames stay."""
        started, waited, why = monotonic(), 0.0, ""
        try:
            await self._rested(slot)
            waited = monotonic() - started
            async with asyncio.timeout(FETCH_SECONDS):
                made = (await self._raw(slot))[1]  # the picture itself is not held while it waits to be decoded
            seen = self.seen.get(slot.entity_id)
            if seen and self._live(slot.entity_id) and monotonic() - seen.since >= self._limit(slot):
                raise Refused(NO_NEW_PICTURE)
            asked = [fmt for fmt, when in slot.formats.items() if started - when < FORMAT_SECONDS]
            formats, queued = tuple(sorted(asked or ["raw"])), monotonic()
            began = queued
            alike = (s for s in self.slots.values() if s.key[:-1] == slot.key[:-1] and s.made == made)  # at any pace
            if same := next((s for s in alike if all(fmt in s.bodies for fmt in formats)), None):
                slot.bodies = same.bodies
            else:
                raw = None
                while raw is None:
                    if slot.raw.data is None:  # dropped while it waited: fetched anew, and then the newest in the queue
                        await self._rested(slot)
                        async with asyncio.timeout(FETCH_SECONDS):
                            await self._raw(slot)
                    async with self._decoder():
                        if (raw := slot.raw.data) is None:
                            continue
                        made, began = slot.raw.digest, monotonic()
                        args = (raw, slot.box, slot.fit, slot.at, formats)
                        slot.bodies = await self.hass.async_add_executor_job(_encode, *args)
                waited += began - queued
            slot.made = made
            slot.work = monotonic() - began  # next to nothing for a picture that stands still
        except TimeoutError:
            slot.error = "source timed out"
        except Refused as err:
            slot.error = str(err)
        except (HomeAssistantError, OSError, ValueError) as err:
            slot.error, why = "source unreachable", blanked(str(err))
        else:
            slot.error = None
        finally:
            slot.took = monotonic() - started - waited
            slot.failures = slot.failures + 1 if slot.error else 0
            if not slot.error:
                slot.confirmed, slot.cost = monotonic(), slot.took
            elif slot.error == NO_NEW_PICTURE or (
                slot.confirmed and self._live(slot.entity_id) and monotonic() - slot.confirmed >= self._limit(slot)
            ):  # too old to wait for a second try
                slot.failures = max(slot.failures, FAULT_AFTER)
            if slot.failures >= FAULT_AFTER:  # its tiles say it is gone: no later link brings an old picture back
                slot.bodies = {}
            slot.task = None
        self._log(slot, why)
        self._tell(slot)
        if slot.error:
            self._report(slot)

    async def answer(
        self, token: str, query: Any, etags: set[str], via: Any = None, hidden: bool = False
    ) -> web.StreamResponse:
        """`via`: the connection it came over. An asker that closed the one before opens one for each picture, which
        keeps a small panel busy: it is told to rest between two. Behind a proxy `via` is None, since the connection is
        the proxy's; a panel there (`hidden`) rests unless its request says that it keeps its own (`keep=1`)."""
        now = monotonic()
        self._prune(now)
        link = self.links.get(token)
        if link is None:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        if now >= link.ends:
            return web.Response(status=HTTPStatus.GONE)
        try:
            box, fmt = _asked(query, link.box)
        except ValueError as err:
            return web.Response(status=HTTPStatus.BAD_REQUEST, text=str(err))
        closed = None not in (via, link.via) and link.via is not via and link.via.transport is None
        rest = link.rest if closed or (hidden and query.get("keep") != "1") else 0
        link.via = via
        slot = self._slot(link, box)
        if slot is None:
            headers = {"Retry-After": str(ROTATE_SECONDS)}  # the next link may ask for other sizes
            return web.Response(status=HTTPStatus.TOO_MANY_REQUESTS, text="too many sizes", headers=headers)
        new_format = fmt not in slot.formats
        slot.formats[fmt] = now
        if slot.bodies and self._live(slot.entity_id) and now - slot.confirmed >= self._limit(slot):
            slot.bodies = {}  # nobody asked for a while, or the source hangs: the next frame, or none
        if slot.due(now) or (new_format and slot.task is None and fmt not in slot.bodies):
            self._start(slot)  # with a frame there, it is answered now and the next one comes behind it
        if fmt not in slot.bodies and slot.task:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(FIRST_FRAME_SECONDS):
                    await asyncio.shield(slot.task)
        elif fmt in slot.bodies and (slot.bodies[fmt][1] in etags or "*" in etags):
            await self._next(slot)
        if fmt not in slot.bodies:
            retry = str(max(1, math.ceil(slot.wait(monotonic()))))
            text = slot.error or "stream not ready"
            self._report(slot)
            if slot.error:
                self._tell(slot)
            return web.Response(status=HTTPStatus.SERVICE_UNAVAILABLE, text=text, headers={"Retry-After": retry})
        body, etag = slot.bodies[fmt]
        headers = {"ETag": etag, "Cache-Control": "no-cache"}
        if etag in etags or "*" in etags:
            headers["Retry-After"] = str(max(rest, 0 if slot.task else self._again(slot)))
            return web.Response(status=HTTPStatus.NOT_MODIFIED, headers=headers)
        if rest:
            headers["Retry-After"] = str(rest)
        return web.Response(body=body, content_type=FORMATS[fmt][1], headers=headers)

    def _again(self, slot: Slot) -> int:
        """Seconds until the holder of the newest frame asks again."""
        wait = int(slot.wait(monotonic()))
        # A still camera too: the design counts the seconds since an answer, whatever the camera shows.
        return min(wait, STAND_SECONDS // 2) if slot.entity_id.startswith("camera.") else wait

    async def _next(self, slot: Slot) -> None:
        """Up to HOLD_SECONDS for a frame newer than the one the asker holds: started once the source can bear it."""
        ends = monotonic() + HOLD_SECONDS
        if slot.task is None and (wait := slot.wait(monotonic())) <= HOLD_SECONDS:
            await _sleep(wait)
            if slot.due(monotonic()):
                self._start(slot)
        if slot.task and (left := ends - monotonic()) > 0:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(left):
                    await asyncio.shield(slot.task)

    def diagnostics(self) -> dict[str, Any]:
        """Counts and sizes; never a token."""
        now = monotonic()
        return {
            "links": sum(now < link.ends for link in self.links.values()),
            "ended_links": sum(now >= link.ends for link in self.links.values()),
            "pictures": [
                {
                    "entity_id": slot.entity_id,
                    "box": list(slot.box),
                    "fit": slot.fit,
                    "at": list(slot.at),
                    "pace": slot.pace,
                    "bytes": {fmt: len(body) for fmt, (body, _etag) in slot.bodies.items()},
                    "age": None if slot.fetched is None else round(now - slot.fetched, 1),
                    "took": round(slot.took, 3),
                    "error": slot.error,
                }
                for slot in self.slots.values()
            ],
        }


_sleep = asyncio.sleep  # tests replace it with their clock


def _asked(query: Any, bound: tuple[int, int]) -> tuple[tuple[int, int], str]:
    """The box and format a request asks for; the bound box and raw where it names none. Raises ValueError."""
    fmt = query.get("fmt", "raw")
    if fmt not in FORMATS:
        raise ValueError("unsupported format")
    if "w" not in query and "h" not in query:
        return bound, fmt
    try:
        box = (int(query["w"]), int(query["h"]))
    except (KeyError, ValueError) as err:
        raise ValueError("w and h are whole numbers, both or neither") from err
    if not all(1 <= side <= MAX_SIDE for side in box) or box[0] * box[1] > MAX_PIXELS:
        raise ValueError(f"w and h are 1 to {MAX_SIDE}, at most {MAX_PIXELS} pixels")
    return box, fmt


class CameraView(HomeAssistantView):
    """A link: whoever holds it gets the picture, until it ends; it is its own credential."""

    url = PATH + "/{token}"
    name = f"api:{DOMAIN}:camera"
    requires_auth = False

    def __init__(self, feed: CameraFeed) -> None:
        self.feed = feed

    async def get(self, request: web.Request, token: str) -> web.StreamResponse:
        etags = _etags(request.headers.get("If-None-Match", ""))
        proxied = "X-Forwarded-For" in request.headers
        # A panel's requests name Espressif's client; a browser keeps its connection.
        hidden = proxied and request.headers.get("User-Agent", "").startswith("ESP32")
        return await self.feed.answer(token, request.query, etags, None if proxied else request.protocol, hidden)


def _etags(header: str) -> set[str]:
    return {tag.strip().removeprefix("W/") for tag in header.split(",") if tag.strip()}


def async_feed(hass: HomeAssistant) -> CameraFeed:
    """The one feed, its view registered on first use."""
    data = hass.data.setdefault(DOMAIN, {})
    if "camera" not in data:
        data["camera"] = CameraFeed(hass)
        if hass.http is not None:
            hass.http.register_view(CameraView(data["camera"]))
    return data["camera"]


def _address(hass: HomeAssistant, token: str) -> str | None:
    try:
        base = base_url(hass)
    except NoURLAvailableError:
        _LOGGER.warning("Home Assistant has no address a panel could load a picture from")
        return None
    if base.startswith("https:"):
        ir.async_delete_issue(hass, DOMAIN, ISSUE_HTTP)
    else:
        ir.async_create_issue(
            hass,
            DOMAIN,
            ISSUE_HTTP,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_HTTP,
            learn_more_url=HTTPS_DOCS,
        )
    return f"{base}{PATH}/{token}"


@callback
def async_bind(
    hass: HomeAssistant,
    key: str,
    entity_id: str,
    box: tuple[int, int],
    fit: str,
    pace: float,
    on_rotate: Callable[[dict[str, Any]], None],
    fault: bool = False,
    on_reason: Callable[[str, str | None], None] | None = None,
    position: str | None = None,
    rest: int = LINK_REST,
) -> tuple[str | None, Callable[[], None]]:
    """The link for `key` now, and the call that ends it; every ROTATE_SECONDS `on_rotate({key: link})`.

    `fault`: while the picture keeps failing (FAULT_AFTER fetches in a row) `on_rotate({key: ""})` says there is none,
    and `{key}_since` when the last new one came, in the person's words (empty: never). The link is given again only
    once a fetch, tried every FAULT_SECONDS, has a picture: a panel shows nothing old meanwhile.
    `on_reason(key, why)`: why there is no picture, from the first failure until one arrives (None), or why no link."""
    feed = async_feed(hass)
    sizes: set[Any] = set()
    faulted = stopped = False
    retry: Callable[[], None] | None = None

    @callback
    def failed() -> None:
        nonlocal faulted, retry
        if faulted:
            return
        faulted = True
        on_rotate({key: ""})
        retry = async_call_later(hass, FAULT_SECONDS, again)
        hass.async_create_task(say(), eager_start=True)

    async def since() -> str:
        """Since when there is no new picture, as words; empty while the camera never gave one."""
        from .spec import async_texts

        if (when := feed.since(entity_id)) is None:
            return ""
        texts, local = await async_texts(hass), dt_util.as_local(when)
        day = "" if local.date() == dt_util.now().date() else f"{local:%d.%m.} "
        return texts["no_new_picture"].replace("{time}", f"{day}{local:%H:%M}")

    async def say() -> None:
        text = await since()
        if text and faulted and not stopped:
            on_rotate({f"{key}_since": text})

    async def farewell() -> None:
        """Home Assistant stops: nothing will say the picture on the glass grows old, so it goes now."""
        text = await since()
        if not stopped:
            on_rotate({key: "", f"{key}_since": text})
            await _sleep(3 * PATCH_DEBOUNCE)  # the panel's patch goes out after its debounce

    async def again(_now: Any) -> None:
        nonlocal faulted, retry
        retry = None
        there = await feed.probe(entity_id, box, fit, pace, position)
        if stopped:
            return
        if not there:
            retry = async_call_later(hass, FAULT_SECONDS, again)
            hass.async_create_task(say(), eager_start=True)  # the day may have turned
            return
        faulted = False
        on_rotate({key: address(tokens[-1]), f"{key}_since": ""})

    said: str | None = None

    @callback
    def reason(why: str | None) -> None:
        nonlocal said
        if on_reason is not None and why != said:
            said = why
            on_reason(key, why)

    def make() -> str:
        on_fault, told = failed if fault else None, reason if on_reason else None
        return feed.link(entity_id, box, fit, pace, sizes, on_fault, told, position, rest)

    def address(token: str) -> str | None:
        link = _address(hass, token)
        if link is not None and feed._live(entity_id):
            link += f"?stand={STAND_SECONDS}"
        if link is None:
            reason(NO_ADDRESS)
        elif said == NO_ADDRESS:
            reason(None)
        return link

    tokens = [make()]
    goodbye = hass.async_add_shutdown_job(HassJob(farewell)) if fault else lambda: None

    @callback
    def rotate(_now: Any) -> None:
        tokens.append(make())
        del tokens[:-2]  # the one before still lives out its time
        if not faulted:
            on_rotate({key: address(tokens[-1])})

    unsubscribe = async_track_time_interval(hass, rotate, timedelta(seconds=ROTATE_SECONDS))

    @callback
    def stop() -> None:
        nonlocal stopped
        stopped = True
        goodbye()
        unsubscribe()
        if retry is not None:
            retry()
        for token in tokens:
            feed.end(token)

    return address(tokens[0]), stop
