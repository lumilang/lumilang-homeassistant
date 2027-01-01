"""The broker panels reach (HA-62): MQTT over a WebSocket on Home Assistant's own HTTP server, and no port of its own.

The route is `PATH` on HA's aiohttp app, so the broker adds no listening socket to the machine. It serves every panel in
this process and has no way out to another broker: whether Home Assistant's MQTT integration is set up changes nothing,
and no panel's message reaches the person's own MQTT server (HA-109).

Anything wrong with the broker, for any cause, is `ws=off` with a reason and one repair; the route stays
unregistered and the rest of the integration loads as before.
"""  # @req HA-62 @req HA-109

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import importlib
import ipaddress
import logging
import secrets as rng
from typing import Any

from homeassistant.components import network
from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey

from . import relay
from .const import CONF_LOGIN, CONF_PANEL_ID, CONF_TRANSPORT, DOMAIN, INSTALLS_KEY, TRANSPORT_HA, TRANSPORT_WS

_LOGGER = logging.getLogger(__name__)
PATH = "/api/lumilang/mqtt"
SUBPROTOCOL = "mqtt"
SERVER_HEADER = "X-LumiLang-Server"  # this server's public id, by which it knows its own route behind a proxy
SECRET_BYTES = 24
WS_UNAVAILABLE = "ws_unavailable"
REASON_MAX = 300


async def async_lan_addresses(hass: HomeAssistant, all_adapters: bool = False) -> list[str]:
    """The private IPv4 addresses of the adapters HA's network settings enable (or of all), the one HA routes by first.

    Never a public, loopback, link-local or tailnet address: a panel on the home Wi-Fi reaches none of those.
    """
    adapters = await network.async_get_adapters(hass)
    found = {
        entry["address"]
        for adapter in adapters
        if adapter["enabled"] or all_adapters
        for entry in adapter["ipv4"]
        if home_address(entry["address"])
    }
    try:
        source = await network.async_get_source_ip(hass)
    except (HomeAssistantError, OSError):
        source = ""
    return sorted(found, key=lambda address: (address != source, address))


def home_address(address: str) -> bool:
    ip = ipaddress.ip_address(address)
    away = ip.is_loopback or ip.is_link_local or any(ip in net for net in relay.TAILNET_NETS)
    return ip.is_private and not away


async def async_ws_uri(hass: HomeAssistant) -> str | None:
    """The plain address an install link writes into a panel; None when there is none. A link carries no certificate
    check, so an HTTPS-only Home Assistant takes panels by their code alone (endpoints.py)."""
    api = hass.config.api
    if api is None or api.use_ssl:
        return None
    addresses = await async_lan_addresses(hass)
    return f"ws://{addresses[0]}:{api.port}{PATH}" if addresses else None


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
        self._next: dict[str, tuple[bytes, bytes]] = {}  # a renewed secret its panel has not signed in with yet
        self._decoy = (rng.token_bytes(16), rng.token_bytes(32))

    async def async_load(self) -> None:
        stored = await self._store.async_load() or {}
        self._hashes = {pid: (bytes.fromhex(row[0]), bytes.fromhex(row[1])) for pid, row in stored.items()}
        self._bound = {pid: row[2] for pid, row in stored.items() if len(row) > 2}
        self._keys = {pid: row[3] for pid, row in stored.items() if len(row) > 3 and row[3]}
        self._next = {
            pid: (bytes.fromhex(row[4]), bytes.fromhex(row[5])) for pid, row in stored.items() if len(row) > 5
        }

    def _rows(self) -> dict[str, list[str]]:
        rows = {}
        for pid, (salt, digest) in self._hashes.items():
            rows[pid] = row = [salt.hex(), digest.hex()]
            if pid in self._bound:
                row.append(self._bound[pid])
                if pid in self._next:
                    row += [self._keys.get(pid, ""), *(part.hex() for part in self._next[pid])]
                elif pid in self._keys:
                    row.append(self._keys[pid])
        return rows

    async def _async_save(self) -> None:
        await self._store.async_save(self._rows())

    def bind(self, account: str, client_id: str) -> bool:
        """Whether this account may use this topic id: its bound one, or at its first login one nobody holds."""
        bound = self._bound.get(account)
        if bound is None:
            self._release(account, client_id)
        if bound is None and account in self._hashes and client_id and not self._taken(account, client_id):
            self._bound[account] = client_id
            self._store.async_delay_save(self._rows, 0)
            return True
        return bound == client_id

    def _release(self, account: str, client_id: str) -> None:
        """An install link's board that never finished, now here with a later link: the first link lets go of its id."""
        installs = self._hass.data.get(INSTALLS_KEY)
        holder = next((one for one, bound in self._bound.items() if bound == client_id), None)
        if installs is not None and holder is not None and installs.outdates(account, holder):
            del self._bound[holder]

    def _taken(self, account: str, client_id: str) -> bool:
        """Another login's topic id, or a configured panel's that this account did not sign in as."""
        if client_id == account:  # a login named by its panel's own id
            return client_id in self._bound.values()
        if client_id in self._bound.values() or client_id in self._hashes:
            return True
        entry = self._entry(client_id)
        return entry is not None and entry.data.get(CONF_LOGIN) != account

    def _entry(self, client_id: str) -> ConfigEntry | None:
        """The entry of an added panel; an ignored one is not added, and may still show its code."""
        entry = self._hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, client_id)
        return None if entry is None or entry.source == SOURCE_IGNORE else entry

    def bound(self, account: str) -> str | None:
        return self._bound.get(account)

    def held(self, client_id: str) -> bool:
        """A topic id some login or configured panel holds: never a guest's (SEC-36)."""
        if client_id in self._hashes or client_id in self._bound.values():
            return True
        return self._entry(client_id) is not None

    def may_pair_again(self, client_id: str) -> bool:
        """An added board's id, whose code may give its entry a new login; never a browser's or a fleet broker's."""
        entry = self._entry(client_id)
        kind = entry.data.get(CONF_TRANSPORT, TRANSPORT_HA) if entry is not None else None
        return kind in (TRANSPORT_WS, TRANSPORT_HA) and CONF_PANEL_ID in entry.data

    def pairing_key(self, client_id: str) -> str | None:
        """The pairing key of the login bound to this topic id, if it joined on the LAN."""
        return next(
            (self._keys[pid] for pid, bound in self._bound.items() if bound == client_id and pid in self._keys), None
        )

    async def async_mint_paired(self, account: str, client_id: str, key: str) -> str:
        """A new login's secret, bound at once to `client_id` and to the pairing key both sides derived."""
        secret = await self.async_mint(account)
        self._bound[account] = client_id
        self._keys[account] = key
        await self._async_save()
        return secret

    async def async_only(self, account: str, client_id: str) -> None:
        """The panel paired again: this login is its one from now on, any older one bound to it ends."""
        if older := [one for one, bound in self._bound.items() if bound == client_id and one != account]:
            for other in older:
                self._drop(other)
            await self._async_save()

    async def async_prune(self) -> None:
        """End the login of a panel that joined with its code but has no entry: Home Assistant stopped in between."""
        used = {entry.data.get(CONF_LOGIN) for entry in self._hass.config_entries.async_entries(DOMAIN)}
        if left := [account for account in self._keys if account not in used]:
            for account in left:
                self._drop(account)
            await self._async_save()

    async def async_renew(self, account: str) -> str | None:
        """A second secret for a login others may have seen (an install link's); the first one ends when the panel
        signs in with this one."""
        if account not in self._hashes:
            return None
        secret, salt = rng.token_urlsafe(SECRET_BYTES), rng.token_bytes(16)
        self._next[account] = (salt, self._hash(salt, secret))
        await self._async_save()
        return secret

    def _drop(self, account: str) -> None:
        for held in (self._hashes, self._bound, self._keys, self._next):
            held.pop(account, None)

    @staticmethod
    def _hash(salt: bytes, secret: str) -> bytes:
        return hashlib.sha256(salt + secret.encode()).digest()

    async def async_mint(self, panel_id: str) -> str:
        """A new secret for this panel, replacing any older one."""
        secret = rng.token_urlsafe(SECRET_BYTES)
        salt = rng.token_bytes(16)
        self._hashes[panel_id] = (salt, self._hash(salt, secret))
        for held in (self._bound, self._keys, self._next):
            held.pop(panel_id, None)
        await self._async_save()
        return secret

    async def async_revoke(self, panel_id: str) -> list[str]:
        """Forget every login that is this id or is bound to it; the topic ids they used, to close."""
        gone = [pid for pid in self._hashes if pid == panel_id or self._bound.get(pid) == panel_id]
        closed = [self._bound.get(pid) or pid for pid in gone]
        for pid in gone:
            self._drop(pid)
        if gone:
            await self._async_save()
        return closed

    def verify(self, panel_id: str, secret: str | None) -> bool:
        """Constant time, and the same work for an id nobody holds."""
        salt, digest = self._hashes.get(panel_id) or self._decoy
        ok = hmac.compare_digest(self._hash(salt, secret or ""), digest)
        if (renewed := self._next.get(panel_id)) and hmac.compare_digest(
            self._hash(renewed[0], secret or ""), renewed[1]
        ):
            self._hashes[panel_id] = self._next.pop(panel_id)  # the panel has it: the one others may know ends here
            self._store.async_delay_save(self._rows, 0)
            return True
        return ok and panel_id in self._hashes


@dataclass
class WsLinkState:
    """What setup found: the link and its secrets, or why there is none."""

    secrets: Secrets
    link: Any = None  # wslink_broker.Link when on
    reason: str = ""

    @property
    def on(self) -> bool:
        return self.link is not None


WSLINK: HassKey[WsLinkState] = HassKey(f"{DOMAIN}_wslink")


async def async_setup(hass: HomeAssistant) -> None:
    secrets = Secrets(hass)
    await secrets.async_load()
    state = hass.data[WSLINK] = WsLinkState(secrets)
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
    return {"ws": "on", "reason": "", "live": sorted(state.link.live)}
