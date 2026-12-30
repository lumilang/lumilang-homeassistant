"""One camera per scenario. A `scene` camera serves that PNG; any other frame is one solid colour whose
RGB565 value is BASE + the frame number, so a test reads the frame a panel got off its first pixel.
Every snapshot's bytes are new, as a live camera's noise makes them, while its pixels stay; a `frozen` camera gives the
same bytes each time."""

from __future__ import annotations

import asyncio
from functools import lru_cache
import io
import itertools
from pathlib import Path
from time import monotonic
from typing import Any

from homeassistant.components.camera import Camera
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_platform

from . import PARAMS

SCENES = Path(__file__).parent / "scenes"
BASE = 0x8410  # mid grey
FRAMES = 0x10000 - BASE  # a counter wraps here, so BASE + frame stays one RGB565 value
NOISE = itertools.count()  # bytes after a PNG's end, which no decoder reads


def colour(frame: int) -> tuple[int, int, int]:
    v = BASE + frame
    return (v >> 11) << 3, ((v >> 5) & 0x3F) << 2, (v & 0x1F) << 3


@lru_cache(maxsize=8)
def scene(name: str) -> bytes:
    return (SCENES / f"{name}.png").read_bytes()


@lru_cache(maxsize=16)
def png(size: tuple[int, int], frame: int) -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", size, colour(frame)).save(out, "PNG")
    return out.getvalue()


async def async_setup_platform(hass: HomeAssistant, config, async_add_entities, discovery_info=None) -> None:
    async_add_entities(FakeCamera(c) for c in (discovery_info or {}).get("cameras", []))
    entity_platform.async_get_current_platform().async_register_entity_service("set", PARAMS, "async_set")


class FakeCamera(Camera):
    def __init__(self, conf: dict[str, Any]) -> None:
        super().__init__()
        self._attr_name = f"Fake {conf['name']}"  # camera.fake_<name>
        self.content_type = "image/png"
        self.conf = conf
        self._reset()

    def _reset(self) -> None:
        self.since, self.frame, self.requests = monotonic(), 0, 0

    @property
    def available(self) -> bool:
        return self.conf["scenario"] != "unavailable"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {**self.conf, "frame": self.frame, "requests": self.requests}

    async def async_set(self, **params: Any) -> None:
        self.conf = {**self.conf, **params}
        self._reset()
        self.async_write_ha_state()

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        self.requests += 1
        try:
            data = await self._image(self.conf)
            return data if self.conf["scenario"] == "frozen" else data + next(NOISE).to_bytes(4)
        finally:
            self.async_write_ha_state()  # once the snapshot is done: `requests` counts finished ones

    async def _image(self, c: dict[str, Any]) -> bytes:
        if not self.available or (c["scenario"] == "flaky" and self.requests % c["every"] == 0):
            raise HomeAssistantError(f"{self.entity_id}: {c['scenario']}")
        if c["scenario"] == "slow":
            await asyncio.sleep(c["delay"])
        if c["scene"]:
            return await self.hass.async_add_executor_job(scene, c["scene"])
        if c["scenario"] == "changing":
            self.frame = int((monotonic() - self.since) * c["fps"]) % FRAMES
        w, h = (int(n) for n in c["size"].split("x"))
        return await self.hass.async_add_executor_job(png, (w, h), self.frame)
