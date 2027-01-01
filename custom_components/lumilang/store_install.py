"""A store design shown on a panel (HA-76): its checked bytes written as a screen file pair, pinned to the version.

Only what store.py fetched, size-capped, hash-checked and parsed is written; the screen then goes through the same
`async_show_file` as a hand-made file, so HA-33's checks and the Repairs apply as they do there.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import logging
import os
from pathlib import Path
import re
import secrets
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util.yaml import dump, parse_yaml
import voluptuous as vol

from . import display as displays, document as documents, picture_sources
from .assist_history import HISTORY
from .bindings import numeric_keys
from .const import DOMAIN
from .designs import DESIGNS, board_ref
from .files import DOC_SUFFIXES, FILE_BROKEN, FILES, SCREENS_DIR, SIDECAR, SIDECAR_SCHEMA
from .health import HEALTH
from .lineage import async_shares, spec_hash
from .lumilang import LumiLangError
from .share_source import async_opened, filled
from .spec import SpecError
from .store import _UUID, StoreError, _store
from .store_browse import MAPPING, async_ports, clean, fetch_pinned, forget_updates
from .store_client import async_use
from .store_ports import check, port_snapshot, sidecar_bindings, unmapped_state
from .websocket import _loaded, async_panels_changed
from .write_out import async_readable

_LOGGER = logging.getLogger(__name__)

NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
_DOC = ".lumi.json"


class InstallError(Exception):
    """Why nothing was installed: a StoreError code, or no_store, no_panel, bad_name, name_taken, mapping_invalid,
    not_store (the file is no store install)."""

    def __init__(self, code: str, findings: list[dict[str, Any]] | None = None) -> None:
        super().__init__(code)
        self.code, self.findings = code, findings or []


def slug(text: str, item: str) -> str:
    """A file stem from a title or a typed name: a-z, 0-9 and single hyphens; the item's id when nothing is left."""
    stem = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48].strip("-")
    return stem if NAME.match(stem) else f"store-{item[:8]}"


def _taken(folder: Path, name: str, item: str) -> bool:
    """Whether a file of this stem exists that this item did not write: any other kind, or a pin to another item."""
    stems = [folder / f"{name}{s}" for s in (*DOC_SUFFIXES, SIDECAR, ".yaml")]
    if not any(p.exists() for p in stems):
        return False
    if any(p.exists() for p in (folder / f"{name}.lumi.xml", folder / f"{name}.yaml")):
        return True
    try:
        side = parse_yaml((folder / f"{name}{SIDECAR}").read_text(encoding="utf-8"))
        return ((side or {}).get("store") or {}).get("item") != item
    except (OSError, HomeAssistantError, AttributeError, TypeError):
        return True


def _write(folder: Path, name: str, item: str, doc: bytes, sidecar: str) -> bool:
    """Both files written beside their final names and renamed over them; True when this item's pair was replaced."""
    folder.mkdir(parents=True, exist_ok=True)
    if _taken(folder, name, item):
        raise InstallError("name_taken")
    replaced = (folder / f"{name}{_DOC}").exists()
    parts = ((f"{name}{SIDECAR}", sidecar.encode()), (f"{name}{_DOC}", doc))
    try:
        for final, data in parts:
            (folder / f".{final}.tmp").write_bytes(data)
        for final, _ in parts:  # the sidecar first: a document is never seen with the pin of the one before
            os.replace(folder / f".{final}.tmp", folder / final)
    finally:
        for final, _ in parts:
            (folder / f".{final}.tmp").unlink(missing_ok=True)
    return replaced


async def _async_design(
    hass: HomeAssistant,
    panel: Any,
    name: str,
    file: dict[str, Any],
    ports: list[dict[str, Any]],
    mapping: dict[str, str],
    got: Any,
    version: str,
) -> dict[str, Any]:
    """A shared tile design becomes a design of this home, with the chosen entities in it, shown on the panel where
    one is named."""
    found = check(hass, ports, mapping)
    if any(f["level"] == "error" for f in found):
        raise InstallError("mapping_invalid", found)
    any_panel = panel or next(iter(_loaded(hass)), None)
    glass = any_panel.display if any_panel else displays.BOARDS[displays.RECOMMENDED]
    board = board_ref({"w": glass.w, "h": glass.h, "dpi": glass.dpi, "shape": glass.shape, "touch": glass.touch})
    data = {
        "name": name.strip()[:60] or f"Design {got.sha[:6]}",
        "board": board,
        "spec": {**documents.started(filled(file, mapping)), "pictures": []},
    }
    try:
        design = await hass.data[DESIGNS].async_create(data)
    except vol.Invalid as err:
        raise StoreError("bad_design") from err
    problem = None
    if panel is not None:
        try:
            await panel.async_show_design(design["id"])
        except (SpecError, LumiLangError, vol.Invalid, HomeAssistantError) as err:
            problem = str(err)
            _LOGGER.warning("shared design %s: not shown: %s", design["id"], problem)
    async_panels_changed(hass)
    shown = panel is not None and problem is None
    origin = {"item": got.item, "version": version, "sha": spec_hash(design["spec"])}
    await _async_made(hass, got, f"design:{design['id']}", origin)
    if shown:
        hass.async_create_background_task(async_use(hass, got.item, version, "install"), f"{DOMAIN} store use")
    return {
        "file": None,
        "design_id": design["id"],
        "name": design["name"],
        "panel_id": panel.panel_id if panel else None,
        "pin": None,
        "replaced": False,
        "shown": shown,
        "online": panel is not None and panel.data.online is True,
        "problem": problem,
        "findings": found,
        "unmapped": [p["key"] for p in ports if p["key"] not in mapping],
    }


async def _async_made(
    hass: HomeAssistant, got: Any, lineage: str | None = None, origin: dict[str, str] | None = None
) -> dict[str, Any]:
    """Keep whose design was just put here (its public title, author and the version's licence, read now; empty where
    the store does not say) and, for a tile design, what it came from."""
    credit: dict[str, Any] = {"title": None, "author": None, "license": None}
    if (store := _store(hass)) is not None:
        try:
            item = await (store.async_open_share(got.share) if got.share else store.async_item(got.item))
            licence = next((v.get("license") for v in item.get("versions", []) if v.get("seq") == got.seq), None)
            credit = {"title": item["title"] or None, "author": item["author"], "license": licence or None}
        except StoreError as err:
            _LOGGER.debug("store credit: %s", err.code)
    await (await async_shares(hass)).async_made(got.item, credit, lineage, origin)
    return credit


async def async_install(
    hass: HomeAssistant,
    item: str,
    version: str,
    panel_id: str | None,
    name: str,
    mapping: dict[str, str] | None = None,
    pictures: bool | None = None,
) -> dict[str, Any]:
    """Write the version as a screen file, the person's mapping as its bindings, and show it on the panel; what
    happened, or InstallError (`mapping_invalid` while a required port is unmapped or an entity cannot serve its port).
    Without a mapping no input follows an entity, and the panel shows each as missing. Without a panel (a copy made
    while none is there) it is only written."""  # @req HA-76 @req HA-30
    if (store := _store(hass)) is None:
        raise InstallError("no_store")
    if not _UUID.match(item):
        raise InstallError("not_found")
    panel = next((p for p in _loaded(hass) if p.panel_id == panel_id), None)
    if panel is None and panel_id is not None:
        raise InstallError("no_panel")
    stem = slug(name, item)
    try:
        got = await store.async_fetch(version)
        if got.item != item:
            raise StoreError("not_found")
        if got.yanked:
            raise StoreError("yanked")
        ports, _source, sample = await async_ports(store, got)
        design = await store.async_design(got)
        if design is not None:
            return await _async_design(
                hass, panel, name, await async_opened(hass, design), ports, mapping or {}, got, version
            )
    except StoreError as err:
        raise InstallError(err.code) from err
    readable = await async_readable(hass, got.document)
    found: list[dict[str, Any]] = []
    bindings: dict[str, Any] = {}
    if mapping is not None:
        found = check(hass, ports, mapping)
        if any(f["level"] == "error" for f in found):
            raise InstallError("mapping_invalid", found)
        bindings = sidecar_bindings(hass, ports, mapping, numeric_keys(readable))
    connect: dict[str, Any] | None = None
    if _source == "state_keys" and mapping:
        from .screen_connect import thermostat_choice  # screen_connect imports this module

        if chosen := thermostat_choice(hass, got.raw.decode(), sample, clean(mapping)):
            bindings, connect = {**bindings, **chosen[0]}, chosen[1]
    pin = {"item": item, "version": version, "sha256": got.sha}
    if isinstance(got.label, str) and got.label:
        pin["label"] = got.label[:24]
    if type(got.seq) is int and got.seq >= 0:
        pin["seq"] = got.seq
    if got.share:
        pin["share"] = got.share
    if ports:
        pin["ports"] = port_snapshot(ports)
    # The samples stay in the file; a panel gets an input that follows no entity as missing (unmapped_state).
    sidecar: dict[str, Any] = {"store": pin, "state": sample}
    if bindings:
        sidecar["bindings"] = bindings
    if connect:
        sidecar["connect"] = connect
    files = hass.data[FILES]
    old = files.screens.get(f"{stem}{_DOC}")
    before = ((old.sidecar or {}).get("pictures") or []) if old is not None else []
    if allowed := await async_allowed(hass, readable, sidecar, before, pictures):
        sidecar["pictures"] = allowed
    SIDECAR_SCHEMA(sidecar)
    # A copy of it under Design with AI holds no address the person said no to (HA-287).
    held = picture_sources.held(readable, sidecar, allowed)
    copied = got.document if held is readable else held
    replaced = await hass.async_add_executor_job(_write, files.folder, stem, item, got.raw, dump(sidecar))
    await files.async_poll()
    file = f"{stem}{_DOC}"
    problem = None
    if panel is not None:
        try:
            await panel.async_show_file(file)
        except (SpecError, LumiLangError, vol.Invalid, HomeAssistantError) as err:
            issue = ir.async_get(hass).async_get_issue(DOMAIN, f"{FILE_BROKEN}.{file}")
            problem = str((issue and (issue.translation_placeholders or {}).get("error")) or err)
            _LOGGER.warning("store install %s: not shown: %s", file, problem)
    async_panels_changed(hass)
    forget_updates(hass)
    hass.data[HEALTH].async_schedule()
    credit = await _async_made(hass, got)
    shown = panel is not None and problem is None
    if shown:  # counted once the panel shows it, and only for a linked account (DESIGN.md:108)
        hass.async_create_background_task(async_use(hass, item, version, "install"), f"{DOMAIN} store use")
    return {
        "file": file,
        "sidecar": f"{stem}{SIDECAR}",
        "folder": "/".join(SCREENS_DIR),
        "panel_id": panel_id,
        "pin": {k: v for k, v in pin.items() if k != "ports"},
        "replaced": replaced,
        "shown": shown,
        # Sent is not seen: an offline panel shows it once it is back (the page must not say it shows it now).
        "online": panel is not None and panel.data.online is True,
        "problem": problem,
        "findings": found,
        "unmapped": list(unmapped_state(sidecar, readable)),
        # For a copy's entry under Design with AI (`async_make`).
        "_copy": {"document": copied, "state": sample, "credit": credit, "glass": panel and panel.display},
    }


async def async_make(
    hass: HomeAssistant,
    item: str,
    version: str,
    panel_id: str | None,
    name: str,
    mapping: dict[str, str] | None = None,
    pictures: bool | None = None,
) -> dict[str, Any]:
    """Make it yours: the version put on the panel as `async_install` does, and opened where it is changed. A tile
    design is a design of this home already; any other also becomes a version under Design with AI that names what it
    came from, so sharing it credits its author."""  # @req HA-284
    made = await async_install(hass, item, version, panel_id, name, mapping, pictures)
    copy = made.pop("_copy", None)
    if copy is not None:
        link = secrets.token_hex(4)
        glass = copy["glass"]
        entry = await hass.data[HISTORY].async_add(
            link,
            copy["document"],
            [],
            [],
            None,
            board=f"{glass.w}x{glass.h}" if glass else None,
            state=copy["state"],
            source={"item": item, "version": version, "copy": link},
            # What the person chose for its devices stays in the screen file: an edit of the copy keeps it (HA-148).
            screen={"kind": "file", "id": made["file"], "name": made["file"].removesuffix(_DOC)},
        )
        made["entry_id"] = entry["id"]
    hass.async_create_background_task(async_use(hass, item, version, "remix"), f"{DOMAIN} store use")
    return made


async def async_allowed(
    hass: HomeAssistant, document: dict[str, Any], sidecar: dict[str, Any], before: list[str], choice: bool | None
) -> list[str]:
    """The addresses `document` may load pictures from: those said yes to before and, on a yes (`choice`), the new
    ones; InstallError(pictures) while there are new ones and nothing was said."""  # @req HA-287
    found = await hass.async_add_executor_job(picture_sources.addresses, document, sidecar)
    new = [a for a in found if a not in before]
    if new and choice is None:
        raise InstallError(picture_sources.ASK, [{"level": "ask", "address": a} for a in new])
    return [a for a in found if a in before or choice]


def _pinned_screen(hass: HomeAssistant, file: str) -> tuple[Any, dict[str, Any]]:
    """A screen file a store install wrote, and its pin; InstallError(not_store) for any other file."""
    screen = hass.data[FILES].screens.get(file)
    pin = (screen.sidecar or {}).get("store") if screen is not None and file.endswith(_DOC) else None
    if pin is None:
        raise InstallError("not_store")
    return screen, pin


def _write_sidecar(folder: Path, stem: str, text: str) -> None:
    final = folder / f"{stem}{SIDECAR}"
    tmp = folder / f".{stem}{SIDECAR}.tmp"
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, final)
    finally:
        tmp.unlink(missing_ok=True)


async def async_remap(hass: HomeAssistant, file: str, mapping: dict[str, str]) -> dict[str, Any]:
    """Map an installed design's ports again (same version): only the sidecar's bindings change, and every panel
    showing the file follows them. InstallError as install, `hash` when the pinned bytes are no longer served.
    """  # @req HA-76
    screen, pin = _pinned_screen(hass, file)
    if (store := _store(hass)) is None:
        raise InstallError("no_store")
    # The installed version's ports are the pin's own; a pin from before they were kept reads the version again.
    ports = pin.get("ports")
    document = screen.document
    if ports is None or document is None:
        try:
            got = await fetch_pinned(store, pin)
            if got.sha != pin["sha256"]:
                raise StoreError("hash")
            ports, _source, _sample = await async_ports(store, got)
            document = got.document
        except StoreError as err:
            raise InstallError(err.code) from err
    found = check(hass, ports, mapping)
    if any(f["level"] == "error" for f in found):
        raise InstallError("mapping_invalid", found)
    readable = await async_readable(hass, document)
    bindings = sidecar_bindings(hass, ports, mapping, numeric_keys(readable))
    sidecar = {k: v for k, v in (screen.sidecar or {}).items() if k != "bindings"}
    if bindings:
        sidecar["bindings"] = bindings
    SIDECAR_SCHEMA(sidecar)
    files = hass.data[FILES]
    await hass.async_add_executor_job(_write_sidecar, files.folder, file.removesuffix(_DOC), dump(sidecar))
    await files.async_poll()  # the panels showing it read it again (panel._on_files)
    async_panels_changed(hass)
    forget_updates(hass)
    return {
        "file": file,
        "findings": found,
        "unmapped": list(unmapped_state({**sidecar, "store": {"ports": ports}}, readable)),
    }


def _unlink(folder: Path, names: list[str]) -> None:
    for name in names:
        (folder / name).unlink(missing_ok=True)


async def async_remove(hass: HomeAssistant, file: str) -> dict[str, Any]:
    """Remove an installed store design: each panel showing it goes back to its room screen first, then both files
    are deleted. Only a file a store install wrote can be removed here."""  # @req HA-76
    _pinned_screen(hass, file)
    moved, kept = [], []
    for panel in _loaded(hass):
        if getattr(panel, "file", None) != file:
            continue
        try:
            await panel.async_show_screen("room")
            moved.append(panel.panel_id)
        except (SpecError, LumiLangError, vol.Invalid, HomeAssistantError) as err:
            _LOGGER.warning("store remove %s: %s keeps its last screen: %s", file, panel.panel_id, err)
            kept.append(panel.panel_id)
    files = hass.data[FILES]
    names = [file, f"{file.removesuffix(_DOC)}{SIDECAR}"]
    await hass.async_add_executor_job(_unlink, files.folder, names)
    await files.async_poll()
    async_panels_changed(hass)
    forget_updates(hass)
    return {"removed": names, "panels": moved, "kept": kept}


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/designs/store_install",
        vol.Required("item"): str,
        vol.Required("version"): str,
        vol.Required("panel_id"): str,
        vol.Required("name"): vol.All(str, vol.Length(max=80)),
        vol.Optional("mapping"): MAPPING,
        vol.Optional("pictures"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_store_install(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Show a store design on a panel as a pinned screen file."""  # @req HA-76
    await _async_put(hass, connection, msg, async_install)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/store/make",
        vol.Required("item"): str,
        vol.Required("version"): str,
        vol.Optional("panel_id"): str,
        vol.Required("name"): vol.All(str, vol.Length(max=80)),
        vol.Optional("mapping"): MAPPING,
        vol.Optional("pictures"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_store_make(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Make it yours (HA-284); without `panel_id` the copy is made and no panel is sent anything."""
    await _async_put(hass, connection, msg, async_make)


async def _async_put(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    put: Callable[..., Awaitable[dict[str, Any]]],
) -> None:
    try:
        made = await put(
            hass,
            msg["item"],
            msg["version"],
            msg.get("panel_id"),
            msg["name"],
            clean(msg["mapping"]) if "mapping" in msg else None,
            msg.get("pictures"),
        )
        made.pop("_copy", None)
        connection.send_result(msg["id"], made)
    except InstallError as err:
        _send_install_error(connection, msg["id"], err)
    except OSError as err:
        _LOGGER.warning("store install: %s", type(err).__name__)
        connection.send_error(msg["id"], "write_failed", "write_failed")


def _send_install_error(connection: websocket_api.ActiveConnection, msg_id: int, err: InstallError) -> None:
    detail = "; ".join(f"{f.get('port')}: {f['code']}" for f in err.findings if f["level"] == "error")
    if err.code == picture_sources.ASK:
        detail = "\n".join(f["address"] for f in err.findings)
    connection.send_error(msg_id, err.code, detail or err.code)


_FILE = vol.All(str, vol.Match(r"^[a-z0-9][a-z0-9-]{0,47}\.lumi\.json$"))


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/store/remap", vol.Required("file"): _FILE, vol.Required("mapping"): MAPPING}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_store_remap(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Map an installed store design's ports again."""  # @req HA-76
    try:
        connection.send_result(msg["id"], await async_remap(hass, msg["file"], clean(msg["mapping"])))
    except InstallError as err:
        _send_install_error(connection, msg["id"], err)
    except OSError as err:
        _LOGGER.warning("store remap: %s", type(err).__name__)
        connection.send_error(msg["id"], "write_failed", "write_failed")


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/store/remove", vol.Required("file"): _FILE})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_store_remove(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Remove an installed store design (both files); its panels go back to their room screen."""  # @req HA-76
    try:
        connection.send_result(msg["id"], await async_remove(hass, msg["file"]))
    except InstallError as err:
        _send_install_error(connection, msg["id"], err)
    except OSError as err:
        _LOGGER.warning("store remove: %s", type(err).__name__)
        connection.send_error(msg["id"], "write_failed", "write_failed")


def async_setup(hass: HomeAssistant) -> None:
    for command in (ws_store_install, ws_store_make, ws_store_remap, ws_store_remove):
        websocket_api.async_register_command(hass, command)
