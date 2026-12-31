"""The store's signed-in calls (PLAN §3): ratings, uses, publishing. The bearer is the linked account's device-grant
token (`store:publish`) and goes only to the account service's own address, never to a typed store address (a private
store is not trusted with it). No redirect is followed; answers are size-capped; refusals keep the store's `code`.
"""

from __future__ import annotations

import json
import logging
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .account import ACCOUNT, SIGNED_OUT, AccountError
from .store import TIMEOUT, StoreError, _body

_LOGGER = logging.getLogger(__name__)

MAX_ANSWER = 512 * 1024
WAIT_PAGE = "/store/share/wait"  # where Continue leads a person who shares a design
UPLOAD = aiohttp.ClientTimeout(total=60)  # a photo over a home's uplink


class StoreRefused(StoreError):
    """The store said no: its `code` (`store-rating-needs-use`, `store-gate-failed`, ...), params and checklist."""

    def __init__(self, code: str, status: int, params: dict[str, Any] | None = None, checklist: Any = None) -> None:
        super().__init__(code)
        self.status, self.params, self.checklist = status, params or {}, checklist


def account_base(hass: HomeAssistant) -> str | None:
    """The linked account service's address, or None when no account is linked (or it signed out)."""
    account = hass.data.get(ACCOUNT)
    if account is None or account.state == SIGNED_OUT:
        return None
    return account.client.base


def linked(hass: HomeAssistant) -> bool:
    return account_base(hass) is not None


async def async_sharing(hass: HomeAssistant) -> str:
    """Whether shared designs have their pages at the service: `open`, `closed`, or `unknown` when it does not say. The
    page Continue leads to is asked without its number, an account or a word about this home: a service that has it
    refuses that (400), one that keeps sharing closed does not know the address (404). With no account linked it is the
    service the sign-in that Share starts goes to."""  # @req HA-281
    from .link import hub_address  # here: at load, link's imports reach this module

    try:
        async with async_get_clientsession(hass).get(
            (account_base(hass) or hub_address(hass)) + WAIT_PAGE, timeout=TIMEOUT, allow_redirects=False
        ) as resp:
            return {400: "open", 404: "closed"}.get(resp.status, "unknown")
    except (aiohttp.ClientError, TimeoutError) as err:
        _LOGGER.debug("sharing: %s", type(err).__name__)
        return "unknown"


async def async_call(
    hass: HomeAssistant, method: str, path: str, body: Any = None, cap: int = MAX_ANSWER, kind: str | None = None
) -> dict[str, Any] | None:
    """One signed-in call to the account base; its JSON answer (None for 204), StoreRefused or StoreError. `body` goes
    as JSON, or as it is where `kind` names its media type (a photo's bytes)."""
    account = hass.data.get(ACCOUNT)
    if account is None or account.state == SIGNED_OUT:
        raise StoreError("no_account")
    try:
        token = await account.async_token()
    except AccountError as err:
        raise StoreError("no_account" if err.code == "invalid_grant" else "unreachable") from err
    headers = {"Authorization": f"Bearer {token}"}
    if body is not None:
        headers["Content-Type"] = kind or "application/json"
    session = async_get_clientsession(hass)
    try:
        async with session.request(
            method,
            account.client.base + path,
            data=body if kind or body is None else json.dumps(body),
            headers=headers,
            timeout=UPLOAD if kind else TIMEOUT,
            allow_redirects=False,
        ) as resp:
            raw = await _body(resp, cap)
            status = resp.status
    except (aiohttp.ClientError, TimeoutError) as err:
        _LOGGER.debug("store %s %s: %s", method, path, type(err).__name__)
        raise StoreError("unreachable") from err
    if status == 204:
        return None
    try:
        answer = json.loads(raw) if raw else {}
    except ValueError as err:
        raise StoreError("bad_answer") from err
    if status >= 500:
        raise StoreError("unreachable")
    if status >= 400:
        code = answer.get("code") if isinstance(answer, dict) else None
        if status == 401:
            code = "no_account"
        raise StoreRefused(
            str(code or ("not_found" if status == 404 else status)),
            status,
            answer.get("params") if isinstance(answer, dict) else None,
            answer.get("checklist") if isinstance(answer, dict) else None,
        )
    if not isinstance(answer, dict):
        raise StoreError("bad_answer")
    return answer


async def async_use(hass: HomeAssistant, item: str, version: str, kind: str) -> None:
    """Count an install or a remix for the linked account (W4); quiet when nobody is linked or the store says no."""
    if not linked(hass):
        return
    try:
        await async_call(hass, "POST", f"/v1/items/{item}/uses", {"kind": kind, "version_id": version})
    except StoreError as err:
        _LOGGER.debug("store use %s: %s", kind, err.code)
