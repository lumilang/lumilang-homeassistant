"""Board names for the setup dialog, and what this Home Assistant sent to the detection service before identification
moved to the fleet API.

Home Assistant lists no boards and ranks no fingerprint (HA-84): the install page asks the fleet API itself. Records an
earlier release sent stay deletable ("Delete what this Home Assistant sent"); one the service could not be reached for
is kept and deleted when it can be.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
import logging
from typing import Any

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
RETRY = timedelta(hours=1)  # how often records a person deleted are tried again while the service is away


def _norm(board: str) -> str:
    return board.replace("_", "-").lower()


def ha_board(board: str | None) -> str | None:
    """The HA board (display.py CATALOGUE) an id names, in either spelling, or None."""
    if not board:
        return None
    return next((b for b in displays.CATALOGUE if _norm(b) == _norm(board)), None)


# panel/main/panel_config.c `strlcpy(c->id, ...)`: the boards whose configuration the panel firmware carries itself.
BUILTIN_BOARDS = ("waveshare-p4-7b",)


def install_board(board: str) -> str | None:
    """The id of the catalogue or built-in board `board` names (either spelling), or None."""
    known = [*displays.CATALOGUE, *BUILTIN_BOARDS]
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
    """lumilang-fleet-api record deletion, from HA's backend; never raises, a failure logged once."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._failing = False
        self.failures = 0  # every unanswered call; the log line comes once

    @property
    def base(self) -> str | None:
        """`lumilang: identify_url:` (YAML), else the linked account's service, else None (no service: nothing is
        dialled); no account token is ever sent."""
        if url := self.hass.data.get(IDENTIFY_URL):
            return url.rstrip("/")
        linked = self.hass.data.get(account.ACCOUNT)
        return linked.client.base if linked else None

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
