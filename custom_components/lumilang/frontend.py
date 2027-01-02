"""The browser panel: a sidebar page and a dashboard card, running the panel renderer this integration ships.

vendor/virtual-panel.tgz is lumilang-firmware's virtual-panel bundle, built from deps/lumilang.json's commit
(scripts/lumilang_build.sh; CI's renderer-pin job checks it is that build). It is checked against VIRTUAL_SHA256 and
its own bundle.json, unpacked once under HA's `.storage` and served by hass.http: no network, so an offline HA draws.
"""

from __future__ import annotations

import asyncio
import gzip
import hashlib
import io
import json
import logging
from pathlib import Path
import re
import shutil
import tarfile
from typing import Any

from homeassistant.components import frontend, panel_custom, websocket_api
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import display as displays, messages
from .config_flow import SIDEBAR
from .const import CONF_ASK_SIZE, CONF_DISPLAY, CONF_TRANSPORT, DOMAIN, PAGE_BUILT, TRANSPORT_VIRTUAL, WS_BUNDLE
from .messages import send_translated
from .virtual import BUS

_LOGGER = logging.getLogger(__name__)

VIRTUAL_FW = "0.1.3+a9f9cc8e.03d90d5"  # the shipped bundle.json names it (vp_pin_check.py)
VIRTUAL_SHA256 = "f0feec547700f73fcd6ba1f31f71f257e1aabc1545f939027d48895268c26524"
TGZ = Path(__file__).parent / "vendor" / "virtual-panel.tgz"
FW = re.compile(r"[0-9A-Za-z][0-9A-Za-z.+-]{0,30}")  # mkwebsim.py's, never "." or "..": a board's fw names a folder
FILES = ("render.wasm", "wasi.js", "contexts.js", "pictures.js", "panel.js", "bundle.json", "LICENSES")
# The GPU drawing modes (display-fleet WEB-109): a bundle carries all of them or none; its glass then offers a switch.
GPU_FILES = (
    "render.list.wasm",
    "draw_mode.js",
    "frame_list_painter.js",
    "frame_list.vert.glsl",
    "frame_list.frag.glsl",
)
MAX_UNPACKED = 32 << 20
# Kept gzipped beside the file too: aiohttp's FileResponse serves `<name>.gz` to a browser that takes gzip, so the
# editor's glass downloads about 395 kB of render.wasm instead of 1.1 MB.
GZIPPED = ("render.wasm", "render.list.wasm")
STATIC = f"/{DOMAIN}_static"
HERE = Path(__file__).parent / "frontend"
ABOUT: HassKey[dict[str, Any]] = HassKey(f"{DOMAIN}_about")


def _read_about() -> dict[str, Any]:
    """This copy's version, and the commit and ref scripts/install_into_config.sh wrote into .installed-from."""
    version = json.loads((HERE.parent / "manifest.json").read_text())["version"]
    try:
        sha, ref, *_ = [*(HERE.parent / ".installed-from").read_text().split(), None, None]
    except OSError:
        sha = ref = None
    return {"version": version, "sha": sha, "ref": ref}


def _card_files() -> bytes:
    """What every page loads for the card, and what those files load by the same `?v=`."""
    return b"".join(
        (HERE / name).read_bytes()
        for name in (
            "lumilang.js",
            "card.js",
            "card-editor.js",
            "picture_links.js",
            "photos.js",
            "talk.js",
            "text.json",
        )
    )


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/about"})
@callback
def ws_about(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], hass.data[ABOUT])


PAGE_ISSUE = "page_not_built"
RELEASES_URL = "https://github.com/lumilang/lumilang-homeassistant/releases"  # hassfest: no URL in a translation
BUNDLES: HassKey[Bundles] = HassKey(f"{DOMAIN}_bundles")


class BundleError(HomeAssistantError):
    """A shipped renderer that is missing or not the bytes it is pinned to."""


def _sha(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def _precompress(folder: Path) -> None:
    """GZIPPED's `.gz` beside each in `folder`, where missing (a folder unpacked by an older copy included)."""
    for name in GZIPPED:
        out = folder / f"{name}.gz"
        if out.is_file() or not (folder / name).is_file():
            continue
        part = out.with_name(out.name + ".part")
        part.write_bytes(gzip.compress((folder / name).read_bytes(), compresslevel=9, mtime=0))
        part.replace(out)


def _unpack(blob: bytes, fw: str, folder: Path) -> None:
    """Exactly FILES, or FILES and GPU_FILES, each matching bundle.json, into `folder`, which appears whole or not."""
    try:
        with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
            members = tar.getmembers()
            names = sorted(m.name for m in members)
            if names not in (sorted(FILES), sorted(FILES + GPU_FILES)) or not all(m.isfile() for m in members):
                raise BundleError(
                    f"virtual panel {fw}: the tarball does not hold exactly {', '.join(FILES)}, "
                    f"with or without {', '.join(GPU_FILES)}"
                )
            if sum(m.size for m in members) > MAX_UNPACKED:
                raise BundleError(f"virtual panel {fw}: larger than {MAX_UNPACKED} bytes unpacked")
            files = {m.name: tar.extractfile(m).read() for m in members}  # type: ignore[union-attr]
    except (tarfile.TarError, OSError, EOFError) as err:
        raise BundleError(f"virtual panel {fw}: {err}") from err
    try:
        meta = json.loads(files["bundle.json"])
        named = [name for name in files if name != "bundle.json"]
        ok = meta["fw"] == fw and all(_sha(files[name]) == meta["files"][name]["sha256"] for name in named)
    except (ValueError, KeyError, TypeError):
        ok = False
    if not ok:
        raise BundleError(f"virtual panel {fw}: a file differs from its bundle.json")
    part = folder.with_name(folder.name + ".part")
    shutil.rmtree(part, ignore_errors=True)
    part.mkdir(parents=True)
    for name, data in files.items():
        (part / name).write_bytes(data)
    _precompress(part)
    part.rename(folder)


class Bundles:
    """The shipped renderer, unpacked on first use and served from then on."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.root = Path(hass.config.path(".storage", f"{DOMAIN}_virtual_panel"))
        self._url: str | None = None
        self.has_drawing_modes = False  # the shipped bundle carries GPU_FILES (after async_url)
        self.has_2x = False  # the shipped bundle carries the optional render-2x.wasm (after async_url); today none does
        self._lock = asyncio.Lock()

    def _unpack_shipped(self, folder: Path) -> None:
        try:
            blob = TGZ.read_bytes()
        except OSError as err:
            raise BundleError(f"virtual panel {VIRTUAL_FW}: {err}") from err
        if _sha(blob) != VIRTUAL_SHA256:
            raise BundleError(f"virtual panel {VIRTUAL_FW}: {TGZ.name}'s sha256 is not the pinned one")
        _unpack(blob, VIRTUAL_FW, folder)

    async def async_url(self) -> str:
        """Where the browser finds the renderer's panel.js, wasi.js and render.wasm."""
        async with self._lock:
            if self._url is None:
                slug = VIRTUAL_FW.replace("+", "_")  # FW has no "_", so this is one-to-one
                folder = self.root / slug
                if not await self.hass.async_add_executor_job(folder.is_dir):
                    await self.hass.async_add_executor_job(self._unpack_shipped, folder)
                else:
                    await self.hass.async_add_executor_job(_precompress, folder)
                url = f"{STATIC}/virtual-panel/{slug}"
                await self.hass.http.async_register_static_paths([StaticPathConfig(url, str(folder), True)])
                self.has_drawing_modes = await self.hass.async_add_executor_job((folder / GPU_FILES[0]).is_file)
                self.has_2x = await self.hass.async_add_executor_job((folder / "render-2x.wasm").is_file)
                self._url = url + "/"
        return self._url


def _board_fw(hass: HomeAssistant, panel_id: str) -> str | None:
    """The firmware a configured board reports, if any."""
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, panel_id)
    if entry is None or entry.state is not ConfigEntryState.LOADED or entry.data[CONF_TRANSPORT] == TRANSPORT_VIRTUAL:
        return None
    data = entry.runtime_data.data
    fw = (data.health or {}).get("version") or data.announce.get("fw")
    return fw if isinstance(fw, str) and FW.fullmatch(fw) else None


@websocket_api.websocket_command(
    {vol.Required("type"): WS_BUNDLE, vol.Required("panel_id"): vol.All(str, vol.Length(min=1, max=64))}
)
@websocket_api.async_response
async def ws_bundle(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The renderer for panel `panel_id` and its glass. A user who is not an admin gets only a virtual panel's that is
    or may become theirs (virtual.py)."""
    if key := hass.data[BUS].refusal(hass, connection, msg["panel_id"]):
        messages.send_error(connection, msg["id"], websocket_api.ERR_UNAUTHORIZED, key, panel_id=msg["panel_id"])
        return
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, msg["panel_id"])
    if entry is None:
        messages.send_error(connection, msg["id"], "not_added", "panel_not_added", panel_id=msg["panel_id"])
        return
    if entry.state is not ConfigEntryState.LOADED:
        why = entry.reason or entry.state.value
        messages.send_error(
            connection, msg["id"], "not_loaded", "panel_not_loaded", panel_id=msg["panel_id"], reason=why
        )
        return
    board, fw = _board_fw(hass, msg["panel_id"]), VIRTUAL_FW
    try:
        url = await hass.data[BUNDLES].async_url()
    except BundleError as err:
        send_translated(connection, msg["id"], websocket_api.ERR_HOME_ASSISTANT_ERROR, err)
        return
    panel = entry.runtime_data
    device = dr.async_get(hass).async_get(panel.device_id) if panel.device_id else None
    kept = entry.options.get(CONF_DISPLAY) if entry.data.get(CONF_TRANSPORT) == TRANSPORT_VIRTUAL else None
    connection.send_result(
        msg["id"],
        {
            # A browser panel's stored size (HA-154), as stored (not turned); None: it follows its window.
            "size": displays.resolve({}, kept).as_dict() if kept else None,
            "turns": bool(isinstance(kept, dict) and kept.get("turns")),
            "ask_size": bool(entry.data.get(CONF_ASK_SIZE)),
            "url": url,
            "drawing_modes": hass.data[BUNDLES].has_drawing_modes,  # the page asks for no file the bundle lacks
            "fw": fw,
            "board_fw": board if board and board != fw else None,  # the live view says it isn't the board's own
            "display": entry.runtime_data.display.as_dict(),
            "name": (device and (device.name_by_user or device.name)) or entry.title,  # the live view's title
            "device_id": panel.device_id,  # and its device page
        },
    )


def _read_page() -> bytes | None:
    """displays.js, or None where it was never built (a folder copied from git)."""
    try:
        return (HERE / "displays.js").read_bytes()
    except FileNotFoundError:
        return None


async def async_setup(hass: HomeAssistant) -> None:
    """The Displays page at SIDEBAR, the card on every dashboard, and the command they ask for a renderer with.

    displays.js (built from frontend/ by `npm run build`, not committed: the release zip carries it, a checkout builds
    it with scripts/build_frontend.sh) is the Displays home and screen editor; it still opens a
    virtual panel full-page at `?panel=` and mirrors a board at `?mirror=`, both drawn by lumilang.js, which
    every page loads for the card.
    """
    hass.data[BUNDLES] = Bundles(hass)
    hass.data[ABOUT] = await hass.async_add_executor_job(_read_about)
    websocket_api.async_register_command(hass, ws_about)
    card = await hass.async_add_executor_job(_card_files)  # one version for all: each is served cached for a month
    page = await hass.async_add_executor_job(_read_page)
    hass.data[PAGE_BUILT] = page is not None
    if page is None:
        ir.async_create_issue(
            hass,
            DOMAIN,
            PAGE_ISSUE,
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key=PAGE_ISSUE,
            translation_placeholders={"releases_url": RELEASES_URL},
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, PAGE_ISSUE)
    await hass.http.async_register_static_paths([StaticPathConfig(f"{STATIC}/frontend", str(HERE), True)])
    websocket_api.async_register_command(hass, ws_bundle)
    if "frontend" not in hass.config.components:  # a test HA without hass_frontend
        return
    card_url = f"{STATIC}/frontend/lumilang.js?v={_sha(card)[:12]}"
    frontend.add_extra_js_url(hass, card_url)
    if page is None:
        _LOGGER.error(
            "The Displays page is not built: this folder came from git, which holds no displays.js. "
            "Install the release zip, or run scripts/build_frontend.sh in a checkout"
        )
        return
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=SIDEBAR.lstrip("/"),
        webcomponent_name="lumilang-displays",
        module_url=f"{STATIC}/frontend/displays.js?v={_sha(page)[:12]}",
        sidebar_title="Displays",
        sidebar_icon="lumilang:logo",  # lumilang.js registers the set; brand/ holds the integration's icon @req HA-118
        config={"card": card_url},  # for a tab opened before the integration was there @req HA-300
        require_admin=False,  # a kiosk's non-admin user opens its virtual panel here; designing needs an admin
    )
