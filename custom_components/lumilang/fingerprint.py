"""Board names and sizes for the install list and the setup dialog (display-fleet HA-84, HA-85), and what this Home
Assistant sent to the detection service before identification moved to the fleet API.

Boards come from the fleet API's list (`GET /v1/boards`) through this backend; with the service away, `display.py`'s
catalogue answers. Nothing here ranks a panel's fingerprint. Records an earlier release sent stay deletable
("Delete what this Home Assistant sent"); one the service could not be reached for is kept and deleted when it can be.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
import time
from typing import Any
from urllib.parse import quote

import aiohttp
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import account, display as displays
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

IDENTIFY_URL: HassKey[str] = HassKey(f"{DOMAIN}_identify_url")  # YAML `identify_url`: a local lumilang-fleet-api
SETUP_DATA: HassKey[SetupData] = HassKey(f"{DOMAIN}_setup_data")
TIMEOUT = aiohttp.ClientTimeout(total=10)
PROBE_TIMEOUT = aiohttp.ClientTimeout(total=3)  # the reachability probe before the API's list is asked
PROBE_FOR = 300.0  # s a probe's answer is trusted
RETRY = timedelta(hours=1)  # how often records a person deleted are tried again while the service is away


def _norm(board: str) -> str:
    return board.replace("_", "-").lower()


def ha_board(board: str | None) -> str | None:
    """The HA board (display.py CATALOGUE) an id names, in either spelling, or None."""
    if not board:
        return None
    return next((b for b in displays.CATALOGUE if _norm(b) == _norm(board)), None)


# panel/main/panel_config.c `strlcpy(c->id, ...)`: the boards whose configuration the panel firmware carries itself.
BUILTIN_CARDS = (
    {
        "id": "waveshare-p4-7b",
        "name": "Waveshare ESP32-P4-WIFI6-Touch-LCD-7B",
        "maker": "Waveshare",
        "chip": "ESP32-P4",
        "px": [1024, 600],
        "inch": 7.0,
        "tier": "experimental",
    },
)


def builtin_boards(away: bool = True) -> list[dict[str, Any]]:
    """The install rows of the boards built into the panel firmware, all the dialog offers without the service;
    `builtin` (the dialog's "cannot be reached" note) only when a service is set and away.

    @req HA-85
    """
    return [{**row, "builtin": True} if away else row for card in BUILTIN_CARDS if (row := board_from_card(card))]


def board_from_card(card: dict[str, Any]) -> dict[str, Any] | None:
    """An install-list row from the service's board card (`GET /v1/boards`), or None when the card has no id or name."""
    px, size = card.get("px"), card.get("size") or {}
    width, height = px if isinstance(px, list) and len(px) == 2 else (size.get("w"), size.get("h"))
    inch = card.get("inch") if isinstance(card.get("inch"), int | float) else None
    shape = "round" if card.get("shape") == "round" else "rect"
    if not isinstance(card.get("id"), str) or not isinstance(card.get("name"), str):
        return None
    mm = None
    if inch and isinstance(width, int) and isinstance(height, int) and width > 0 and height > 0:
        scale = inch * 25.4 / (width * width + height * height) ** 0.5
        mm = [round(width * scale, 1), round(height * scale, 1)]
    return {
        "id": card["id"],
        "name": card["name"],
        "vendor": card.get("maker"),
        "chip": card.get("chip"),
        "px": [width, height] if mm else None,
        "mm": mm,
        "diagonal_in": inch,
        "shape": shape,
        "touch": card.get("touch") is not False,
        "kind": "epaper" if card.get("tech") == "epaper" else "lcd",
        "experimental": card.get("tier") != "verified",
        "note": None,
    }


def install_board(board: str) -> str | None:
    """The id of the catalogue or built-in board `board` names (either spelling), or None."""
    known = [*displays.CATALOGUE, *(card["id"] for card in BUILTIN_CARDS)]
    return next((b for b in known if _norm(b) == _norm(board)), None)


# --- what this HA sent ----------------------------------------------------------------------------------------------


class SetupData:
    """Every setup record an earlier release sent ({id, key}), in HA's storage, so a person can delete them."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.setup_data")
        self.data: dict[str, Any] = {}
        self.relay = Relay(hass)

    async def async_load(self) -> None:
        self.data = await self._store.async_load() or {}
        if self.data.get("undeleted"):
            self.hass.async_create_background_task(self.async_delete_pending(), f"{DOMAIN} setup data deletion")

    def status(self) -> dict[str, Any]:
        """{sent, undeleted}: records this HA keeps the key for, and deleted ones the service has not confirmed."""
        return {"sent": len(self.data.get("sent") or []), "undeleted": len(self.data.get("undeleted") or [])}

    async def _save(self) -> None:
        await self._store.async_save(self.data)

    async def async_delete_all(self) -> dict[str, int]:
        """Delete every record this HA sent, now: {deleted, failed}."""
        self.data["undeleted"] = [*(self.data.get("undeleted") or []), *(self.data.get("sent") or [])]
        self.data["sent"] = []
        await self._save()
        if not self.data["undeleted"]:
            return {"deleted": 0, "failed": 0}
        return await self.async_delete_pending()

    async def async_delete_pending(self) -> dict[str, int]:
        """DELETE each record a person deleted; one the service did not answer for stays, and is retried."""
        pending = list(self.data.get("undeleted") or [])
        results = await asyncio.gather(*(self.relay.async_delete(s) for s in pending))
        gone = [s for s, ok in zip(pending, results, strict=True) if ok]
        left = self.data["undeleted"] = [s for s in self.data.get("undeleted") or [] if s not in gone]
        await self._save()
        if left:
            _LOGGER.warning(
                "%d setup record(s) could not be deleted yet; Home Assistant tries again every hour", len(left)
            )
        return {"deleted": len(gone), "failed": len(left)}

    async def async_retry(self, *_: Any) -> None:
        if self.data.get("undeleted"):
            await self.async_delete_pending()


# --- the relay ------------------------------------------------------------------------------------------------------


class Relay:
    """lumilang-fleet-api's board list and record deletion, from HA's backend; never raises, a failure logged once."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._failing = False
        self.failures = 0  # every unanswered call, for diagnostics; the log line comes once
        self._reachable: tuple[float, bool] | None = None  # (monotonic time, answer) of the last probe

    @property
    def base(self) -> str | None:
        """`lumilang: identify_url:` (YAML), else the linked account's service, else the default one, else None (no
        service: nothing is dialled); no account token is ever sent."""
        if url := self.hass.data.get(IDENTIFY_URL):
            return url.rstrip("/")
        linked = self.hass.data.get(account.ACCOUNT)
        base = linked.client.base if linked else account.DEFAULT_URL
        return base.rstrip("/") if base else None

    async def async_reachable(self) -> bool:
        """Whether HA's backend reaches the service now: `GET /v1/health` ({ok: true}), or on an older server without it
        (404) the identify route's CORS preflight; PROBE_TIMEOUT s, remembered for PROBE_FOR s."""
        if self.base is None:
            return False
        now = time.monotonic()
        if self._reachable and now - self._reachable[0] < PROBE_FOR:
            return self._reachable[1]
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(f"{self.base}/v1/health", timeout=PROBE_TIMEOUT) as resp:
                status = resp.status
                answer = await resp.json(content_type=None) if status == 200 else None
            if status == 404:  # a server before /v1/health
                headers = {"Origin": "https://home-assistant.invalid", "Access-Control-Request-Method": "POST"}
                async with session.request(
                    "OPTIONS", f"{self.base}/v1/identify", headers=headers, timeout=PROBE_TIMEOUT
                ) as resp:
                    ok = resp.status < 400
            else:
                ok = isinstance(answer, dict) and answer.get("ok") is True
        except (aiohttp.ClientError, TimeoutError, ValueError):
            ok = False
        if not ok:
            self._failed("GET /v1/health: unreachable")
        self._reachable = (now, ok)
        return ok

    async def _call(
        self, method: str, path: str, body: Any = None, key: str | None = None, data: Any = None
    ) -> dict[str, Any] | None:
        if self.base is None:
            return None
        headers = {"Authorization": f"Bearer {key}"} if key else None
        try:
            async with async_get_clientsession(self.hass).request(
                method, f"{self.base}{path}", json=body, data=data, headers=headers, timeout=TIMEOUT
            ) as resp:
                status = resp.status
                answer = await resp.json(content_type=None) if status < 300 and status != 204 else {}
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            self._failed(f"{method} {path}: {type(err).__name__}")
            return None
        if status == 404 and method == "DELETE":
            return {}  # already gone (expired, or deleted before)
        if status >= 300 or not isinstance(answer, dict):
            self._failed(f"{method} {path}: HTTP {status}")
            return None
        if self._failing:
            self._failing = False
            _LOGGER.info("the board detection service answers again")
        return answer

    def _failed(self, what: str) -> None:
        self.failures += 1
        if not self._failing:
            self._failing = True
            _LOGGER.warning("the board detection service did not answer (%s); setup goes on without it", what)
        else:
            _LOGGER.debug("board detection service: %s", what)

    async def async_boards(self, query: str) -> list[dict[str, Any]] | None:
        """GET /v1/boards: the service's board cards for `query`, or None when it is away (the fallback stands)."""
        if not await self.async_reachable():
            return None
        answer = await self._call("GET", "/v1/boards" + (f"?q={quote(query)}" if query else ""))
        cards = (answer or {}).get("boards")
        return [c for c in cards if isinstance(c, dict)] if isinstance(cards, list) else None

    async def async_delete(self, setup: dict[str, str]) -> bool:
        return await self._call("DELETE", f"/v1/identify/{setup['id']}", None, setup["key"]) is not None


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/setup_data"})
@websocket_api.require_admin
@callback
def ws_setup_data(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What this HA sent to the detection service: {sent, undeleted}."""
    connection.send_result(msg["id"], hass.data[SETUP_DATA].status())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/setup_data/delete"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_setup_data_delete(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Delete what this HA sent: the status with {deleted, failed}."""
    data = hass.data[SETUP_DATA]
    done = await data.async_delete_all()
    connection.send_result(msg["id"], {**data.status(), **done})


async def async_setup(hass: HomeAssistant, identify_url: str | None = None) -> None:
    """This install's record of what it sent; then hourly, deleting what a person deleted and the service missed."""
    if identify_url:
        hass.data[IDENTIFY_URL] = identify_url
    data = hass.data[SETUP_DATA] = SetupData(hass)
    await data.async_load()
    async_track_time_interval(hass, data.async_retry, RETRY, cancel_on_shutdown=True)
    for command in (ws_setup_data, ws_setup_data_delete):
        websocket_api.async_register_command(hass, command)
