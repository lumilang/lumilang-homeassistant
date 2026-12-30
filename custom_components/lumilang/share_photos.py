"""The photos picked in the Share sheet (HA-281): kept in memory until the design is shared, one hour at most. The
browser sends each file here, since only Home Assistant holds the account that may add it to the store's item; the
store draws each one anew, so nothing a camera wrote into the file goes on."""  # @req HA-281

from __future__ import annotations

from http import HTTPStatus
import secrets
from time import monotonic
from typing import ClassVar

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN

PATH = f"/api/{DOMAIN}/share/photos"
MOST = 6
MAX_BYTES = 10 * 1024 * 1024
KEPT_SECONDS = 3600
PHOTOS: HassKey[Photos] = HassKey(f"{DOMAIN}_share_photos")


def kind_of(data: bytes) -> str | None:
    """The media type its first bytes say it has, whatever the browser called it."""
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


class Photos:
    """At most MOST photos, the oldest going first, each for an hour."""

    def __init__(self) -> None:
        self._kept: dict[str, tuple[float, bytes, str]] = {}

    def _drop(self) -> None:
        now = monotonic()
        self._kept = {k: v for k, v in self._kept.items() if v[0] > now}

    def add(self, data: bytes, kind: str) -> str:
        self._drop()
        while len(self._kept) >= MOST:
            self._kept.pop(next(iter(self._kept)))
        photo = secrets.token_hex(16)
        self._kept[photo] = (monotonic() + KEPT_SECONDS, data, kind)
        return photo

    def get(self, photo: str) -> tuple[bytes, str] | None:
        self._drop()
        found = self._kept.get(photo)
        return (found[1], found[2]) if found else None

    def forget(self, photo: str) -> None:
        self._kept.pop(photo, None)


class PhotosView(HomeAssistantView):
    """POST one picture (its bytes are the body), DELETE one: a signed-in admin only."""

    url = PATH
    extra_urls: ClassVar[list[str]] = [PATH + "/{photo}"]
    name = f"api:{DOMAIN}:share_photos"

    def __init__(self, photos: Photos) -> None:
        self.photos = photos

    def _refused(self, request: web.Request) -> web.Response | None:
        user = request.get("hass_user")
        return None if user is not None and user.is_admin else self.json_message("admin only", HTTPStatus.FORBIDDEN)

    async def post(self, request: web.Request, photo: str | None = None) -> web.Response:
        if no := self._refused(request):
            return no
        data = bytearray()
        async for chunk in request.content.iter_chunked(64 * 1024):
            data += chunk
            if len(data) > MAX_BYTES:
                return self.json({"code": "photo_too_large"}, HTTPStatus.REQUEST_ENTITY_TOO_LARGE)
        if (kind := kind_of(bytes(data[:16]))) is None:
            return self.json({"code": "photo_kind"}, HTTPStatus.UNSUPPORTED_MEDIA_TYPE)
        return self.json({"id": self.photos.add(bytes(data), kind)})

    async def delete(self, request: web.Request, photo: str = "") -> web.Response:
        if no := self._refused(request):
            return no
        self.photos.forget(photo)
        return self.json({})


def async_setup(hass: HomeAssistant) -> None:
    hass.data[PHOTOS] = Photos()
    hass.http.register_view(PhotosView(hass.data[PHOTOS]))
