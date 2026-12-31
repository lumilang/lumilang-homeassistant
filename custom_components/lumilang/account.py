"""The optional account link (HA-42): the device grant (RFC 8628) against the account service, the tokens in their own
config entry, and who is signed in. Without that entry nothing here touches the network."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import timedelta
import logging
import time
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from homeassistant.components import websocket_api
from homeassistant.config_entries import SOURCE_REAUTH, SOURCE_USER, ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResultType, UnknownFlow
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import messages
from .const import CONF_KIND, DOMAIN

_LOGGER = logging.getLogger(__name__)

CLIENT_ID = "df-ha"
DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
KIND_ACCOUNT = "account"
CONF_URL = "url"
CONF_NAME = "name"
ACCESS = "access_token"
REFRESH = "refresh_token"
EXPIRES = "expires_at"
SECRETS = {ACCESS, REFRESH}
TIMEOUT = aiohttp.ClientTimeout(total=15)
EARLY = 60  # s before expiry an access token is refreshed
EVERY = timedelta(hours=12)  # keeps the grant's 90-day idle clock and the name current
SIGNED_IN, UNREACHABLE, SIGNED_OUT = "signed_in", "unreachable", "signed_out"
ACCOUNT: HassKey[Account] = HassKey(f"{DOMAIN}_account")
SIGNAL_LINKED = f"{DOMAIN}_account_linked"
SIGNAL_UNLINKED = f"{DOMAIN}_account_unlinked"
# A config flow started by the Displays page's sign-in button: it goes straight to the device grant (HA-42).
SIGN_IN = f"{DOMAIN}_sign_in"


class AccountError(Exception):
    """The service refused (`code` is its OAuth error) or could not be reached (`code` is "unreachable")."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def same_origin(a: str | None, b: str | None) -> bool:
    """Whether two addresses share scheme, host and port (a missing port is the scheme's default)."""
    try:
        x, y = urlsplit((a or "").strip()), urlsplit((b or "").strip())
        ports = {"http": 80, "https": 443}
        return bool(x.hostname) and (x.scheme, x.hostname, x.port or ports.get(x.scheme)) == (
            y.scheme,
            y.hostname,
            y.port or ports.get(y.scheme),
        )
    except ValueError:
        return False


def is_account(entry: ConfigEntry) -> bool:
    return entry.data.get(CONF_KIND) == KIND_ACCOUNT


class Client:
    """The account service's OAuth endpoints, found by discovery; only `base` is ever dialled."""

    def __init__(self, hass: HomeAssistant, base: str) -> None:
        self.base = base.rstrip("/")
        self._session = async_get_clientsession(hass)
        self._endpoints: dict[str, str] | None = None

    async def _call(self, method: str, url: str, **kw: Any) -> dict[str, Any]:
        try:
            async with self._session.request(method, url, timeout=TIMEOUT, **kw) as resp:
                body = await resp.json(content_type=None)
                status = resp.status
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            _LOGGER.debug("account service %s: %s", url, type(err).__name__)
            raise AccountError(UNREACHABLE) from err
        if status >= 500:
            raise AccountError(UNREACHABLE)
        if status >= 400 or not isinstance(body, dict):
            raise AccountError(str(body.get("error", status)) if isinstance(body, dict) else str(status))
        return body

    async def _endpoint(self, key: str) -> str:
        if self._endpoints is None:
            doc = await self._call("GET", f"{self.base}/.well-known/openid-configuration")
            issuer = str(doc.get("issuer") or "").rstrip("/") + "/"
            # The issuer is the public name; the address HA was given may be another (a cluster's service name).
            self._endpoints = {
                k: f"{self.base}/{v[len(issuer) :]}"
                for k, v in doc.items()
                if k.endswith("_endpoint") and isinstance(v, str) and issuer != "/" and v.startswith(issuer)
            }
        if key not in self._endpoints:
            raise AccountError("unsupported_server")
        return self._endpoints[key]

    async def _form(self, key: str, **form: str) -> dict[str, Any]:
        return await self._call("POST", await self._endpoint(key), data={"client_id": CLIENT_ID, **form})

    async def async_start(self, label: str) -> dict[str, Any]:
        """device_code, user_code, verification_uri(_complete), expires_in, interval."""
        return await self._form("device_authorization_endpoint", **({"label": label[:64]} if label else {}))

    async def async_poll(self, device_code: str, interval: float, expires_in: float) -> dict[str, Any]:
        """The tokens once a person approves; AccountError for a denial, an expiry or a refusal."""
        deadline = time.monotonic() + expires_in
        while time.monotonic() < deadline:
            await wait(interval)
            try:
                return await self._form("token_endpoint", grant_type=DEVICE_GRANT, device_code=device_code)
            except AccountError as err:
                if err.code == "slow_down":
                    interval += 5
                elif err.code not in ("authorization_pending", UNREACHABLE):
                    raise
        raise AccountError("expired_token")

    async def async_refresh(self, refresh_token: str) -> dict[str, Any]:
        return await self._form("token_endpoint", grant_type="refresh_token", refresh_token=refresh_token)

    async def async_revoke(self, token: str) -> None:
        await self._form("revocation_endpoint", token=token)

    async def async_me(self, access_token: str) -> dict[str, Any]:
        """{id, name}."""
        me = await self._call("GET", f"{self.base}/v1/me", headers={"Authorization": f"Bearer {access_token}"})
        if not isinstance(me.get("id"), str):
            raise AccountError("invalid_response")
        return me


async def wait(seconds: float) -> None:
    await asyncio.sleep(seconds)


def token_data(tokens: dict[str, Any]) -> dict[str, Any]:
    """What an entry keeps of a token response."""
    if not all(isinstance(tokens.get(k), str) for k in SECRETS):
        raise AccountError("invalid_response")
    return {
        ACCESS: tokens[ACCESS],
        REFRESH: tokens[REFRESH],
        EXPIRES: time.time() + float(tokens.get("expires_in", 900)),
    }


class Account:
    """The linked account: keeps its grant alive, rotates the refresh token, and knows the name; never raises."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass, self.entry = hass, entry
        self.client = Client(hass, entry.data[CONF_URL])
        self.state = UNREACHABLE  # until the service has confirmed the sign-in; set up is no proof of it
        # In memory only: shown to administrators, never stored, logged or in diagnostics.
        self.email: str | None = None
        self._lock = asyncio.Lock()

    @property
    def id(self) -> str | None:
        """The service's id of the account."""
        return self.entry.unique_id

    def serves(self, address: str | None) -> bool:
        """Whether `address` is the account service this account linked to: its bearer goes there and nowhere else,
        so a cloud address typed in the options that names another host never receives it."""
        return same_origin(self.client.base, address)

    async def async_token(self) -> str:
        """A live access token, refreshed first when it is about to lapse."""
        if self.state == SIGNED_OUT:  # refused before: only a new sign-in, which makes a new Account, changes that
            raise AccountError(SIGNED_OUT)
        async with self._lock:
            data = self.entry.data
            if data[EXPIRES] - EARLY > time.time():
                return data[ACCESS]
            try:
                tokens = await self.client.async_refresh(data[REFRESH])
            except AccountError as err:
                if err.code == "invalid_grant":  # revoked, expired, or a spent token presented twice
                    self._signed_out()
                raise
            # The old refresh token is spent: the new one is written before anything uses it.
            self.hass.config_entries.async_update_entry(self.entry, data={**data, **token_data(tokens)})
            return tokens[ACCESS]

    async def async_update(self, *_: Any) -> None:
        """Refresh the grant and the name; a failure is a state, never an exception."""
        if self.state == SIGNED_OUT:
            return
        try:
            me = await self.client.async_me(await self.async_token())
        except AccountError as err:
            if self.state != SIGNED_OUT:
                self.state = UNREACHABLE
                _LOGGER.info("account service %s: %s", self.client.base, err.code)
        else:
            self.state = SIGNED_IN
            email = me.get("email")  # an older service leaves it out
            self.email = email if isinstance(email, str) and email else None
            if (name := me.get(CONF_NAME)) and name != self.entry.data.get(CONF_NAME):
                self.hass.config_entries.async_update_entry(
                    self.entry, title=name, data={**self.entry.data, CONF_NAME: name}
                )

    def _signed_out(self) -> None:
        self.state = SIGNED_OUT
        self.entry.async_start_reauth(self.hass)

    def status(self) -> dict[str, Any]:
        return {
            "entry_id": self.entry.entry_id,
            "name": self.entry.data.get(CONF_NAME),
            "email": self.email,
            "state": self.state,
            "base": self.client.base,  # where a shared design is confirmed (HA-281)
        }


def signed_in(hass: HomeAssistant) -> Account | None:
    """The account whose sign-in the service has confirmed; None without one, signed out, or not known."""
    account = hass.data.get(ACCOUNT)
    return account if account is not None and account.state == SIGNED_IN else None


def linked(hass: HomeAssistant) -> Account | None:
    """The account Home Assistant may still sign in with: one that was signed out is none, whatever its entry says."""
    account = hass.data.get(ACCOUNT)
    return account if account is not None and account.state != SIGNED_OUT else None


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Start keeping the link alive; setup itself waits on no network call."""
    account = hass.data[ACCOUNT] = Account(hass, entry)
    entry.async_create_background_task(hass, account.async_update(), f"{DOMAIN} account")
    entry.async_on_unload(async_track_time_interval(hass, account.async_update, EVERY))
    async_dispatcher_send(hass, SIGNAL_LINKED)  # the studio's socket opens for a linked account
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    hass.data.pop(ACCOUNT, None)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Unlinking revokes the grant; a service that can't be reached leaves it to lapse, and HA unlinks regardless."""
    async_dispatcher_send(hass, SIGNAL_UNLINKED)  # the studio's allowance and the socket this account signed end
    try:
        await Client(hass, entry.data[CONF_URL]).async_revoke(entry.data[REFRESH])
    except AccountError as err:
        _LOGGER.warning("the account grant was not revoked (%s); it lapses after 90 days unused", err.code)


def diagnostics(entry: ConfigEntry, hass: HomeAssistant) -> dict[str, Any]:
    account = hass.data.get(ACCOUNT)
    return {
        "entry": {k: "**REDACTED**" if k in SECRETS else v for k, v in entry.data.items()},
        "state": account.state if account else None,
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/account"})
@websocket_api.require_admin
@callback
def ws_account(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Who is signed in: {entry_id, name, email, state}, or null when no account is linked."""
    account = hass.data.get(ACCOUNT)
    connection.send_result(msg["id"], account.status() if account else None)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/account/unlink"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_unlink(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Remove the account entry, which revokes the grant."""
    if (account := hass.data.get(ACCOUNT)) is None:
        messages.send_error(connection, msg["id"], "not_linked", "not_linked")
        return
    await hass.config_entries.async_remove(account.entry.entry_id)
    connection.send_result(msg["id"])


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/account/sign_in", vol.Optional("flow_id"): str, vol.Optional("cancel"): bool}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_sign_in(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """One press signs in: without `flow_id`, start LumiLang's own config flow at its device grant (a lapsed account's
    reauth, else a new link) and answer {state: "waiting", flow_id, url, code}; with it, move that flow on and answer
    "waiting", "done" or "failed" with its reason; with `cancel` too, end that flow (a grant it already fetched is
    revoked). Admin only, as Home Assistant's own flow pages are."""  # @req HA-42
    flows = hass.config_entries.flow
    if (flow_id := msg.get("flow_id")) is None:
        for old in flows.async_progress_by_handler(DOMAIN):  # a press before this one that was never finished
            if old["context"].get(SIGN_IN):
                flows.async_abort(old["flow_id"])
        held = next((e for e in hass.config_entries.async_entries(DOMAIN) if is_account(e)), None)
        if held is not None and (account := hass.data.get(ACCOUNT)) is not None and account.state != SIGNED_OUT:
            connection.send_result(msg["id"], {"state": "failed", "reason": "already_linked"})
            return
        context: dict[str, Any] = {"source": SOURCE_USER, SIGN_IN: True}
        if held is not None:
            context = {"source": SOURCE_REAUTH, "entry_id": held.entry_id, "unique_id": held.unique_id, SIGN_IN: True}
        result = await flows.async_init(DOMAIN, context=context, data=dict(held.data) if held else None)
    else:
        try:
            context = flows.async_get(flow_id)["context"]
            if not context.get(SIGN_IN):  # only a flow this command started
                raise UnknownFlow
            if msg.get("cancel"):
                flows.async_abort(flow_id)
                connection.send_result(msg["id"], {"state": "failed", "reason": "cancelled"})
                return
            result = await flows.async_configure(flow_id)
        except UnknownFlow:
            connection.send_result(msg["id"], {"state": "failed", "reason": "gone"})
            return
    state = _sign_in_state(result)
    if context.get("source") == SOURCE_REAUTH and state["state"] != "waiting":
        _settle_reauth(hass, context["entry_id"], state["state"] == "done")
    connection.send_result(msg["id"], state)


def _settle_reauth(hass: HomeAssistant, entry_id: str, signed_in: bool) -> None:
    """The button's reauth has ended: Home Assistant's own reauth for the entry goes once signed in, and a failed
    sign-in leaves a lapsed account with Home Assistant's re-authenticate card, as before the press."""
    flows = hass.config_entries.flow
    others = [
        f
        for f in flows.async_progress_by_handler(DOMAIN, match_context={"source": SOURCE_REAUTH})
        if f["context"].get("entry_id") == entry_id
    ]
    if signed_in:
        for flow in others:
            flows.async_abort(flow["flow_id"])
    elif not others and (entry := hass.config_entries.async_get_entry(entry_id)) is not None:
        account = hass.data.get(ACCOUNT)
        if account is not None and account.state == SIGNED_OUT:
            entry.async_start_reauth(hass)


def _sign_in_state(result: Mapping[str, Any]) -> dict[str, Any]:
    kind = result["type"]
    if kind == FlowResultType.SHOW_PROGRESS:
        place = result.get("description_placeholders") or {}
        url = place.get("link")
        parts = urlsplit(url) if isinstance(url, str) else None
        if parts is None or parts.scheme not in ("http", "https") or not parts.hostname:
            url = None  # the page opens only a web address; the code is still shown
        return {"state": "waiting", "flow_id": result["flow_id"], "url": url, "code": place.get("code")}
    if kind == FlowResultType.CREATE_ENTRY:
        return {"state": "done"}
    if kind == FlowResultType.ABORT:
        reason = result.get("reason")
        return {"state": "done"} if reason == "reauth_successful" else {"state": "failed", "reason": reason}
    return {"state": "failed", "reason": next(iter((result.get("errors") or {}).values()), "cannot_connect")}


@callback
def async_setup(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_account)
    websocket_api.async_register_command(hass, ws_unlink)
    websocket_api.async_register_command(hass, ws_sign_in)
