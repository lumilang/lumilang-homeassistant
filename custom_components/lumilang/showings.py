"""On N panels (HA-285): which released store version each panel here shows, told to the store by a linked account.

Panels never talk to the store. A panel is named only while it is real and online, the last screen it says it built is
the one Home Assistant sent, nothing is lent over it, and that screen is a store version nobody changed. What names the
panel is an HMAC of panel and item under a secret that never leaves this home: the store cannot tell that two designs
are on one panel. Sent once a day, and ten minutes after a change; off with one checkbox.
"""

from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta
import hashlib
import hmac
import logging
import secrets
import time
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, Event, HassJob, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from .const import CONF_TRANSPORT, DOMAIN, TRANSPORT_VIRTUAL
from .designs import DESIGNS
from .files import FILES
from .lineage import async_shares, spec_hash
from .store import StoreError
from .store_client import async_call, linked
from .websocket import SIGNAL_PANELS, _loaded

_LOGGER = logging.getLogger(__name__)

SHOWINGS: HassKey[Showings] = HassKey(f"{DOMAIN}_showings")
MOST = 64  # panels of one report
SETTLE = 600  # s after a change before it is told
EVERY = timedelta(days=1)
MOST_A_DAY = 20  # reports a day: under the store's own 24


def _file_matches(path: Any, sha: str) -> bool:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest() == sha
    except OSError:
        return False


class Showings:
    """The switch, the home's secret, and when the next report goes."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.showings", private=True)
        self.data: dict[str, Any] = {}
        self._loaded = False
        self.absent = False  # the store is from before this: not asked again until a restart
        self._last: list[dict[str, str]] = []
        self._times: deque[float] = deque(maxlen=MOST_A_DAY)
        self._due: CALLBACK_TYPE | None = None
        self._panels: list[CALLBACK_TYPE] = []
        self._unsubs: list[CALLBACK_TYPE] = []

    async def async_load(self) -> dict[str, Any]:
        if not self._loaded:
            data = (await self._store.async_load()) or {}
            if "secret" not in data:
                data = {**data, "secret": secrets.token_hex(32)}
                await self._store.async_save(data)
            self.data, self._loaded = data, True
        return self.data

    @property
    def on(self) -> bool:
        return self.data.get("on", True)

    async def async_set(self, **changes: bool) -> None:
        await self.async_load()
        self.data |= changes
        await self._store.async_save(self.data)
        if not self.on:
            self._cancel()
        elif changes.get("on"):
            self.changed()

    @callback
    def start(self, _hass: HomeAssistant) -> None:
        self._unsubs = [
            async_dispatcher_connect(self.hass, SIGNAL_PANELS, self._rewire),
            self.hass.data[DESIGNS].async_listen(lambda _ids: self.changed()),
            self.hass.data[FILES].async_listen(lambda _names: self.changed()),
            async_track_time_interval(self.hass, self._async_daily, EVERY, cancel_on_shutdown=True),
        ]
        self._rewire()

    @callback
    def stop(self, _event: Event | None = None) -> None:
        self._cancel()
        for unsub in (*self._unsubs, *self._panels):
            unsub()
        self._unsubs, self._panels = [], []

    @callback
    def _rewire(self) -> None:
        for unsub in self._panels:
            unsub()
        self._panels = [p.async_add_listener(self.changed) for p in _loaded(self.hass)]
        self.changed()

    def _cancel(self) -> None:
        if self._due is not None:
            self._due()
            self._due = None

    @callback
    def changed(self) -> None:
        """Something of a panel changed: tell it in ten minutes. A later change does not put that off."""
        if self._due is None and linked(self.hass):
            self._due = async_call_later(self.hass, SETTLE, HassJob(self._async_after_change, cancel_on_shutdown=True))

    async def _async_after_change(self, _now: datetime) -> None:
        self._due = None
        await self.async_report(daily=False)

    async def _async_daily(self, _now: datetime) -> None:
        await self.async_report(daily=True)

    async def async_listed(self) -> list[dict[str, str]]:
        """`{version_id, panel}` of every panel that shows an unchanged store version now."""
        hass = self.hass
        key = bytes.fromhex((await self.async_load())["secret"])
        origins = (await async_shares(hass)).origins
        files, out = hass.data[FILES], []
        for panel in _loaded(hass):
            if panel.config_entry.data.get(CONF_TRANSPORT) == TRANSPORT_VIRTUAL or panel.data.online is not True:
                continue
            document = (panel.screen or {}).get("document")
            report = panel.data.report
            if not document or panel.lent or panel.overlay is not None or not panel.holds_own:
                continue
            if not report or report.get("t") != "built" or report.get("id") != document.get("id"):
                continue
            found: dict[str, str] | None = None
            if file := panel.file:
                screen = files.screens.get(file)
                pin = (screen.sidecar or {}).get("store") if screen else None
                if pin and await hass.async_add_executor_job(_file_matches, files.folder / file, pin["sha256"]):
                    found = pin
            elif (design_id := panel.design) and (origin := origins.get(f"design:{design_id}")):
                design = hass.data[DESIGNS].get(design_id)
                if design and spec_hash(design["spec"]) == origin.get("sha"):
                    found = origin
            if found:
                code = hmac.new(key, f"{panel.panel_id}\0{found['item']}".encode(), hashlib.sha256).hexdigest()[:32]
                out.append({"version_id": found["version"], "panel": code})
        return sorted(out, key=lambda r: (r["version_id"], r["panel"]))[:MOST]

    async def async_report(self, daily: bool) -> None:
        """One report to the store: daily whatever it says, after a change only when it says something new."""
        await self.async_load()
        if not self.on or self.absent or not linked(self.hass):
            return
        rows = await self.async_listed()
        if not rows or (not daily and rows == self._last):
            self._last = rows
            return
        now = time.monotonic()
        if len(self._times) == MOST_A_DAY and now - self._times[0] < EVERY.total_seconds():
            return
        self._times.append(now)
        try:
            await async_call(self.hass, "PUT", "/v1/me/showings", {"showing": rows})
        except StoreError as err:
            if getattr(err, "status", None) == 404:
                self.absent = True
            _LOGGER.debug("store showings: %s", err.code)
            return
        self._last = rows


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/store/counting", vol.Optional("on"): bool, vol.Optional("said"): bool}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_counting(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The "count my panels" switch: `available` only with a linked account and a store that counts; `said`: the
    adopt sheet told the person once."""  # @req HA-285
    showings = hass.data[SHOWINGS]
    await showings.async_load()
    if changes := {k: msg[k] for k in ("on", "said") if k in msg}:
        await showings.async_set(**changes)
    connection.send_result(
        msg["id"],
        {
            "on": showings.on,
            "said": showings.data.get("said", False),
            "available": linked(hass) and not showings.absent,
        },
    )


def async_setup(hass: HomeAssistant) -> None:
    showings = hass.data[SHOWINGS] = Showings(hass)
    websocket_api.async_register_command(hass, ws_counting)
    async_at_started(hass, showings.start)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, showings.stop)
