"""Panel firmware Home Assistant offers to each panel (lumilang-interfaces OTA-24).

The bundle is a store channel's signed `firmware.json` and the images it names, byte for byte, in the folder
`lumilang_firmware` of the configuration, with `bundle.json` pinning each file's SHA-256. Home Assistant fetches the
manifest from lumilang.ai/install/firmware/ once a day (switchable off) and a chip's image when a person presses
install (firmware_feed.py); a person can also fill the folder by hand, and a bundle whose `origin` is not the feed is
never replaced. It re-serves the files under a random token minted for one panel's install; the panel checks the
manifest's and the image's signatures with its own key, so Home Assistant holds no key and its address is not what the
panel trusts. The offer goes on `dn/update`; the panel answers each step on `up/update` as `<percent> <state>`.
@req OTA-24 @req HA-104
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
import hashlib
from http import HTTPStatus
import json
import logging
import os
from pathlib import Path
import secrets
import time
from typing import TYPE_CHECKING, Any

import aiohttp
from aiohttp import web
from awesomeversion import AwesomeVersion, AwesomeVersionException
from homeassistant.components.http import HomeAssistantView
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.network import NoURLAvailableError

from . import messages
from .camera_feed import base_url
from .const import CONF_FIRMWARE_FEED_OFF, DN_UPDATE, DOMAIN
from .firmware_feed import (
    FEED,
    MANIFEST,
    MAX_IMAGE,
    MAX_MANIFEST,
    FeedError,
    Offer,
    check_image,
    manifest_json,
    offers,
)

if TYPE_CHECKING:
    from .panel import DisplayPanel, PanelData

_LOGGER = logging.getLogger(__name__)

FOLDER_NAME = "lumilang_firmware"  # in the configuration folder: what the feed fetched, or what a person put there
CHECK_EVERY = timedelta(days=1)  # the manifest is under 1 KB
CHECK_FEED = True  # the tests turn the daily check off; they have no network
SIGNAL = f"{DOMAIN}_firmware_changed"  # the manifest changed: update entities and the managed word look again
PATH = f"/api/{DOMAIN}/firmware"
MANAGED = "managed"  # the retained dn/update: HA manages the panel, which asks no store; cleared on removal
TOKEN_SECONDS = 15 * 60  # a link outlives the download and the restart, not the day
INSTALL_SECONDS = 20 * 60  # download, restart and the image keeping itself; its probation deadline is 10 min
# Its words for an image built before one it ran, whatever the versions say (panel_ota.c, the build floor).
OLDER = ("older than the running version", "built before the newest image this panel ran")
# The panel's own words for a step that is still going (lumilang-firmware panel/main/panel_ota.c report()).
GOING = ("checking", "downloading", "updating", "installed - restarting", "handed to the loader - restarting")


@dataclass
class Bundle:
    """The firmware Home Assistant knows: each chip's version, the files it may serve, and live install links."""

    files: dict[str, Path] = field(default_factory=dict)  # the files in the folder, each checked against bundle.json
    offers: dict[str, Offer] = field(default_factory=dict)  # chip → what the manifest offers it
    origin: str | None = None  # where bundle.json says the files came from: the feed, or a person's own address
    notes: str = ""
    problem: str | None = None  # why nothing is offered, or None
    stamp: float | None = None  # bundle.json's mtime when read
    links: dict[str, float] = field(default_factory=dict)  # token → monotonic expiry

    @property
    def versions(self) -> dict[str, str]:
        return {chip: offer.version for chip, offer in self.offers.items()}

    def why_none(self, data: PanelData) -> str | None:
        """Why no image is offered to this panel, in words for a person; None when one is."""
        chip, key, sleeps = image_of(data)
        offer = self.offers.get(chip) if isinstance(chip, str) else None
        if self.problem:
            return self.problem
        if sleeps:
            return "it sleeps between wakes and would miss an offer, so it keeps looking for updates itself"
        if not isinstance(chip, str):
            return "it has not said which chip it runs yet"
        if offer is None:
            return f"there is no firmware for its chip ({chip}) in this release of the feed"
        if not key:
            return "it has not said which signing key it checks yet"
        if offer.digests is not None and key not in offer.digests:
            return "its firmware checks a key that signs no image here (a development build)"
        return None

    def version_for(self, data: PanelData) -> str | None:
        """What the panel would take: its chip's version, when an image here is signed with the key it checks.

        A panel that names no key checks no signature and refuses every offer (OTA-24). One that sleeps between wakes
        would miss an offer, so it is made none and keeps asking the store by itself."""
        if self.why_none(data) is not None:
            return None
        return self.versions[image_of(data)[0]]

    def mint(self) -> str:
        now = time.monotonic()
        self.links = {token: expiry for token, expiry in self.links.items() if expiry > now}
        token = secrets.token_urlsafe(18)
        self.links[token] = now + TOKEN_SECONDS
        return token

    def revoke(self, token: str) -> None:
        self.links.pop(token, None)

    def serves(self, token: str, name: str) -> Path | None:
        expiry = self.links.get(token)
        if expiry is None or expiry <= time.monotonic():
            return None
        return self.files.get(name)


def image_of(data: PanelData) -> tuple[Any, Any, bool]:
    """The panel's chip, the digest of the key its running image checks updates with (health `ota_key`), and whether
    it sleeps between wakes (up/power's `interval_s`)."""
    sleeps = bool((data.power or {}).get("interval_s"))
    return data.announce.get("model"), (data.health or {}).get("ota_key"), sleeps


def folder_of(hass: HomeAssistant) -> Path:
    return Path(hass.config.path(FOLDER_NAME))


def read_bundle(folder: Path) -> Bundle:
    """The bundle in `folder`, its files checked against bundle.json; one that does not match offers nothing."""
    bundle = Bundle()
    pins_path = folder / "bundle.json"
    if not pins_path.is_file():
        bundle.problem = "Home Assistant has not fetched the panel firmware yet"
        return bundle
    try:
        pinned = json.loads(pins_path.read_text("utf-8"))
        pins = pinned["files"]
        bundle.origin = pinned.get("origin")
        for name, pin in pins.items():
            path = folder / name
            if "/" in name or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != pin["sha256"]:
                bundle.problem = f"{name} does not match its pin"
                return bundle
            bundle.files[name] = path
        manifest = manifest_json((folder / MANIFEST).read_bytes())
    except (OSError, ValueError, KeyError, TypeError, AttributeError, FeedError) as err:
        bundle.problem = f"the bundle cannot be read: {err}"
        return bundle
    bundle.offers = offers(manifest)
    bundle.notes = str(manifest.get("notes") or "")
    return bundle


def newer(latest: str, installed: str) -> bool:
    """Whether the panel would take `latest` over `installed`: by base version, a different build of one base too."""
    if latest == installed:
        return False
    try:
        return AwesomeVersion(latest.split("+")[0]) >= AwesomeVersion(installed.split("+")[0])
    except AwesomeVersionException:
        return True


class FirmwareView(HomeAssistantView):
    """GET a bundle file under a live install link: the link is the credential, so no HA login (the panel has none)."""

    url = PATH + "/{token}/{name}"
    name = f"api:{DOMAIN}:firmware"
    requires_auth = False

    def __init__(self, bundle: Bundle) -> None:
        self.bundle = bundle

    async def get(self, _request: web.Request, token: str, name: str) -> web.StreamResponse:
        path = self.bundle.serves(token, name)
        if path is None:
            return web.Response(status=HTTPStatus.NOT_FOUND)
        return web.FileResponse(path, headers={"Cache-Control": "no-store"})


def _stamp(folder: Path) -> float | None:
    try:
        return (folder / "bundle.json").stat().st_mtime
    except OSError:
        return None


async def async_bundle(hass: HomeAssistant, *, reread: bool = False) -> Bundle:
    """The one bundle, its view registered on first use; read again in place when bundle.json changed on disk."""
    data = hass.data.setdefault(DOMAIN, {})
    folder = folder_of(hass)
    async with data.setdefault("firmware_reading", asyncio.Lock()):  # panels start together: one bundle, one view
        stamp = await hass.async_add_executor_job(_stamp, folder)
        bundle: Bundle | None = data.get("firmware")
        if bundle is None or bundle.stamp != stamp or reread:
            fresh = await hass.async_add_executor_job(read_bundle, folder)
            fresh.stamp = stamp
            if fresh.problem and stamp is not None:
                _LOGGER.warning("Panel firmware updates are off: %s", fresh.problem)
            if bundle is None:
                data["firmware"] = bundle = fresh
                hass.http.register_view(FirmwareView(bundle))
                _start_feed(hass)
            else:
                fresh.links = bundle.links
                bundle.__dict__.update(fresh.__dict__)
        return bundle


def _start_feed(hass: HomeAssistant) -> None:
    """Look at the feed now and then once a day, unless a person switched that off (Settings, or the folder's own
    bundle: one whose origin is not the feed is theirs)."""
    if not CHECK_FEED:
        return

    async def tick(_now: Any = None) -> None:
        from .ai import SETTINGS

        if hass.data[SETTINGS].data.get(CONF_FIRMWARE_FEED_OFF):
            return
        try:
            await async_refresh(hass)
        except FeedError as err:
            _LOGGER.warning("Panel firmware: the feed at %s says nothing usable: %s", FEED, err)

    hass.async_create_background_task(tick(), "lumilang firmware feed")
    stop = async_track_time_interval(hass, tick, CHECK_EVERY, cancel_on_shutdown=True)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, lambda _event: stop())


async def _get(hass: HomeAssistant, name: str, limit: int) -> bytes:
    """One file of the feed, never more than `limit` bytes; the words of a failure are a person's to read."""
    try:
        async with asyncio.timeout(120):
            async with async_get_clientsession(hass).get(FEED + name, headers={"Accept-Encoding": "identity"}) as reply:
                if reply.status != HTTPStatus.OK:
                    raise FeedError(f"{FEED}{name} answered {reply.status}")
                data = bytearray()
                async for chunk in reply.content.iter_chunked(64 * 1024):
                    data += chunk
                    if len(data) > limit:
                        raise FeedError(f"{name} is larger than any real one")
                return bytes(data)
    except (aiohttp.ClientError, TimeoutError) as err:
        raise FeedError(f"Home Assistant could not reach {FEED}: {err or 'timed out'}") from err


def _write(folder: Path, files: dict[str, bytes], *, replace_all: bool) -> None:
    """Put `files` in the folder, then bundle.json last, so a half-written bundle never reads as a whole one.

    `replace_all`: a new manifest was fetched, so the images of the old one go; each is fetched again when wanted."""
    folder.mkdir(parents=True, exist_ok=True)
    images = {p.name for p in folder.glob("*.bin")}
    if replace_all:
        for stale in images:
            (folder / stale).unlink()
        images = set()
    keep = images | ({MANIFEST} if (folder / MANIFEST).is_file() else set())
    for name, data in files.items():
        (folder / f"{name}.part").write_bytes(data)
        os.replace(folder / f"{name}.part", folder / name)
    pins = {}
    for name in sorted(keep | set(files)):
        data = (folder / name).read_bytes()
        pins[name] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    manifest = manifest_json((folder / MANIFEST).read_bytes())
    pinned = {"origin": FEED, "version": manifest.get("version"), "files": pins}
    (folder / "bundle.json.part").write_text(json.dumps(pinned, indent=2) + "\n", "utf-8")
    os.replace(folder / "bundle.json.part", folder / "bundle.json")


async def async_refresh(hass: HomeAssistant) -> bool:
    """Fetch the feed's signed manifest and keep it; True when it differs from the one kept.

    A bundle a person filled by hand (its origin is not the feed) is left alone. The old images go with an old
    manifest, since an image of another build under a new manifest's version would be a lie the panel must catch."""
    data = hass.data.setdefault(DOMAIN, {})
    bundle = await async_bundle(hass)
    async with data.setdefault("firmware_writing", asyncio.Lock()):
        if bundle.origin not in (None, FEED):
            return False
        raw = await _get(hass, MANIFEST, MAX_MANIFEST)
        manifest_json(raw)
        folder = folder_of(hass)
        have = bundle.files.get(MANIFEST)
        if have is not None and await hass.async_add_executor_job(have.read_bytes) == raw:
            return False
        await hass.async_add_executor_job(lambda: _write(folder, {MANIFEST: raw}, replace_all=True))
        await async_bundle(hass, reread=True)
        async_dispatcher_send(hass, SIGNAL)
        return True


async def async_fetch_images(hass: HomeAssistant, chip: str) -> Bundle:
    """The files the manifest names for `chip` that are not in the folder yet, fetched; the bundle after."""
    bundle = await async_bundle(hass)
    data = hass.data.setdefault(DOMAIN, {})
    async with data.setdefault("firmware_writing", asyncio.Lock()):
        offer = bundle.offers.get(chip)
        missing = [name for name in (offer.files if offer else ()) if name not in bundle.files]
        if not missing:
            return bundle
        if bundle.origin != FEED:
            raise FeedError(f"{', '.join(missing)} is missing from the folder {folder_of(hass)}")
        fetched = {}
        for name in missing:
            image = await _get(hass, name, MAX_IMAGE)
            check_image(name, image)
            fetched[name] = image
        await hass.async_add_executor_job(lambda: _write(folder_of(hass), fetched, replace_all=False))
    return await async_bundle(hass, reread=True)


class Install:
    """One offer to one panel, until it runs the version, rolls it back, says why not, or the time is up."""

    def __init__(self, panel: DisplayPanel, version: str, progress: Callable[[int | None], None]) -> None:
        self.panel, self.version, self.progress = panel, version, progress
        self.done: asyncio.Future[str | None] = asyncio.get_running_loop().create_future()  # None: running it
        self.restarted = not self.rolled_back()  # a panel names a rollback until its next update: one from before
        # this install is its outcome only once the panel has restarted into the image again

    @callback
    def heard_step(self, payload: str) -> None:
        percent, _, state = payload.partition(" ")
        if self.done.done() or not percent.isdigit():
            return
        if state in GOING:
            self.restarted = self.restarted or state.endswith("restarting")
            self.progress(int(percent))
        elif state == "already up to date":  # it runs the version: done once it has kept it (heard_panel)
            self.heard_panel()
        else:
            self.done.set_result(state)

    def rolled_back(self) -> bool:
        return (self.panel.data.health or {}).get("rolled_back") == self.version

    def running(self) -> bool:
        """The new image runs and has kept itself: until then the panel may still roll it back."""
        health = self.panel.data.health or {}
        return health.get("version") == self.version and not health.get("probation")

    @callback
    def heard_panel(self) -> None:
        if self.done.done():
            return
        if self.running():
            self.done.set_result(None)
        elif self.restarted and self.rolled_back():
            why = (self.panel.data.health or {}).get("rolled_back_why")
            self.done.set_result(f"rolled back: {why}" if why else "rolled back")


async def async_install(hass: HomeAssistant, panel: DisplayPanel, progress: Callable[[int | None], None]) -> None:
    """Offer the bundle's image for this panel's chip and wait for the outcome; raises with the panel's reason."""
    title = panel.config_entry.title
    bundle = await async_bundle(hass)
    version = bundle.version_for(panel.data)
    if version is None:
        raise messages.error("firmware_none", panel=title, why=bundle.why_none(panel.data) or "nothing to install")
    try:  # the entity shows "installing" while the image comes from the feed
        bundle = await async_fetch_images(hass, str(image_of(panel.data)[0]))
    except FeedError as err:
        raise messages.error("firmware_download", panel=title, why=err) from err
    version = bundle.version_for(panel.data)  # the manifest may have changed while the image came
    if version is None:
        raise messages.error("firmware_none", panel=title, why=bundle.why_none(panel.data) or "nothing to install")
    try:
        origin = base_url(hass)
    except NoURLAvailableError as err:
        raise messages.error("firmware_no_url", panel=title) from err
    token = bundle.mint()
    install = Install(panel, version, progress)
    panel.update_steps = install.heard_step
    unlisten = panel.async_add_listener(install.heard_panel)
    try:
        await panel.transport.async_publish(panel.topic(DN_UPDATE), f"{origin}{PATH}/{token}/{MANIFEST}", retain=False)
        async with asyncio.timeout(INSTALL_SECONDS):
            why = await install.done
    except TimeoutError as err:
        raise messages.error("firmware_no_answer", panel=title, version=version) from err
    finally:
        unlisten()
        panel.update_steps = None
        bundle.revoke(token)
        progress(None)
    if why in OLDER:
        await panel.async_refused_firmware(version)
    if why is not None:
        raise messages.error("firmware_refused", panel=title, version=version, why=why)
