"""The broker panels reach (HA-62): MQTT over a WebSocket on Home Assistant's own HTTP server, and no port of its own.

The route is `PATH` on HA's aiohttp app, so the broker adds no listening socket to the machine. Behind it sit two
routes, and nobody is asked which: with Home Assistant's MQTT integration set up, panel traffic is relayed to that
broker (wslink_relay.py); without one, this broker serves the panels itself. Either way the integration reads every
message in one place, `wslink_broker.Link.inbound`.

Anything wrong with the broker, for any cause, is `ws=off` with a reason and one repair; the route stays
unregistered and the rest of the integration loads as before.
"""  # @req HA-62 @req HA-105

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
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey

from . import relay
from .const import CONF_LOGIN, CONF_PANEL_ID, DOMAIN

_LOGGER = logging.getLogger(__name__)
PATH = "/api/lumilang/mqtt"
SECRET_BYTES = 24
WS_UNAVAILABLE = "ws_unavailable"
PORT_GONE = "local_broker_port_gone"  # the TCP listener an older version offered is gone; who has to be re-installed
REASON_MAX = 300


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


async def async_ws_uri(hass: HomeAssistant) -> str | None:
    """The endpoint a panel dials, at the address HA routes by; None when no panel on the LAN could reach it.

    A panel speaks MQTT over a plain WebSocket, so an HTTPS-only Home Assistant has no address to give it.
    """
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
        self._decoy = (rng.token_bytes(16), rng.token_bytes(32))

    async def async_load(self) -> None:
        stored = await self._store.async_load() or {}
        self._hashes = {pid: (bytes.fromhex(row[0]), bytes.fromhex(row[1])) for pid, row in stored.items()}
        self._bound = {pid: row[2] for pid, row in stored.items() if len(row) > 2}
        self._keys = {pid: row[3] for pid, row in stored.items() if len(row) > 3}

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
            await self._async_save()
        return closed

    def verify(self, panel_id: str, secret: str | None) -> bool:
        """Constant time, and the same work for an id nobody holds."""
        salt, digest = self._hashes.get(panel_id) or self._decoy
        ok = hmac.compare_digest(self._hash(salt, secret or ""), digest)
        return ok and panel_id in self._hashes


@dataclass
class WsLinkState:
    """What setup found: the link and its secrets, or why there is none."""

    secrets: Secrets
    link: Any = None  # wslink_broker.Link when on
    broker_relay: Any = None  # wslink_relay.Relay when on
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
    mod = await hass.async_add_import_executor_job(importlib.import_module, f"{__package__}.wslink_relay")
    state.broker_relay = mod.Relay(hass, link)
    link.broker_relay = state.broker_relay
    await _async_port_gone(hass, secrets)
    async_at_started(hass, state.broker_relay.async_follow_mqtt)


async def _async_port_gone(hass: HomeAssistant, secrets: Secrets) -> None:
    """An older version could listen on a LAN port; panels installed from a link while it did must be installed again.

    A panel that found Home Assistant on the LAN carries a pairing key and looks for it again by itself, so it
    recovers without anyone's help; a panel from an install link was told one address and never looks.
    """
    settings: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.local_broker", private=True)
    stored = await settings.async_load()
    if stored is None:
        return
    await settings.async_remove()  # its only keys were the listener's; the broker has no setting left
    if not stored.get("tcp"):
        return
    told = sorted(
        entry.title
        for entry in hass.config_entries.async_entries(DOMAIN)
        if (login := entry.data.get(CONF_LOGIN))
        and secrets.bound(login) == entry.data.get(CONF_PANEL_ID)
        and not secrets.pairing_key(entry.data[CONF_PANEL_ID])
    )
    if not told:
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        PORT_GONE,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key=PORT_GONE,
        translation_placeholders={"panels": ", ".join(told)},
    )


async def async_stop(hass: HomeAssistant, _event: Any = None) -> None:
    if (state := hass.data.get(WSLINK)) and state.link:
        if state.broker_relay:
            await state.broker_relay.async_stop()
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
    """The health line: `ws=on` or `ws=off` with its reason, and which route carries the panels; nothing secret."""
    state = hass.data.get(WSLINK)
    if state is None or not state.on:
        return {"ws": "off", "reason": state.reason if state else "not set up"}
    relayed = state.broker_relay is not None and state.broker_relay.on
    return {
        "ws": "on",
        "reason": "",
        "live": sorted(state.link.live),
        "route": "relay" if relayed else "own",
        "relay_reason": "" if relayed or state.broker_relay is None else state.broker_relay.reason,
    }
