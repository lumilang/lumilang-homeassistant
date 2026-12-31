"""The saved versions of designs, each design's in a file of its own under .storage/lumilang.design_versions/.

One save rewrites one design's file, not every design's. The versions of one design are nearly alike, so they are packed
together: 100 versions of 25 KB each are about 15 KB on disk, in Home Assistant's backups too.  @req HA-304
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import json
import logging
import lzma
from pathlib import Path
from typing import Any
from urllib.parse import quote

from homeassistant.core import HomeAssistant
from homeassistant.util.file import WriteError, write_utf8_file

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
# Versions kept per design, a design of tiles or a free one: the oldest goes past it, and the history says how many did.
HISTORY_MAX = 100
# And this much text of them, unpacked: only a design past 320 KB meets it before the number. It bounds the file (under
# 10 MB, were every version another design) and the memory a save takes.
HISTORY_BYTES = 32 * 1024 * 1024
# Looks back over the version before also where one is large: with the preset's own 256 KB a design of 1 MB took 15 MB.
PACK = [{"id": lzma.FILTER_LZMA2, "preset": 0, "dict_size": 4 * 1024 * 1024}]
FOLDER = (".storage", f"{DOMAIN}.design_versions")
type Kept = dict[str, Any]  # {"versions": [{rev, saved, ...}], oldest first, "saves": all there were}


def _empty() -> Kept:
    return {"versions": [], "saves": 0}


class Versions:
    """Reads and writes the files, one change at a time."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._folder = Path(hass.config.path(*FOLDER))
        self._lock = asyncio.Lock()

    def _path(self, key: str) -> Path:
        return self._folder / f"{quote(key, safe='')}.json.xz"

    def _read(self, key: str) -> Kept:
        try:
            packed = self._path(key).read_bytes()
        except FileNotFoundError:
            return _empty()
        kept: Kept = json.loads(lzma.decompress(packed))
        return kept

    def _change(self, key: str, change: Callable[[Kept], None]) -> None:
        path = self._path(key)
        try:
            kept = self._read(key)
        except (lzma.LZMAError, ValueError) as err:
            aside = path.with_suffix(".damaged")
            path.replace(aside)
            _LOGGER.error("The saved versions of design %s cannot be read, kept as %s: %s", key, aside, err)
            kept = _empty()
        change(kept)
        texts: list[str] = []
        room = HISTORY_BYTES
        for version in reversed(kept["versions"][-HISTORY_MAX:]):
            text = json.dumps(version, ensure_ascii=False, separators=(",", ":"))
            room -= len(text)
            if room < 0 and texts:  # the newest always stays
                break
            texts.append(text)
        self._folder.mkdir(parents=True, exist_ok=True)
        packed = f'{{"versions":[{",".join(reversed(texts))}],"saves":{kept["saves"]}}}'.encode()
        write_utf8_file(str(path), lzma.compress(packed, filters=PACK), private=True, mode="wb")

    async def async_read(self, key: str) -> Kept:
        """What is kept of a design; nothing of one never saved. A file that cannot be read raises."""
        async with self._lock:
            return await self._hass.async_add_executor_job(self._read, key)

    async def async_add(self, key: str, *versions: dict[str, Any]) -> None:
        """Keep versions as the newest, but for those kept already. One that says the same as the newest is no new
        version: that one takes its number. A disk that takes no write is logged, and the design itself is saved all
        the same."""

        def change(kept: Kept) -> None:
            have = {v["rev"] for v in kept["versions"]}
            for version in versions:
                if version["rev"] in have:
                    continue
                last = kept["versions"][-1] if kept["versions"] else None
                if last and _content(last) == _content(version):
                    last["rev"] = version["rev"]
                    continue
                kept["versions"].append(version)
                kept["saves"] += 1

        async with self._lock:
            try:
                await self._hass.async_add_executor_job(self._change, key, change)
            except (WriteError, OSError) as err:
                _LOGGER.error("A version of design %s could not be kept: %s", key, err)

    async def async_take_over(self, old: dict[str, Kept]) -> bool:
        """The versions of the one store all designs shared (up to 0.4.12), before those kept since. Whether every one
        is on the disk now, so that store may go."""

        def take(kept: Kept, was: Kept) -> None:
            have = {v["rev"] for v in kept["versions"]}
            more = [v for v in was["versions"] if v["rev"] not in have]
            before = max(0, was["saves"] - len(was["versions"])) if not have else 0
            kept["versions"] = sorted([*kept["versions"], *more], key=lambda v: v["rev"])
            kept["saves"] += before + len(more)

        def run() -> None:
            for key, was in old.items():
                self._change(key, lambda kept, was=was: take(kept, was))  # type: ignore[misc]
                self._read(key)

        async with self._lock:
            try:
                await self._hass.async_add_executor_job(run)
            except (WriteError, OSError) as err:
                _LOGGER.error("The designs' saved versions could not be taken over, tried again on a restart: %s", err)
                return False
        return True

    async def async_remove(self, key: str) -> None:
        async with self._lock:
            await self._hass.async_add_executor_job(lambda: self._path(key).unlink(missing_ok=True))


def _content(version: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in version.items() if k not in ("rev", "saved")}
