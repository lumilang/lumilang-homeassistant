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
from .const import CONF_FIRMWARE_FEED, DN_UPDATE, DOMAIN, FIRMWARE_FEED_BY_DEFAULT
from .firmware_feed import (
    FEED,
    MANIFEST,
    MAX_IMAGE,
    MAX_MANIFEST,
    FeedError,
    Offer,
    check_image,
    file_name,
    manifest_json,
    offers,
)

if TYPE_CHECKING:
    from .panel import DisplayPanel, PanelData

_LOGGER = logging.getLogger(__name__)

FOLDER_NAME = "lumilang_firmware"  # in the configuration folder: what the feed fetched, or what a person put there
CHECK_EVERY = timedelta(days=1)  # the manifest is about 1 KB
CHECK_FEED = True  # the tests turn the daily check off; they have no network
SIGNAL = f"{DOMAIN}_firmware_changed"  # the manifest changed: update entities and the managed word look again
PATH = f"/api/{DOMAIN}/firmware"
DIRECT = "This panel gets its updates directly from lumilang.ai."  # no offer: its images carry no signature entry
MANAGED = "managed"  # the retained dn/update: HA manages the panel, which asks no store; "" gives it back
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
    pins: dict[str, str] = field(default_factory=dict)  # file name → the SHA-256 bundle.json pins
    damaged: bool = False  # a file differs from its pin
    feed_error: str | None = None  # why the last look at the feed failed, None after one that worked
    looked: bool = False  # a look at the feed worked since Home Assistant started (or since the look was switched on)
    damaged_names: list[str] = field(default_factory=list)  # the files that differ from their pin
    links: dict[str, float] = field(default_factory=dict)  # token → monotonic expiry

    @property
    def versions(self) -> dict[str, str]:
        return {chip: offer.version for chip, offer in self.offers.items()}

    def why_none(self, data: PanelData) -> str | None:
        """Why no image is offered to this panel, in words for a person; None when one is."""
        chip, key, sleeps = image_of(data)
        offer = self.offers.get(chip) if isinstance(chip, str) else None
        if self.problem:
            if self.feed_error and not self.offers:
                tried = f"its last try failed: {self.feed_error}; the README says how to fill the folder by hand"
                return f"{self.problem} ({tried})"
            return self.problem
        if sleeps:
            return "it sleeps between wakes and would miss an offer, so it keeps looking for updates itself"
        if not isinstance(chip, str):
            return "it has not said which chip it runs yet"
        if offer is None:
            return f"there is no firmware for its chip ({chip}) in this release of the feed"
        if offer.digests is None:  # the feed names no signed image for this chip: a panel refuses every offer then
            return DIRECT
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

    def word(self, data: PanelData, feed_on: bool) -> str | None:
        """The retained word for this panel's dn/update: MANAGED while Home Assistant really can offer its chip an
        update, "" (its own store again) in every other case, None while it cannot be said yet.

        A bundle the feed filled is a promise only while the daily look is on and its last look worked: a switched-off
        look, a feed that cannot be reached and a list read in an earlier run keep no panel from its own store. One a
        person filled by hand needs no feed."""
        if self.version_for(data) is None:
            return ""
        if self.origin == FEED:
            if not feed_on or self.feed_error:
                return ""
            if not self.looked:
                return None
        return MANAGED

    def busy(self) -> bool:
        """A panel holds a live link: the files it may be downloading must stay where they are."""
        now = time.monotonic()
        return any(expiry > now for expiry in self.links.values())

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
    if not pins_path.is_file():  # an empty folder is the feed's to fill; a person's files in it are never touched
        bundle.problem = "Home Assistant has not fetched the panel firmware yet"
        bundle.origin = FEED
        return bundle
    try:
        pinned = json.loads(pins_path.read_text("utf-8"))
        pins = pinned["files"]
        bundle.origin = pinned.get("origin")
        for name, pin in pins.items():
            path = folder / name
            if "/" in name or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != pin["sha256"]:
                bundle.damaged_names.append(name)
                continue
            bundle.files[name] = path
            bundle.pins[name] = pin["sha256"]
        if bundle.damaged_names:
            bundle.problem = f"{bundle.damaged_names[0]} does not match its pin"
            bundle.damaged = True
            bundle.files.clear()
            bundle.pins.clear()
            return bundle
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
            if fresh.damaged and fresh.origin == FEED and not (bundle and bundle.busy()):
                # what the feed fetched is fetched again, not offered as it is; never a file a panel may be downloading
                _LOGGER.warning("Panel firmware: %s; dropping that file to fetch it again", fresh.problem)
                await hass.async_add_executor_job(_drop_files, folder, fresh.damaged_names)
                fresh = await hass.async_add_executor_job(read_bundle, folder)
            fresh.stamp = await hass.async_add_executor_job(_stamp, folder)
            if fresh.problem and stamp is not None:
                _LOGGER.warning("Panel firmware updates are off: %s", fresh.problem)
            if bundle is None:
                data["firmware"] = bundle = fresh
                hass.http.register_view(FirmwareView(bundle))
                _start_feed(hass)
            else:
                fresh.links, fresh.feed_error, fresh.looked = bundle.links, bundle.feed_error, bundle.looked
                bundle.__dict__.update(fresh.__dict__)
        return bundle


def feed_on(hass: HomeAssistant) -> bool:
    """Whether the daily look at the feed is on: a person's choice in Settings, else FIRMWARE_FEED_BY_DEFAULT."""
    from .ai import SETTINGS

    settings = hass.data.get(SETTINGS)
    choice = settings.data.get(CONF_FIRMWARE_FEED) if settings is not None else None
    return (choice or ("on" if FIRMWARE_FEED_BY_DEFAULT else "off")) == "on"


async def async_feed_choice_changed(hass: HomeAssistant) -> None:
    """The daily look was switched on or off: every panel hears at once whether it is managed again, and a look that
    was off has a list gone stale, so it is looked at again before any panel is told it is managed."""
    bundle: Bundle | None = hass.data.get(DOMAIN, {}).get("firmware")
    if bundle is None:
        return
    if feed_on(hass):
        bundle.looked = False
        if CHECK_FEED:
            hass.async_create_background_task(_look_logged(hass), "lumilang firmware feed")
    async_dispatcher_send(hass, SIGNAL)


async def _look_logged(hass: HomeAssistant) -> None:
    try:
        await async_refresh(hass)
    except FeedError as err:
        _LOGGER.warning("Panel firmware: the feed at %s says nothing usable: %s", FEED, err)


def _start_feed(hass: HomeAssistant) -> None:
    """Look at the feed now and then once a day, unless a person switched that off (Settings, or the folder's own
    bundle: one whose origin is not the feed is theirs)."""
    if not CHECK_FEED:
        return

    async def tick(_now: Any = None) -> None:
        from .ai import SETTINGS

        if hass.data.get(SETTINGS) is None or not feed_on(hass):
            return
        await _look_logged(hass)

    hass.async_create_background_task(tick(), "lumilang firmware feed")
    stop = async_track_time_interval(hass, tick, CHECK_EVERY, cancel_on_shutdown=True)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, lambda _event: stop())


async def _get(hass: HomeAssistant, name: str, limit: int) -> bytes:
    """One file of the feed, never more than `limit` bytes; the words of a failure are a person's to read."""
    try:
        async with asyncio.timeout(120):
            async with async_get_clientsession(hass).get(
                FEED + name, headers={"Accept-Encoding": "identity"}, allow_redirects=False
            ) as reply:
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


def _drop_files(folder: Path, names: list[str] | set[str]) -> None:
    """Forget these fetched files, and pin the rest, so the next press fetches them again; nothing else goes.

    A manifest that is itself damaged goes too, and with it bundle.json: the next look at the feed fetches it again."""
    plain = {n for n in names if n == MANIFEST or file_name(n)}
    manifest = folder / MANIFEST
    try:
        manifest_json(manifest.read_bytes())
        pinned = json.loads((folder / "bundle.json").read_text("utf-8"))
        if len(plain) < len(set(names)) or MANIFEST in plain:
            raise ValueError("the manifest or the bundle is not as Home Assistant wrote it")
        if pinned["files"][MANIFEST]["sha256"] != hashlib.sha256(manifest.read_bytes()).hexdigest():
            raise ValueError("the manifest differs from its pin")
    except (OSError, ValueError, KeyError, TypeError, FeedError):
        for name in (plain - {MANIFEST}) | _pinned_images(folder):
            (folder / name).unlink(missing_ok=True)
        manifest.unlink(missing_ok=True)
        (folder / "bundle.json").unlink(missing_ok=True)
        return
    _write(folder, {}, replace_all=False, drop=plain)


def _put(folder: Path, name: str, data: bytes) -> None:
    """A file in the folder, whole or not at all."""
    part = folder / f"{name}.part"
    try:
        part.write_bytes(data)
        os.replace(part, folder / name)
    finally:
        part.unlink(missing_ok=True)


def _pinned_images(folder: Path) -> set[str]:
    """The images bundle.json pins and the folder holds: what Home Assistant fetched. Any other file is a person's."""
    try:
        pinned = json.loads((folder / "bundle.json").read_text("utf-8"))["files"]
        return {n for n in pinned if file_name(n) and (folder / n).is_file()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set()


def _write(
    folder: Path, files: dict[str, bytes], *, replace_all: bool, drop: set[str] | frozenset[str] = frozenset()
) -> None:
    """Put `files` in the folder, then bundle.json last, so a half-written bundle never reads as a whole one.

    `replace_all`: a new manifest was fetched, so the images of the old one go; each is fetched again when wanted.
    `drop`: these fetched files go. Only what bundle.json pins is deleted; the rest of the folder is a person's."""
    folder.mkdir(parents=True, exist_ok=True)
    images = _pinned_images(folder)
    for stale in images if replace_all else images & set(drop):
        (folder / stale).unlink()
    images = set() if replace_all else images - set(drop)
    keep = images | ({MANIFEST} if (folder / MANIFEST).is_file() else set())
    for name, data in files.items():
        _put(folder, name, data)
    pins = {}
    for name in sorted(keep | set(files)):
        data = (folder / name).read_bytes()
        pins[name] = {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}
    manifest = manifest_json((folder / MANIFEST).read_bytes())
    pinned = {"origin": FEED, "version": manifest.get("version"), "files": pins}
    (folder / "bundle.json.part").write_text(json.dumps(pinned, indent=2) + "\n", "utf-8")
    os.replace(folder / "bundle.json.part", folder / "bundle.json")


async def _store(hass: HomeAssistant, files: dict[str, bytes], *, replace_all: bool) -> None:
    """`_write` off the loop; a disk that refuses is said in words, since only a FeedError reaches a person."""
    folder = folder_of(hass)
    try:
        await hass.async_add_executor_job(lambda: _write(folder, files, replace_all=replace_all))
    except OSError as err:
        raise FeedError(f"Home Assistant could not write {folder}: {err}") from err


async def _look(hass: HomeAssistant, bundle: Bundle) -> bool:
    """Fetch the feed's manifest and keep it; True when it differs from the one kept. Holds `firmware_writing`.

    A bundle a person filled by hand (its origin is not the feed) is left alone, and so is one a panel may be
    downloading from: the old images go with an old manifest, and a link's file must not vanish under it. An image of
    another build under a new manifest's version would be a lie the panel must catch."""
    if bundle.origin != FEED or bundle.busy():
        return False
    raw = await _get(hass, MANIFEST, MAX_MANIFEST)
    manifest_json(raw)
    bundle.looked = True
    have = bundle.files.get(MANIFEST)
    if have is not None and await hass.async_add_executor_job(have.read_bytes) == raw:
        return False
    await _store(hass, {MANIFEST: raw}, replace_all=True)
    await async_bundle(hass, reread=True)
    async_dispatcher_send(hass, SIGNAL)
    return True


async def async_refresh(hass: HomeAssistant) -> bool:
    """Look at the feed (`_look`); a failure is kept on the bundle, to say why a panel has no offer. Whether the look
    worked or not, a change in what Home Assistant can promise is said to every panel."""
    data = hass.data.setdefault(DOMAIN, {})
    bundle = await async_bundle(hass)
    async with data.setdefault("firmware_writing", asyncio.Lock()):
        before = (bundle.looked, bundle.feed_error)
        try:
            changed = await _look(hass, bundle)
        except FeedError as err:
            bundle.feed_error = str(err)
            if before != (bundle.looked, bundle.feed_error):
                async_dispatcher_send(hass, SIGNAL)
            raise
        bundle.feed_error = None
        if not changed and before != (bundle.looked, None):
            async_dispatcher_send(hass, SIGNAL)
        return changed


async def async_fetch_images(hass: HomeAssistant, chip: str) -> Bundle:
    """The files the manifest names for `chip` that are not in the folder yet, fetched; the bundle after."""
    data = hass.data.setdefault(DOMAIN, {})
    async with data.setdefault("firmware_writing", asyncio.Lock()):
        return await _fetch_locked(hass, chip)


async def async_prepare(hass: HomeAssistant, chip: str) -> tuple[Bundle, str]:
    """`async_fetch_images`, and the install link minted before the lock is let go: no look at the feed and no other
    press may replace the image between its fetch and the panel's download."""
    data = hass.data.setdefault(DOMAIN, {})
    async with data.setdefault("firmware_writing", asyncio.Lock()):
        bundle = await _fetch_locked(hass, chip)
        return bundle, bundle.mint()


def _read(path: Path | None) -> bytes:
    return path.read_bytes() if path is not None else b""


async def _fetch_locked(hass: HomeAssistant, chip: str) -> Bundle:
    """The files for `chip`, fetched where they are not in the folder; holds `firmware_writing`.

    The manifest is read again first, so a release published since the last daily look is offered whole, not as its
    new image under the old manifest; an image whose bytes differ from its pin is fetched again."""
    bundle = await async_bundle(hass)
    if bundle.origin == FEED:
        try:
            await _look(hass, bundle)
        except FeedError as err:
            _LOGGER.warning("Panel firmware: the feed at %s says nothing usable: %s", FEED, err)
    folder = folder_of(hass)
    offer = bundle.offers.get(chip)
    wanted = list(offer.files) if offer else []
    bad, foreign = await hass.async_add_executor_job(_inspect, folder, bundle.pins, wanted)
    missing = [name for name in wanted if name not in bundle.files or name in bad]
    if not missing:
        return bundle
    if bundle.origin != FEED:
        raise FeedError(f"{', '.join(missing)} is missing from the folder {folder}")
    if foreign:
        raise FeedError(
            f"{', '.join(sorted(foreign))} is in the folder {folder} but is not a file Home Assistant "
            "fetched; move it away or give it another name, and press again"
        )
    manifest = await hass.async_add_executor_job(_read, bundle.files.get(MANIFEST))
    for name in missing:
        image = await _get(hass, name, MAX_IMAGE)
        check_image(name, image)
        await _store(hass, {name: image}, replace_all=False)
    if manifest and (raw := await _get(hass, MANIFEST, MAX_MANIFEST)) != manifest:  # a release came meanwhile
        manifest_json(raw)
        if not bundle.busy():
            await _store(hass, {MANIFEST: raw}, replace_all=True)
            await async_bundle(hass, reread=True)
            async_dispatcher_send(hass, SIGNAL)
        raise FeedError("a new release was published while the image came; press install again")
    return await async_bundle(hass, reread=True)


def _inspect(folder: Path, pins: dict[str, str], names: list[str]) -> tuple[set[str], set[str]]:
    """Among `names`: the files whose bytes are not the ones bundle.json pins now (damaged since they were read), and
    the files that exist without a pin (a person's: never overwritten)."""
    bad, foreign = set(), set()
    for name in names:
        try:
            if name in pins:
                if hashlib.sha256((folder / name).read_bytes()).hexdigest() != pins[name]:
                    bad.add(name)
            elif (folder / name).exists():
                foreign.add(name)
        except OSError:
            bad.add(name)
    return bad, foreign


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
    chip = str(image_of(panel.data)[0])
    bundle = await async_bundle(hass)
    version = bundle.version_for(panel.data)
    if version is None:
        raise messages.error("firmware_none", panel=title, why=bundle.why_none(panel.data) or "nothing to install")
    try:  # the entity shows "installing" while the image comes from the feed
        bundle, token = await async_prepare(hass, chip)
    except FeedError as err:
        raise messages.error("firmware_download", panel=title, why=err) from err
    version = bundle.version_for(panel.data)  # the manifest may have changed while the image came
    if version is None:
        bundle.revoke(token)
        raise messages.error("firmware_none", panel=title, why=bundle.why_none(panel.data) or "nothing to install")
    try:
        origin = base_url(hass)
    except NoURLAvailableError as err:
        bundle.revoke(token)
        raise messages.error("firmware_no_url", panel=title) from err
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
    if (
        why is not None and "damaged" in why and bundle.origin == FEED
    ):  # the stored image is not the one it was signed as
        why = f"{why} ({await _drop_chip(hass, chip)})"
    if why is not None:
        raise messages.error("firmware_refused", panel=panel.config_entry.title, version=version, why=why)


async def _drop_chip(hass: HomeAssistant, chip: str) -> str:
    """Forget this chip's fetched files so the next press fetches them again; no other chip's file, nothing while a
    panel may be downloading, and only under the writing lock. Says what it did, in words for a person."""
    data = hass.data.setdefault(DOMAIN, {})
    async with data.setdefault("firmware_writing", asyncio.Lock()):
        bundle = await async_bundle(hass)
        if bundle.busy():
            return "another panel is downloading from Home Assistant, so it keeps its copy for now"
        offer = bundle.offers.get(chip)
        await hass.async_add_executor_job(_drop_files, folder_of(hass), list(offer.files) if offer else [])
        await async_bundle(hass, reread=True)
    async_dispatcher_send(hass, SIGNAL)
    return "Home Assistant dropped its copy and fetches the image again at the next press"
