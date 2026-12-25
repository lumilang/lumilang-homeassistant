"""The local broker (HA-62): MQTT that HA serves itself, so a panel needs no broker add-on. An optional feature.

Over a WebSocket on HA's own port always, and over plain TCP on the LAN once the owner turns it on (`async_enable_tcp`).
The broker is our own (wslink_broker.py, mqtt_codec.py). Anything wrong with it, for any cause, is
`ws=off` with a reason and one repair; the route stays unregistered and the rest of the integration loads as before.
"""  # @req HA-62

from __future__ import annotations

from dataclasses import dataclass
import errno
import hashlib
import hmac
import importlib
import ipaddress
import logging
import secrets as rng
from typing import Any

from homeassistant.components import network
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey

from . import relay
from .const import CONF_LOGIN, DOMAIN

_LOGGER = logging.getLogger(__name__)
PATH = "/api/lumilang/mqtt"
SECRET_BYTES = 24
REMOVED_MAX = 64  # revoked logins remembered; the oldest are forgotten, and strike again
WS_UNAVAILABLE = "ws_unavailable"
TCP_UNAVAILABLE = "local_broker_unavailable"
REASON_MAX = 300
TCP_PORT = 1883
# TCP started or stopped: the LAN announcement follows (discovery_lan)
SIGNAL_CHANGED = f"{DOMAIN}_local_broker_changed"


async def async_lan_addresses(hass: HomeAssistant) -> list[str]:
    """The private IPv4 addresses of the adapters HA's network settings enable, the one HA routes by first.

    Never a public, loopback, link-local or tailnet address: a panel on the home Wi-Fi reaches none of those.
    """
    adapters = await network.async_get_adapters(hass)
    found = {
        entry["address"]
        for adapter in adapters
        if adapter["enabled"]
        for entry in adapter["ipv4"]
        if _home(entry["address"])
    }
    try:
        source = await network.async_get_source_ip(hass)
    except (HomeAssistantError, OSError):
        source = ""
    return sorted(found, key=lambda address: (address != source, address))


def _home(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    away = ip.is_loopback or ip.is_link_local or any(ip in net for net in relay.TAILNET_NETS)
    return ip.is_private and not away


class Secrets:
    """A panel's login (its account) to the salted hash of its secret, and the topic id it first signed in with.

    The secret itself is shown once, by `mint`, and kept nowhere. The panel names its topics by its own key's id, not
    its account, so the first login binds that id to the account and every later login must bring the same one.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._store: Store[dict[str, list[str]]] = Store(hass, 1, f"{DOMAIN}.wslink", private=True)
        self._hashes: dict[str, tuple[bytes, bytes]] = {}
        self._bound: dict[str, str] = {}
        self._keys: dict[str, str] = {}  # a LAN-joined login's pairing key: the server proves it (SEC-36)
        # Logins revoked with their panel, newest last: a panel still switched on keeps trying them (REMOVED_MAX kept).
        self._removed_store: Store[list[str]] = Store(hass, 1, f"{DOMAIN}.wslink_removed", private=True)
        self._removed: dict[str, None] = {}
        self._decoy = (rng.token_bytes(16), rng.token_bytes(32))

    async def async_load(self) -> None:
        stored = await self._store.async_load() or {}
        self._hashes = {pid: (bytes.fromhex(row[0]), bytes.fromhex(row[1])) for pid, row in stored.items()}
        self._bound = {pid: row[2] for pid, row in stored.items() if len(row) > 2}
        self._keys = {pid: row[3] for pid, row in stored.items() if len(row) > 3}
        self._removed = dict.fromkeys(await self._removed_store.async_load() or [])

    def _rows(self) -> dict[str, list[str]]:
        return {
            pid: [s.hex(), h.hex(), *([self._bound[pid]] if pid in self._bound else [])]
            + ([self._keys[pid]] if pid in self._bound and pid in self._keys else [])
            for pid, (s, h) in self._hashes.items()
        }

    async def _async_save(self) -> None:
        await self._store.async_save(self._rows())

    def bind(self, account: str, client_id: str) -> bool:
        """Whether this account may use this topic id: its bound one, or at its first login one nobody holds."""
        bound = self._bound.get(account)
        if bound is None and account in self._hashes and client_id and not self._taken(account, client_id):
            self._bound[account] = client_id
            self._store.async_delay_save(self._rows, 0)
            return True
        return bound == client_id

    def _taken(self, account: str, client_id: str) -> bool:
        """Another login's topic id, or a configured panel's that this account did not sign in as."""
        if client_id == account:  # a login named by its panel's own id
            return client_id in self._bound.values()
        if client_id in self._bound.values() or client_id in self._hashes:
            return True
        entry = self._hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, client_id)
        return entry is not None and entry.data.get(CONF_LOGIN) != account

    def bound(self, account: str) -> str | None:
        return self._bound.get(account)

    def held(self, client_id: str) -> bool:
        """A topic id some login or configured panel holds: never a guest's (SEC-36)."""
        if client_id in self._hashes or client_id in self._bound.values():
            return True
        return self._hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, client_id) is not None

    def pairing_key(self, client_id: str) -> str | None:
        """The pairing key of the login bound to this topic id, if it joined on the LAN."""
        return next(
            (self._keys[pid] for pid, bound in self._bound.items() if bound == client_id and pid in self._keys), None
        )

    async def async_mint_paired(self, account: str, client_id: str) -> tuple[str, str]:
        """A new login bound to `client_id` at once, and its pairing key: (secret, key)."""
        secret = await self.async_mint(account)
        self._bound[account] = client_id
        self._keys[account] = rng.token_hex(32)
        await self._async_save()
        return secret, self._keys[account]

    @staticmethod
    def _hash(salt: bytes, secret: str) -> bytes:
        return hashlib.sha256(salt + secret.encode()).digest()

    async def async_mint(self, panel_id: str) -> str:
        """A new secret for this panel, replacing any older one."""
        secret = rng.token_urlsafe(SECRET_BYTES)
        salt = rng.token_bytes(16)
        self._hashes[panel_id] = (salt, self._hash(salt, secret))
        self._bound.pop(panel_id, None)
        self._keys.pop(panel_id, None)
        if panel_id in self._removed:  # installed again under the same id
            del self._removed[panel_id]
            await self._removed_store.async_save(list(self._removed))
        await self._async_save()
        return secret

    async def async_revoke(self, panel_id: str) -> list[str]:
        """Forget every login that is this id or is bound to it; the topic ids they used, to close."""
        gone = [pid for pid in self._hashes if pid == panel_id or self._bound.get(pid) == panel_id]
        closed = [self._bound.get(pid) or pid for pid in gone]
        for pid in gone:
            del self._hashes[pid]
            self._bound.pop(pid, None)
            self._keys.pop(pid, None)
        if gone:
            for pid in gone:
                self._removed.pop(pid, None)
                self._removed[pid] = None
            while len(self._removed) > REMOVED_MAX:
                del self._removed[next(iter(self._removed))]
            await self._removed_store.async_save(list(self._removed))
            await self._async_save()
        return closed

    def removed(self, account: str) -> bool:
        """A login revoked with its panel: refused, but a panel still switched on is no attacker (no strike)."""
        return account in self._removed

    def verify(self, panel_id: str, secret: str | None) -> bool:
        """Constant time, and the same work for an id nobody holds."""
        salt, digest = self._hashes.get(panel_id) or self._decoy
        ok = hmac.compare_digest(self._hash(salt, secret or ""), digest)
        return ok and panel_id in self._hashes


@dataclass
class WsLinkState:
    """What setup found: the link and its secrets, or why there is none."""

    secrets: Secrets
    settings: Store[dict[str, Any]]
    link: Any = None  # wslink_broker.Link when on
    reason: str = ""
    tcp_reason: str = ""  # why TCP is off although it was turned on

    @property
    def on(self) -> bool:
        return self.link is not None


WSLINK: HassKey[WsLinkState] = HassKey(f"{DOMAIN}_wslink")


async def async_setup(hass: HomeAssistant) -> None:
    secrets = Secrets(hass)
    await secrets.async_load()
    settings: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.local_broker", private=True)
    state = hass.data[WSLINK] = WsLinkState(secrets, settings)
    link = None
    try:
        # The import is blocking and runs the broker module: any failure there is `ws=off`, never an error.
        mod = await hass.async_add_import_executor_job(importlib.import_module, f"{__package__}.wslink_broker")
        link = mod.Link(hass, secrets)
        await link.async_start()
        hass.http.register_view(mod.LinkView(link))
    except Exception as err:  # ImportError, a SyntaxError on an older Python, a half-applied patch, a start that fails
        if link is not None:
            await link.async_stop()  # started, then the route failed: no broker left running without one
        state.reason = f"{type(err).__name__}: {err}"[:REASON_MAX]
        _LOGGER.warning("WebSocket link unavailable: %s", state.reason)
        ir.async_create_issue(
            hass,
            DOMAIN,
            WS_UNAVAILABLE,
            is_fixable=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=WS_UNAVAILABLE,
            translation_placeholders={"reason": state.reason},
        )
        return
    state.link = link
    ir.async_delete_issue(hass, DOMAIN, WS_UNAVAILABLE)
    if (wanted := await settings.async_load()) and wanted.get("tcp"):
        await _async_start_tcp(hass, state, int(wanted.get("port", TCP_PORT)))


async def _async_start_tcp(hass: HomeAssistant, state: WsLinkState, port: int) -> str:
    """Listen on the LAN addresses at `port`; "" when listening, else the error key (also raised as one repair)."""
    addresses = await async_lan_addresses(hass)
    error = reason = "" if addresses else "no_lan_address"
    if addresses:
        try:
            await state.link.async_start_tcp(addresses, port)
        except OSError as err:
            error = "port_in_use" if err.errno == errno.EADDRINUSE else "cannot_listen"
            reason = f"{type(err).__name__}: {err}"[:REASON_MAX]
    state.tcp_reason = reason
    if not error:
        ir.async_delete_issue(hass, DOMAIN, TCP_UNAVAILABLE)
        return ""
    _LOGGER.warning("local broker not listening on port %s: %s", port, state.tcp_reason)
    ir.async_create_issue(
        hass,
        DOMAIN,
        TCP_UNAVAILABLE,
        is_fixable=False,
        severity=ir.IssueSeverity.ERROR,
        translation_key=f"{TCP_UNAVAILABLE}_{error}",
        translation_placeholders={"port": str(port), "reason": state.tcp_reason},
    )
    return error


async def async_enable_tcp(hass: HomeAssistant, port: int) -> str:
    """The owner turns the local broker on: kept for every start; "" when it listens, else the error key."""
    state = hass.data.get(WSLINK)
    if state is None or not state.on:
        return "unavailable"
    old = state.link.tcp_port
    if old == port:
        return ""
    await state.link.async_stop_tcp()
    error = await _async_start_tcp(hass, state, port)
    if error and old:  # the panels on the old port stay connected
        await _async_start_tcp(hass, state, old)
    async_dispatcher_send(hass, SIGNAL_CHANGED)
    if not error:
        await state.settings.async_save({"tcp": True, "port": port})
    return error


async def async_disable_tcp(hass: HomeAssistant) -> None:
    if (state := hass.data.get(WSLINK)) and state.on:
        await state.link.async_stop_tcp()
        async_dispatcher_send(hass, SIGNAL_CHANGED)
        await state.settings.async_save({"tcp": False})
        ir.async_delete_issue(hass, DOMAIN, TCP_UNAVAILABLE)


def tcp_uri(hass: HomeAssistant) -> str | None:
    """The local broker over TCP as a panel dials it, at the address HA routes by; None when it does not listen."""
    state = hass.data.get(WSLINK)
    if state is None or not state.on or not state.link.tcp_port:
        return None
    return f"mqtt://{state.link.tcp_addresses[0]}:{state.link.tcp_port}"


async def async_stop(hass: HomeAssistant, _event: Any = None) -> None:
    if (state := hass.data.get(WSLINK)) and state.link:
        await state.link.async_stop()


async def async_revoke(hass: HomeAssistant, panel_id: str) -> None:
    """A removed panel: its secret is forgotten and its live connection ends at once, so its next login is refused."""
    if state := hass.data.get(WSLINK):
        if state.link:
            for client_id in {panel_id, *await state.secrets.async_revoke(panel_id)}:
                await state.link.async_close(client_id)
                state.link.forget(client_id)
        else:
            await state.secrets.async_revoke(panel_id)


def status(hass: HomeAssistant) -> dict[str, Any]:
    """The health line: `ws=on` or `ws=off` with its reason; nothing secret."""
    state = hass.data.get(WSLINK)
    if state is None or not state.on:
        return {"ws": "off", "reason": state.reason if state else "not set up"}
    tcp = (
        {"tcp": "on", "addresses": state.link.tcp_addresses, "port": state.link.tcp_port}
        if state.link.tcp_port
        else {"tcp": "off", "tcp_reason": state.tcp_reason}
    )
    return {"ws": "on", "reason": "", "live": sorted(state.link.live), **tcp}
