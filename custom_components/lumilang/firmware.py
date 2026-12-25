"""Panel firmware the integration ships, offered to each panel through Home Assistant (lumilang-interfaces OTA-24).

The bundle is a store channel's signed `firmware.json` and the images it names, byte for byte, in `firmware/` beside
this file, with `bundle.json` pinning each file's SHA-256 (scripts/firmware_pin.py). Home Assistant re-serves them
under a random token minted for one panel's install; the panel checks the manifest's and the image's signatures with
its own key, so Home Assistant holds no key and its address is not what the panel trusts. The offer goes on
`dn/update`; the panel answers each step on `up/update` as `<percent> <state>`.
@req OTA-24 @req HA-104
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
import hashlib
from http import HTTPStatus
import json
import logging
from pathlib import Path
import secrets
import time
from typing import TYPE_CHECKING, Any

from aiohttp import web
from awesomeversion import AwesomeVersion, AwesomeVersionException
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.network import NoURLAvailableError

from . import messages
from .camera_feed import base_url
from .const import DN_UPDATE, DOMAIN

if TYPE_CHECKING:
    from .panel import DisplayPanel, PanelData

_LOGGER = logging.getLogger(__name__)

FOLDER = Path(__file__).parent / "firmware"
MANIFEST = "firmware.json"
SIGNATURE_LINE = "\nsig "  # where the manifest's JSON ends and its signature starts (lumilang-firmware mksite.py)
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
    """The firmware in the integration: each chip's version, the files it may serve, and live install links."""

    files: dict[str, Path] = field(default_factory=dict)
    versions: dict[str, str] = field(default_factory=dict)  # chip → the version the manifest offers it
    keys: dict[str, set[str]] = field(default_factory=dict)  # chip → the signing keys its rows name; absent: no rows
    notes: str = ""
    problem: str | None = None  # why nothing is offered, or None
    stamp: float | None = None  # bundle.json's mtime when read
    links: dict[str, float] = field(default_factory=dict)  # token → monotonic expiry

    def version_for(self, data: PanelData) -> str | None:
        """What the panel would take: its chip's version, when an image here is signed with the key it checks.

        A panel that names no key checks no signature and refuses every offer (OTA-24). One that sleeps between wakes
        would miss an offer, so it is made none and keeps asking the store by itself."""
        chip, key, sleeps = image_of(data)
        if sleeps or not isinstance(chip, str) or not key or key not in self.keys.get(chip, {key}):
            return None
        return self.versions.get(chip)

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


def read_bundle(folder: Path = FOLDER) -> Bundle:
    """The bundle in `folder`, its files checked against bundle.json; one that does not match offers nothing."""
    bundle = Bundle()
    pins_path = folder / "bundle.json"
    if not pins_path.is_file():
        bundle.problem = "this copy of the integration carries no panel firmware"
        return bundle
    try:
        pins = json.loads(pins_path.read_text("utf-8"))["files"]
        for name, pin in pins.items():
            path = folder / name
            if "/" in name or not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != pin["sha256"]:
                bundle.problem = f"{name} does not match its pin"
                return bundle
            bundle.files[name] = path
        manifest = json.loads((folder / MANIFEST).read_text("utf-8").partition(SIGNATURE_LINE)[0])
    except (OSError, ValueError, KeyError, TypeError) as err:
        bundle.problem = f"the bundle cannot be read: {err}"
        return bundle
    offers = {manifest.get("target"): manifest, **(manifest.get("chips") or {})}
    for chip, offer in offers.items():
        rows = offer.get("images") or []
        if (
            not isinstance(chip, str)
            or not isinstance(offer.get("version"), str)
            or offer.get("url") not in bundle.files
        ):
            continue
        bundle.versions[chip] = offer["version"]
        if rows:  # the panel then takes the row of its own key, never `url` (lumilang-firmware store_pick_url)
            bundle.keys[chip] = {row.get("digest") for row in rows if row.get("url") in bundle.files}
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


async def async_bundle(hass: HomeAssistant) -> Bundle:
    """The one bundle, its view registered on first use; read again in place when bundle.json changed on disk."""
    data = hass.data.setdefault(DOMAIN, {})
    async with data.setdefault("firmware_reading", asyncio.Lock()):  # panels start together: one bundle, one view
        stamp = await hass.async_add_executor_job(_stamp, FOLDER)
        bundle: Bundle | None = data.get("firmware")
        if bundle is None or bundle.stamp != stamp:
            fresh = await hass.async_add_executor_job(read_bundle, FOLDER)
            fresh.stamp = stamp
            if fresh.problem and stamp is not None:
                _LOGGER.warning("Panel firmware updates are off: %s", fresh.problem)
            if bundle is None:
                data["firmware"] = bundle = fresh
                hass.http.register_view(FirmwareView(bundle))
            else:
                fresh.links = bundle.links
                bundle.__dict__.update(fresh.__dict__)
        return bundle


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
        why = bundle.problem or "no image for its chip and signing key"
        raise messages.error("firmware_none", panel=title, why=why)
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
