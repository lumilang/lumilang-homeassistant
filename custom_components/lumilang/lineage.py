"""What this home knows about store designs across a restart, in `.storage`: the item each lineage was shared as, which
store version a copy made here came from (so sharing it names that version, and the store credits its author) and the
public words of that item. Nothing of it leaves but the version id a share or a showing names."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store as Storage
from homeassistant.util.hass_dict import HassKey

from .const import DOMAIN

SHARES: HassKey[Shares] = HassKey(f"{DOMAIN}_store_shares")


class Shares:
    """lineage -> store item id (`items`; a lineage: `design:<id>`, `file:<name>`, `link:<assistant link>`,
    `copy:<a copy made here>`, or `store:<item>` for a reused one), lineage -> the version it was made from
    (`origins`: `{item, version, sha?}`), and item id -> `{title, author, license}` of what was put on a panel
    or copied here (`credits`)."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Storage[dict[str, Any]] = Storage(hass, 1, f"{DOMAIN}.store_shares")
        self.items: dict[str, str] = {}
        self.origins: dict[str, dict[str, str]] = {}
        self.credits: dict[str, dict[str, Any]] = {}
        self._loaded = False

    async def async_load(self) -> None:
        if not self._loaded:
            data = (await self._store.async_load()) or {}
            self.items, self.origins = data.get("items", {}), data.get("origins", {})
            self.credits = data.get("credits", {})
            self._loaded = True

    async def _async_save(self) -> None:
        await self._store.async_save({"items": self.items, "origins": self.origins, "credits": self.credits})

    async def async_set(self, lineage: str, item: str) -> None:
        self.items[lineage] = item
        await self._async_save()

    async def async_copied(self, old: str, new: str) -> None:
        """A copy of something made from a store design comes from that design too."""
        if origin := self.origins.get(old):
            self.origins[new] = origin
            await self._async_save()

    async def async_kept(self, lineages: list[str], source: dict[str, Any] | None) -> None:
        """Screen files were written from a history entry: they come from what it came from, or from nothing."""
        origin = {"item": source["item"], "version": source["version"]} if source and source.get("version") else None
        for lineage in lineages:
            if origin:
                self.origins[lineage] = origin
            else:
                self.origins.pop(lineage, None)
        await self._async_save()

    async def async_made(
        self, item: str, credit: dict[str, Any], lineage: str | None = None, origin: dict[str, str] | None = None
    ) -> None:
        """A store design was put on a panel or copied here: its words, and the origin of what it became."""
        self.credits[item] = credit
        if lineage and origin:
            self.origins[lineage] = origin
        await self._async_save()


async def async_shares(hass: HomeAssistant) -> Shares:
    shares = hass.data.setdefault(SHARES, Shares(hass))
    await shares.async_load()
    return shares


def spec_hash(spec: Any) -> str:
    """A tile design's spec as one hash: the same while nothing of it changed."""
    return hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()
