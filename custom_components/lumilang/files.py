"""Screens as files in /config/lumilang/screens/, validated on save and pushed to the panels showing them.

    kitchen.yaml            a screen spec (schema/screen.schema.json)
    hall.lumi.xml          a LumiLang document (or hall.lumi.json) ...
    hall.lumi.yaml         ... and its optional sidecar: bindings, actions, state, store (a store install), claim

A file that no longer validates raises a repair and its last good version stays in use.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
import os
from pathlib import Path
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, EVENT_SERVICE_REGISTERED
from homeassistant.core import CoreState, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util.hass_dict import HassKey
from homeassistant.util.yaml import parse_yaml
import voluptuous as vol

from . import assistant_document
from .bindings import BINDINGS_SCHEMA
from .calls import async_problems, checked
from .const import DOMAIN
from .lumilang import parse_document
from .spec import SPEC_SCHEMA
from .theme import MODES, TOKEN_NAME
from .write_out import WriteOutError, async_write_out, needs_writing

SCREENS_DIR = ("lumilang", "screens")
DOC_SUFFIXES = (".lumi.json", ".lumi.xml")
SIDECAR = ".lumi.yaml"
POLL = timedelta(seconds=1)  # the save-to-glass promise is 2 s
FILE_BROKEN = "file_broken"
FILE_STOPPED = "file_stopped"
FILE_REFUSED = "file_refused"
FILES: HassKey[ScreenFiles] = HassKey(f"{DOMAIN}_files")

_UUID = vol.All(str, vol.Match(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"))
# Where a store install came from: the item, the exact version and the hash of the bytes written (HA-76).
STORE_PIN = vol.Schema(
    {
        vol.Required("item"): _UUID,
        vol.Required("version"): _UUID,
        vol.Required("sha256"): vol.All(str, vol.Match(r"^[0-9a-f]{64}$")),
        vol.Optional("label"): vol.All(str, vol.Length(max=24)),
        vol.Optional("seq"): vol.All(int, vol.Range(min=0)),
        # Installed from a share link (an unlisted item): the link's token, which its versions are read under.
        vol.Optional("share"): vol.All(str, vol.Match(r"^[A-Za-z0-9_-]{16,64}$")),
        # The ports of the installed version, as it was installed: an update asks only what changed against them and a
        # re-map checks against them, although the store (a share link serves only its newest version) no longer
        # serves that version.
        vol.Optional("ports"): vol.All(
            [
                {
                    vol.Required("key"): str,
                    vol.Required("direction"): vol.In(["in", "out"]),
                    vol.Required("domain"): str,
                    vol.Required("required"): bool,
                    vol.Optional("device_class"): str,
                    vol.Optional("unit"): str,
                    vol.Optional("attribute"): str,
                    vol.Optional("as"): str,
                    vol.Optional("service"): str,
                    vol.Optional("range"): [vol.Coerce(float)],
                    vol.Optional("control"): str,
                }
            ],
            vol.Length(max=64),
        ),
    }
)

AGREED = {vol.Required("entity_id"): str, vol.Optional("registry"): str}
HEX = vol.All(str, vol.Match(r"^#[0-9a-fA-F]{6}\Z"))
COLOURS = vol.Schema(
    {
        vol.Optional("seed"): HEX,
        vol.Optional("mode"): vol.In(MODES),
        vol.Required("colors"): vol.All({vol.All(str, vol.Match(TOKEN_NAME)): HEX}, vol.Length(max=64)),
    }
)
# Where an assistant's work came from when it was claimed (HA-82): a screen file pair only a claim may replace.
CLAIM_PIN = vol.Schema(
    {
        vol.Required("source"): vol.In(["entry", "link", "token"]),
        vol.Required("at"): str,
        vol.Optional("origin"): vol.All(str, vol.Length(max=200)),
        vol.Optional("board"): vol.Any(str, dict),  # the glass it was drawn for (drawn_for.py)
        # Its actions and templates were held against the design it started from; without it, whose they are is unknown.
        vol.Optional("actions"): "design",
        vol.Optional("colours"): COLOURS,  # the theme message it was drawn in, which a panel showing it wears
        # What the person was shown it operates, and agreed to: each control's name with its device (controls.judged).
        # No other name runs, whatever the document says later.
        vol.Optional("controls"): {str: AGREED},
        # The same for the actions of the design it started from: each verb with the devices its action names.
        vol.Optional("runs"): {str: [AGREED]},
    }
)

# A screen connected in Home Assistant (R77): the buttons the person allowed, each verb with its control, the device it
# was allowed with, and how the screen's value meets the entity's. No other verb runs a control.
CONNECT_PIN = vol.Schema(
    {
        vol.Required("at"): str,
        # The values the screen needs: one that follows no device goes to a panel as missing, never as its sample.
        vol.Optional("inputs", default=[]): [str],
        vol.Optional("controls", default={}): {
            str: {
                vol.Required("control"): str,
                vol.Required("device"): AGREED,
                vol.Optional("scale"): vol.All([vol.Coerce(float)], vol.Length(min=4, max=4)),
                vol.Optional("step"): vol.All(vol.Coerce(float), vol.Range(min=0, min_included=False)),
                vol.Optional("unit"): str,
            }
        },
    }
)

SIDECAR_SCHEMA = vol.Schema(
    {
        vol.Optional("store"): STORE_PIN,
        vol.Optional("connect"): CONNECT_PIN,
        vol.Optional("claim"): CLAIM_PIN,
        vol.Optional("pictures"): [str],  # the addresses the person said the design may load pictures from (HA-287)
        vol.Optional("bindings", default={}): BINDINGS_SCHEMA,
        vol.Optional("actions", default={}): vol.All(dict, checked),
        vol.Optional("state", default={}): dict,
    }
)


@dataclass(frozen=True)
class ScreenFile:
    """A validated screen file: a spec, or a document with its sidecar."""

    name: str
    spec: dict[str, Any] | None = None
    document: dict[str, Any] | None = None
    sidecar: dict[str, Any] | None = None
    stopped: bool = False  # a kept screen whose actions or templates may be the cloud's: they were left out


class Outside(vol.Invalid):
    """A kept screen that could carry a state out of the house: no panel shows it."""


def templated(binding: Any) -> bool:
    """Whether Home Assistant would run the binding as a template, however it is written."""
    if isinstance(binding, str):
        return "{{" in binding or "{%" in binding
    return isinstance(binding, dict) and "template" in binding


def _is_screen(name: str) -> bool:
    return name.endswith(DOC_SUFFIXES) or (name.endswith(".yaml") and not name.endswith(SIDECAR))


def pinned(screens: dict[str, ScreenFile]) -> dict[str, dict[str, Any]]:
    """The store pin of each screen file that came from the store, by item id, with its file name."""
    return {
        pin["item"]: {**pin, "file": name}
        for name, screen in screens.items()
        if (pin := (screen.sidecar or {}).get("store"))
    }


def scan(folder: Path) -> dict[str, float]:
    """Each screen file's name and when it (or its sidecar) last changed; nothing if there is no folder."""
    try:
        entries = {e.name: e.stat().st_mtime for e in os.scandir(folder) if e.is_file()}
    except FileNotFoundError:
        return {}
    out = {}
    for name, mtime in entries.items():
        if _is_screen(name):
            sidecar = name.rsplit(".", 2)[0] + SIDECAR if name.endswith(DOC_SUFFIXES) else None
            out[name] = max(mtime, entries.get(sidecar, 0.0) if sidecar else 0.0)
    return out


def load(folder: Path, name: str) -> ScreenFile:
    """Read and validate one screen file; raises OSError, ValueError (bad LumiLang) or vol.Invalid saying what is
    wrong."""
    text = (folder / name).read_text(encoding="utf-8")
    if not name.endswith(DOC_SUFFIXES):
        spec = parse_yaml(text)
        SPEC_SCHEMA(spec)  # the file as written is the spec; validating only says what is wrong
        return ScreenFile(name, spec=spec)
    sidecar_path = folder / (name.rsplit(".", 2)[0] + SIDECAR)
    sidecar = parse_yaml(sidecar_path.read_text(encoding="utf-8")) if sidecar_path.exists() else {}
    sidecar, stopped = SIDECAR_SCHEMA(sidecar or {}), False
    if "claim" in sidecar and "actions" not in sidecar["claim"]:
        own = {k: b for k, b in sidecar["bindings"].items() if not templated(b)}
        stopped = bool(sidecar["actions"]) or len(own) < len(sidecar["bindings"])
        sidecar = {**sidecar, "actions": {}, "bindings": own}
    # A kept screen's values are samples; those of one written by hand are what it shows.
    given = () if "claim" in sidecar else sidecar.get("state") or ()
    document = parse_document(text, sidecar.get("bindings"), given)
    if "claim" in sidecar and not needs_writing(document) and (why := assistant_document.refusal(document, sidecar)):
        raise Outside(why)  # one that needs writing out is judged by _async_check_written, and not offered before
    return ScreenFile(name, document=document, sidecar=sidecar, stopped=stopped)


class ScreenFiles:
    """The screens folder, watched: validated files by name, and who to tell when one changes."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.folder = Path(hass.config.path(*SCREENS_DIR))
        self.screens: dict[str, ScreenFile] = {}
        self.outside: set[str] = set()  # kept screens no panel may show
        self._mtimes: dict[str, float] = {}
        self._unwritten: dict[str, ScreenFile] = {}  # being written out to check them
        self._checks: set[asyncio.Task[None]] = set()
        self._unmet: set[str] = set()  # refused for a service or field HA lacks
        self._listeners: list[Callable[[set[str]], None]] = []

    async def async_start(self) -> None:
        await self.async_poll()
        async_track_time_interval(self.hass, self.async_poll, POLL, cancel_on_shutdown=True)
        self.hass.bus.async_listen(EVENT_SERVICE_REGISTERED, self._on_service)
        if self.hass.state is not CoreState.running:
            self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STARTED, self._async_recheck)

    @callback
    def _on_service(self, _event: Event) -> None:
        """A service (a script too) appeared: the files refused for what HA lacked are read again."""
        for name in self._unmet:
            self._mtimes.pop(name, None)
        self._unmet.clear()

    async def _async_recheck(self, _event: Event) -> None:
        """The calls of the files loaded before HA started, now each service has had the time to be set up; a
        file broken then is read again."""
        broken = set()
        for name, screen in list(self.screens.items()):
            if found := await self._async_problems(screen):
                self.screens.pop(name, None)
                self._broken(name, vol.Invalid("; ".join(found)))
                broken.add(name)
        self._unmet |= broken
        for name in set(self._mtimes) - set(self.screens) - broken:
            self._mtimes.pop(name)
        if broken:
            for listener in list(self._listeners):
                listener(broken)
        await self.async_poll()

    @callback
    def async_listen(self, listener: Callable[[set[str]], None]) -> Callable[[], None]:
        """`listener(names)` after files were saved (and validated) or deleted."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def missing(self, name: str) -> str | None:
        """Why there is no screen by this name: "read" while it is still looked at, "refused" (a repair says why), or
        "gone"; None: there is one."""
        if name in self.screens:
            return None
        return "read" if name in self._unwritten else "refused" if name in self._mtimes else "gone"

    async def async_poll(self, _now: Any = None) -> None:
        """Look for saved and deleted files now (the interval does this every second)."""
        mtimes = await self.hass.async_add_executor_job(scan, self.folder)
        changed = {n for n, t in mtimes.items() if self._mtimes.get(n) != t}
        gone = set(self._mtimes) - set(mtimes)
        self._mtimes = mtimes
        for name in changed:
            self._unwritten.pop(name, None)
            try:
                screen = await self.hass.async_add_executor_job(load, self.folder, name)
                unwritten = screen.document is not None and needs_writing(screen.document)
                if not unwritten and (found := await self._async_problems(screen)):
                    self._unmet.add(name)
                    raise vol.Invalid("; ".join(found))
            except Outside as err:
                self._refused(name, err)
            except (OSError, ValueError, vol.Invalid, HomeAssistantError) as err:
                self._broken(name, err)
            else:
                last = self.screens.get(name)
                if not (unwritten and "claim" in (screen.sidecar or {})):
                    self._offer(screen)
                if unwritten:
                    # Not awaited: a slow install of what writes it out must not hold up the start or the next save.
                    self._unwritten[name] = screen
                    check = self._async_check_written(screen, last)
                    task = self.hass.async_create_background_task(check, f"{DOMAIN} {name}")
                    self._checks.add(task)
                    task.add_done_callback(self._checks.discard)
        for name in gone:
            self._unwritten.pop(name, None)
            self.screens.pop(name, None)
            self.outside.discard(name)
            ir.async_delete_issue(self.hass, DOMAIN, f"{FILE_BROKEN}.{name}")
            self._stopped(name, False)
        if changed or gone:
            for listener in list(self._listeners):
                listener(changed | gone)

    async def async_checked(self) -> None:
        """Wait until the files read so far are offered or refused, one that is written out first too."""
        if self._checks:
            await asyncio.wait(self._checks)

    def _offer(self, screen: ScreenFile) -> None:
        """A good file: any panel may show it."""
        self.outside.discard(screen.name)
        self.screens[screen.name] = screen
        ir.async_delete_issue(self.hass, DOMAIN, f"{FILE_BROKEN}.{screen.name}")
        self._stopped(screen.name, screen.stopped)

    def _refused(self, name: str, err: Exception) -> None:
        """A kept screen no panel may show; one that shows it is cleared (panel._on_files)."""
        self.screens.pop(name, None)
        self.outside.add(name)
        self._broken(name, err, FILE_REFUSED)
        self._stopped(name, False)

    async def _async_check_written(self, screen: ScreenFile, last: ScreenFile | None) -> None:
        """A repair for a document no panel can be sent, or whose library parts ask for what HA lacks, unless the file
        was saved again meanwhile. A kept screen is judged, and offered only now."""
        kept, side = "claim" in (screen.sidecar or {}), screen.sidecar
        error: Exception | None = None
        try:
            written = await async_write_out(self.hass, screen.document or {})
            if kept and (why := await self.hass.async_add_executor_job(assistant_document.refusal, written, side)):
                error = Outside(why)
            elif found := await self._async_problems(screen):
                error = vol.Invalid("; ".join(found))
        except (ValueError, vol.Invalid, HomeAssistantError) as err:  # a WriteOutError among them
            error = err
        if self._unwritten.get(screen.name) is not screen:
            return
        del self._unwritten[screen.name]
        if kept and (error is None or isinstance(error, Outside)):
            if error is None:
                self._offer(screen)
            else:
                self._refused(screen.name, error)
            for listener in list(self._listeners):
                listener({screen.name})
            return
        if error is None:
            return
        self._broken(screen.name, error)
        if not isinstance(error, WriteOutError):  # as a file refused when it was read: the last good one stays
            self._unmet.add(screen.name)
            if last is None:
                self.screens.pop(screen.name, None)
            else:
                self.screens[screen.name] = last
            for listener in list(self._listeners):
                listener({screen.name})

    async def _async_problems(self, screen: ScreenFile) -> list[str]:
        """What a document's call mappings name that HA lacks (HA-25); unchecked until HA has started."""
        if screen.document is None or self.hass.state is not CoreState.running:
            return []
        return await async_problems(self.hass, (screen.sidecar or {}).get("actions") or {}, screen.document)

    def _stopped(self, name: str, stopped: bool) -> None:
        """The repair that says why a kept screen's buttons do nothing any more."""
        if not stopped:
            ir.async_delete_issue(self.hass, DOMAIN, f"{FILE_STOPPED}.{name}")
            return
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{FILE_STOPPED}.{name}",
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=FILE_STOPPED,
            translation_placeholders={"file": f"{'/'.join(SCREENS_DIR)}/{name}"},
        )

    def _broken(self, name: str, err: Exception, kind: str = FILE_BROKEN) -> None:
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{FILE_BROKEN}.{name}",
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key=kind,
            translation_placeholders={"file": f"{'/'.join(SCREENS_DIR)}/{name}", "error": str(err)},
        )
