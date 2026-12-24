"""Install links (docs/api.md §2): a one-time link the install page reads, so nobody types a broker or an id.

HA picks the panel's id (random, `dfp_` + 16 hex, also its broker username) and a random 128-bit claim. On the
Mosquitto add-on it adds that panel a broker login through the Supervisor's add-on options: a login of the
broker only, which cannot sign in to Home Assistant. The link carries the broker, the login and the claim to
the install page, which writes them into mqtt-link's `keep`. HA keeps only a hash of the claim.

The panel proves it was installed from the link: on each broker connect, after its retained announce, it
publishes the same announce NOT retained with `"claim"`. HA reads claims only from non-retained announces
(a retained one could have been left by anyone), compares hashes in constant time, adopts once (no discovery
card) and only then acknowledges on `disp/<id>/dn/claim`; an adopted panel's matching claim is acknowledged
again, as the panel resends until it hears one. A link nobody used expires at exp + 2 h, with its login.

Every login HA adds is tracked from before it exists until the add-on's options no longer hold it, and
reconciled after start and after every change, so an interrupted add or a failed removal is put right later.

With the local broker on (wslink.py, HA-63) the link names it instead: HA mints the login in its own store, nothing
restarts, and the claim is heard and answered on that broker.

The panel announces under its own key's id and signs in with the account the link gave it (`announce.account`), so
a reservation is looked up by that account.

Residual risk, stated in docs/api.md: the add-on has no per-topic ACL, so any login on it, a panel's
included, reaches every topic on that broker, as any device on a shared broker does.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from typing import Any
from urllib.parse import urlsplit

from homeassistant import config_entries
from homeassistant.components import persistent_notification, websocket_api
from homeassistant.components.network import async_get_source_ip
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.helpers.hassio import is_hassio
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import fingerprint, messages, wslink
from .const import (
    ANNOUNCE_SUB,
    CONF_LOGIN,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    INSTALL_PAGE,
    INSTALLS_KEY,
    TOPIC_ROOT,
    TRANSPORT_HA,
    TRANSPORT_WS,
)
from .designs import DESIGNS, board_ref
from .messages import send_translated

_LOGGER = logging.getLogger(__name__)
INSTALLS: HassKey[Installs] = HassKey(INSTALLS_KEY)
LINK_S = 30 * 60  # the page refuses a link past this
ADOPT_S = LINK_S + 2 * 3600  # a board may claim this long after the link was made (an install takes a while)
ADDON_SLUG = "core_mosquitto"
ADDON_HOSTS = ("core-mosquitto", "core_mosquitto", "addon_core_mosquitto")
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1", *ADDON_HOSTS)
PANEL_PREFIX = "dfp_"
BOARD_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
CLAIM_BYTES = 16  # 128 bits: 22 base64url characters; the panel keeps at most 47 (MQTT_LINK_CLAIM_MAX)
CLAIM = vol.All(str, vol.Match(r"^[A-Za-z0-9_-]{1,47}$"))
DN_CLAIM = "dn/claim"
MQTT_CONNECTION_STATE = "mqtt_connection_state"  # HA's MQTT signal (mqtt.async_subscribe_connection_status)


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def claim_hash(claim: str) -> str:
    """All HA keeps of a claim: enough to recognise it, not to make one."""
    return hashlib.sha256(claim.encode()).hexdigest()


@dataclass
class Reservation:
    """A panel id an install link holds until its board claims it, or the link runs out."""

    panel_id: str
    name: str
    area_id: str | None
    design_id: str | None
    board: Any
    made: float
    claim_hash: str
    login: bool = False  # a broker login was added for panel_id
    replaces: str | None = None  # the panel id this board takes over from
    builtin: bool = False  # the login is the local broker's (wslink.Secrets), not the add-on's

    @property
    def expires(self) -> float:
        return self.made + LINK_S

    @property
    def adoptable_until(self) -> float:
        return self.made + ADOPT_S


class RollbackFailed(HomeAssistantError):
    """A login went into the add-on's options, its restart failed, and taking it out again failed too."""


class AddonLogins:
    """The Mosquitto add-on's own logins (its options' `logins`), through the Supervisor; not HA users.

    One read-modify-write at a time: each change re-reads the options, keeps every other login and option as
    it found them, and writes once.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.lock = asyncio.Lock()

    def _manager(self) -> Any:
        from homeassistant.components.hassio import AddonManager

        return AddonManager(self.hass, _LOGGER, "Mosquitto broker", ADDON_SLUG)

    async def _options(self, manager: Any) -> dict[str, Any] | None:
        """The running add-on's options, or None when there is no running add-on to add logins on."""
        info = await manager.async_get_addon_info()
        if info.state.value != "running" or not isinstance(info.options.get("logins"), list):
            return None
        return dict(info.options)

    async def async_add(self, username: str, password: str) -> str:
        """Add a login: `added`, `taken` (the add-on has that name: nothing changes) or `unavailable`."""
        if not is_hassio(self.hass):
            return "unavailable"
        async with self.lock:
            manager = self._manager()
            try:
                options = await self._options(manager)
            except HomeAssistantError:
                return "unavailable"
            if options is None:
                return "unavailable"
            if any(login.get("username") == username for login in options["logins"]):
                return "taken"
            await manager.async_set_addon_options(
                {**options, "logins": [*options["logins"], {"username": username, "password": password}]}
            )
            try:
                await manager.async_restart_addon()  # the add-on reads its logins as it starts
            except HomeAssistantError as err:
                try:  # a login the broker never took is no login: out again, re-reading what is there now
                    now = await self._options(manager) or options
                    kept = [login for login in now["logins"] if login.get("username") != username]
                    await manager.async_set_addon_options({**now, "logins": kept})
                except HomeAssistantError as rollback:
                    raise RollbackFailed(
                        messages.english("rollback_failed", error=err, rollback=rollback),
                        translation_domain=DOMAIN,
                        translation_key="rollback_failed",
                        translation_placeholders={"error": str(err), "rollback": str(rollback)},
                    ) from rollback
                raise
            return "added"

    async def async_names(self) -> set[str] | None:
        """The logins the add-on's options hold now; None when that can't be read."""
        if not is_hassio(self.hass):
            return None
        try:
            options = await self._options(self._manager())
        except HomeAssistantError:
            return None
        return None if options is None else {str(login.get("username")) for login in options["logins"]}

    async def async_remove(self, usernames: set[str], restart: bool) -> None:
        """Take logins out of the options; `restart` makes it take effect now (else at the next restart)."""
        async with self.lock:
            manager = self._manager()
            options = await self._options(manager)
            if options is None:
                raise messages.error("mosquitto_not_running")
            kept = [login for login in options["logins"] if login.get("username") not in usernames]
            if len(kept) != len(options["logins"]):
                await manager.async_set_addon_options({**options, "logins": kept})
            if restart:
                await manager.async_restart_addon()


@dataclass
class _Data:
    reserved: dict[str, Reservation] = field(default_factory=dict)
    logins: list[str] = field(default_factory=list)  # logins HA added, until the add-on's options drop them
    adopted: dict[str, str] = field(default_factory=dict)  # panel id -> the hash of the claim it was adopted with
    restart_pending: bool = False  # a revocation's options were written but the restart failed
    revoke_pending: list[str] = field(default_factory=list)  # logins to remove WITH a restart (revocations)


class Installs:
    """Reservations by panel id, the logins HA made, and the claim subscription; persisted across restarts."""

    def __init__(self, hass: HomeAssistant, logins: AddonLogins | None = None, page: str | None = None) -> None:
        self.hass = hass
        self.page = page or INSTALL_PAGE
        self.logins = logins or AddonLogins(hass)
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.installs", private=True)
        self.data = _Data()
        self._timers: dict[str, Callable[[], None]] = {}
        self._claim_locks: dict[str, asyncio.Lock] = {}
        self._reconcile_lock = asyncio.Lock()
        self._unsub_claims: Callable[[], None] | None = None
        self._claims_client: Any = None
        self._unsubs: list[Callable[[], None]] = []
        self._local_heard: Callable[[str, bytes, bool], None] | None = None

    @property
    def reserved(self) -> dict[str, Reservation]:
        return self.data.reserved

    async def async_load(self) -> None:
        """Read what was pending; expire, reconcile and listen once HA has started, never in its bootstrap."""
        stored = await self._store.async_load() or {}
        self.data = _Data(
            {r["panel_id"]: Reservation(**r) for r in stored.get("reserved", [])},
            list(stored.get("logins", [])),
            dict(stored.get("adopted", {})),
            bool(stored.get("restart_pending", False)),
            list(stored.get("revoke_pending", [])),
        )
        for r in self.reserved.values():
            self._schedule(r)
        self._unsubs.append(async_dispatcher_connect(self.hass, MQTT_CONNECTION_STATE, self._on_mqtt_state))

        async def started(_hass: HomeAssistant) -> None:
            self.hass.async_create_background_task(self._async_after_start(), f"{DOMAIN} install links")

        self._unsubs.append(async_at_started(self.hass, started))

    async def _async_after_start(self) -> None:
        await self.async_prune()
        await self.async_reconcile()
        await self._async_listen()

    async def async_unload(self) -> None:
        for unsub in [*self._timers.values(), *self._unsubs]:
            unsub()
        self._timers.clear()
        self._unsubs.clear()
        if self._unsub_claims:
            self._unsub_claims()
            self._unsub_claims = None

    async def _async_save(self) -> None:
        await self._store.async_save(asdict(self.data) | {"reserved": [asdict(r) for r in self.reserved.values()]})

    # --- links ------------------------------------------------------------------------------

    async def async_link(
        self,
        name: str | None = None,
        area_id: str | None = None,
        design_id: str | None = None,
        board: Any = None,
        replace_panel_id: str | None = None,
        detect: bool = False,
    ) -> dict[str, Any]:
        """Reserve a new id, add its broker login if HA can, and make the link."""
        design = self.hass.data[DESIGNS].get(design_id) if design_id else None
        if design_id and design is None:
            raise messages.error("no_design", design_id=design_id)
        if replace_panel_id:
            entry = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, replace_panel_id)
            if entry is None:
                raise messages.error("no_panel_to_replace", panel_id=replace_panel_id)
            if entry.data.get(CONF_TRANSPORT, TRANSPORT_HA) != TRANSPORT_HA:
                raise messages.error("replace_needs_ha_mqtt")
            name = name or entry.title
        local = wslink.tcp_uri(self.hass)
        broker = (local, False) if local else await self._async_broker()
        if broker is None:  # the claim would never be heard
            raise messages.error("install_needs_mqtt")
        if local and replace_panel_id:
            raise messages.error("replace_needs_ha_mqtt")
        board = self._board(board) if board is not None else (design or {}).get("board")
        claim = _b64(secrets.token_bytes(CLAIM_BYTES))
        password = _b64(secrets.token_bytes(24))
        panel_id, added = await self._async_new_login(password, broker[1])
        if local:
            password = await self.hass.data[wslink.WSLINK].secrets.async_mint(panel_id)
        r = Reservation(panel_id, name or "Display", area_id, design_id, board, time.time(), claim_hash(claim))
        r.replaces, r.login, r.builtin = replace_panel_id, added, bool(local)
        self.reserved[panel_id] = r
        await self._async_save()
        self._schedule(r)
        await self._async_listen()
        token = {
            "v": 1,
            "exp": int(r.expires),
            "id": panel_id,
            "name": r.name,
            "board": r.board,
            **({"detect": True} if detect else {}),  # no board yet: the page installs the probe, then identifies
            "design": (design or {}).get("name"),
            "mqtt": {"uri": broker[0], "id": panel_id, "pass": password if added or local else None, "cn": None},
            "claim": claim,
        }
        return {
            "url": f"{self.page}#t={_b64(json.dumps(token, separators=(',', ':')).encode())}",
            "panel_id": panel_id,
            "expires": int(r.expires),
            "broker": "builtin" if local else "minted" if added else "typed",
            "broker_restart": added,  # adding the login restarted the add-on: MQTT clients reconnected
        }

    def _board(self, board: Any) -> Any:
        """The board a link names: one the install list offers, else a glass or catalogue id as a design has."""
        if isinstance(board, str) and (offered := fingerprint.install_board(board)):
            return offered
        if isinstance(board, str) and BOARD_ID.fullmatch(board):
            return board  # a board of the fleet API's list: the install page says whether it can install it
        return board_ref(board)

    async def _async_new_login(self, password: str, addon: bool) -> tuple[str, bool]:
        """A fresh id, and whether HA added it a login (tracked first, so an interrupted add is reconciled)."""
        taken = {e.unique_id for e in self.hass.config_entries.async_entries(DOMAIN)} | set(self.reserved)
        while True:
            panel_id = f"{PANEL_PREFIX}{secrets.token_hex(8)}"
            if panel_id in taken or panel_id in self.data.logins:
                continue
            if not addon:
                return panel_id, False
            self.data.logins.append(panel_id)
            await self._async_save()
            try:
                result = await self.logins.async_add(panel_id, password)
            except RollbackFailed:
                raise  # it may be live: it stays tracked, and reconcile takes it out
            except HomeAssistantError:
                self.data.logins.remove(panel_id)
                await self._async_save()
                raise
            if result == "added":
                return panel_id, True
            self.data.logins.remove(panel_id)
            await self._async_save()
            if result == "unavailable":
                return panel_id, False
            taken.add(panel_id)  # the add-on has that name: never touch it, pick another

    async def async_cancel(self, panel_id: str) -> None:
        r = self.reserved.get(panel_id)
        if r is None:
            raise messages.error("no_install_link", panel_id=panel_id)
        self._drop(r)
        if r.builtin:
            await wslink.async_revoke(self.hass, panel_id)
        if r.login:
            self.data.revoke_pending.append(panel_id)  # a cancelled link may have leaked: revoke at once
        await self._async_save()
        await self.async_reconcile()

    def pending(self) -> list[dict[str, Any]]:
        now = time.time()
        return [
            {"panel_id": r.panel_id, "name": r.name, "area_id": r.area_id, "design_id": r.design_id}
            | {"expires": int(r.expires), "replaces": r.replaces}
            for r in self.reserved.values()
            if now <= r.adoptable_until
        ]

    def is_reserved(self, panel_id: str | None) -> bool:
        return panel_id in self.reserved

    async def async_prune(self, _now: Any = None) -> None:
        """Drop links nobody used in time. Their logins go at the broker's next restart for another reason: an
        expiry never restarts it. An existing panel a link would replace stays as it is."""
        now = time.time()
        expired = [r for r in self.reserved.values() if r.adoptable_until < now]
        for r in expired:
            self._drop(r)
            if r.builtin:
                await wslink.async_revoke(self.hass, r.panel_id)
        if expired:
            await self._async_save()
            await self.async_reconcile()

    def _drop(self, r: Reservation) -> None:
        self.reserved.pop(r.panel_id, None)
        if unsub := self._timers.pop(r.panel_id, None):
            unsub()

    def _schedule(self, r: Reservation) -> None:
        if old := self._timers.pop(r.panel_id, None):
            old()
        when = datetime.fromtimestamp(r.adoptable_until, dt_util.UTC)
        self._timers[r.panel_id] = async_track_point_in_time(self.hass, self.async_prune, when)

    async def async_revoke(self, panel_id: str, login: str | None) -> None:
        """A removed panel: its claim is forgotten and its login taken out at once, with a restart."""
        self.data.adopted.pop(panel_id, None)
        if login:  # a claim is kept under the account the panel signed in with
            self.data.adopted.pop(login, None)
        if login and login in self.data.logins:
            self.data.revoke_pending.append(login)
        await self._async_save()
        await self.async_reconcile()

    async def async_reconcile(self) -> None:
        """Take out every login HA added that nothing needs (with a restart when one is a revocation, else
        batched into the next restart), retry a failed restart, and stop tracking what the options dropped."""
        async with self._reconcile_lock:
            needed = {r.panel_id for r in self.reserved.values() if r.login}
            needed |= {
                e.data[CONF_LOGIN] for e in self.hass.config_entries.async_entries(DOMAIN) if e.data.get(CONF_LOGIN)
            }
            stale = set(self.data.logins) - needed
            revoke = bool(set(self.data.revoke_pending) & stale) or self.data.restart_pending
            if stale or revoke:
                try:
                    await self.logins.async_remove(stale, restart=revoke)
                except HomeAssistantError as err:
                    # Options written but not restarted, or nothing written: either way, again next time.
                    self.data.restart_pending = self.data.restart_pending or revoke
                    _LOGGER.warning("broker logins not removed yet (will retry): %s", err)
                    await self._async_save()
                    return
                self.data.restart_pending = False
            names = await self.logins.async_names()
            if names is not None:  # tracking stops only once the add-on's options confirm it
                self.data.logins = [login for login in self.data.logins if login in names or login in needed]
                self.data.revoke_pending = [login for login in self.data.revoke_pending if login in self.data.logins]
            await self._async_save()

    async def _async_broker(self) -> tuple[str, bool] | None:
        """HA's MQTT broker as a panel reaches it, and whether it is the add-on; None: no MQTT entry."""
        entries = self.hass.config_entries.async_entries("mqtt")
        if not entries:
            return None
        data = entries[0].data
        host, port = str(data.get("broker") or ""), int(data.get("port") or 1883)
        tls = bool(data.get("certificate")) or port == 8883
        addon = host in ADDON_HOSTS
        if host in LOCAL_HOSTS:
            host = await _lan_address(self.hass)
        return f"{'mqtts' if tls else 'mqtt'}://{_bracketed(host)}:{port}", addon

    # --- claims -----------------------------------------------------------------------------

    @callback
    def _on_mqtt_state(self, connected: Any) -> None:
        if connected and (self.reserved or self.data.adopted):
            self.hass.async_create_task(self._async_listen())

    def _listen_local(self) -> None:
        """Live announces on the local broker, once: its listeners hear every message a panel sends."""
        state = self.hass.data.get(wslink.WSLINK)
        if self._local_heard is not None or state is None or not state.on:
            return
        from paho.mqtt.client import topic_matches_sub

        def heard(topic: str, payload: bytes, retain: bool) -> None:
            if not retain and topic_matches_sub(ANNOUNCE_SUB, topic):
                text = payload.decode("utf8", "replace")
                self.hass.async_create_task(self.async_claim(topic.split("/")[1], text, TRANSPORT_WS))

        self._local_heard = heard
        state.link.listeners.append(heard)

    async def _async_listen(self) -> None:
        """Subscribe to live announces once MQTT is up, and again after its entry reloads (a new client)."""
        from homeassistant.components import mqtt

        self._listen_local()
        if not self.hass.config_entries.async_entries("mqtt") or mqtt.DATA_MQTT not in self.hass.data:
            return  # the connection-state signal calls this again
        if not mqtt.is_connected(self.hass):
            return
        client = self.hass.data[mqtt.DATA_MQTT].client
        if self._unsub_claims and self._claims_client is client:
            return
        self._unsub_claims, self._claims_client = None, client

        @callback
        def received(msg: Any) -> None:
            if msg.retain:  # anyone could have left a retained announce: claims come live only
                return
            payload = msg.payload if isinstance(msg.payload, str) else msg.payload.decode("utf8", "replace")
            self.hass.async_create_task(self.async_claim(msg.topic.split("/")[1], payload))

        self._unsub_claims = await mqtt.async_subscribe(self.hass, ANNOUNCE_SUB, received, qos=1)

    async def async_claim(self, panel_id: str, payload: str, transport: str = TRANSPORT_HA) -> bool:
        """A live announce that may carry a claim: adopt (or re-acknowledge) when it matches, else nothing.

        `panel_id` is the topic's id; the reservation is the link's id, which the panel signs in with (`account`).
        One claim per id at a time; the reservation is used up and the ack sent only once adoption succeeded.
        """
        try:
            announce = json.loads(payload)
            claim = CLAIM(announce.get("claim")) if isinstance(announce, dict) else None
        except (ValueError, vol.Invalid):
            return False
        if claim is None or announce.get("id") != panel_id:
            return False
        account = announce.get("account")
        key = account if isinstance(account, str) and account.startswith(PANEL_PREFIX) else panel_id
        if transport == TRANSPORT_WS and self.hass.data[wslink.WSLINK].secrets.bound(key) != panel_id:
            return False  # on our own broker the account is the login the panel signed in with, not a claim's word
        if key not in self.reserved and key not in self.data.adopted:
            return False  # nothing to claim: no lock is kept for a made-up account
        digest = claim_hash(claim)
        async with self._claim_locks.setdefault(key, asyncio.Lock()):
            if (adopted := self.data.adopted.get(key)) is not None:
                if hmac.compare_digest(adopted, digest):
                    await self._async_ack(panel_id, transport)  # the last ack may have been lost
                    return True
                return False
            r = self.reserved.get(key)
            if r is None or time.time() > r.adoptable_until or not hmac.compare_digest(r.claim_hash, digest):
                return False
            if r.builtin != (transport == TRANSPORT_WS):
                return False  # a claim heard on the other broker than its link named
            announce.pop("claim")
            try:
                await (self._async_take_over(r, announce) if r.replaces else self._async_adopt(r, announce))
            except HomeAssistantError as err:
                _LOGGER.warning("%s could not be adopted: %s", panel_id, err)  # the link stays until it expires
                return False
            self._drop(r)
            self.data.adopted[key] = digest
            await self._async_save()
            await self._async_ack(panel_id, transport)
            return True

    async def _async_ack(self, panel_id: str, transport: str = TRANSPORT_HA) -> None:
        topic, ack = f"{TOPIC_ROOT}/{panel_id}/{DN_CLAIM}", json.dumps({"adopted": True})
        if transport == TRANSPORT_WS:
            await self.hass.data[wslink.WSLINK].link.async_publish(topic, ack.encode(), False, 1)
            return
        from homeassistant.components import mqtt

        await mqtt.async_publish(self.hass, topic, ack, qos=1, retain=False)

    async def _async_adopt(self, r: Reservation, announce: dict[str, Any]) -> None:
        """A new panel from its link: an entry with the link's name, room and design, and no card to confirm."""
        adopt = {"announce": {**announce, "name": r.name}, "area_id": r.area_id, "design_id": r.design_id}
        result = await self.hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_INTEGRATION_DISCOVERY},
            data={
                "adopt": adopt,
                "login": r.panel_id if (r.login or r.builtin) else None,
                "transport": TRANSPORT_WS if r.builtin else TRANSPORT_HA,
            },
        )
        if result.get("type") != "create_entry":
            raise messages.error("panel_not_added_flow", reason=result.get("reason"))
        _notify(self.hass, result["result"].entry_id, r.name, self.hass.data[DESIGNS].get(r.design_id or ""))

    async def _async_take_over(self, r: Reservation, announce: dict[str, Any]) -> None:
        """A replacement board: the old panel's entry, device and entities move to the new id; then the old
        panel's login is revoked, as nothing announces with it any more."""
        entry = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, r.replaces or "")
        if entry is None:
            raise messages.error("replaced_panel_gone", panel_id=r.replaces)
        old = entry.unique_id or ""
        old_login = entry.data.get(CONF_LOGIN)
        devices, entities = dr.async_get(self.hass), er.async_get(self.hass)
        if device := devices.async_get_device({(DOMAIN, old)}):
            devices.async_update_device(device.id, new_identifiers={(DOMAIN, r.panel_id)})
        for ent in er.async_entries_for_config_entry(entities, entry.entry_id):
            if ent.unique_id.startswith(f"{old}_"):
                entities.async_update_entity(ent.entity_id, new_unique_id=r.panel_id + ent.unique_id[len(old) :])
        data = {k: v for k, v in entry.data.items() if k != CONF_LOGIN}
        data |= {CONF_PANEL_ID: r.panel_id, "announce": announce, CONF_TRANSPORT: TRANSPORT_HA}
        if r.login:
            data[CONF_LOGIN] = r.panel_id
        self.hass.config_entries.async_update_entry(entry, unique_id=r.panel_id, data=data)
        await self.hass.config_entries.async_reload(entry.entry_id)
        _notify(self.hass, entry.entry_id, entry.title, None, replaced=True)
        self.data.adopted.pop(old, None)
        if old_login:
            self.data.revoke_pending.append(old_login)
            self.hass.async_create_task(self.async_reconcile())


def _notify(
    hass: HomeAssistant, entry_id: str, name: str, design: dict[str, Any] | None, replaced: bool = False
) -> None:
    """Every adoption says so, whatever the link carried, in HA's language."""

    async def notify() -> None:
        if replaced:
            message = await messages.async_text(hass, "replaced", name=name)
        elif design:
            message = await messages.async_text(hass, "adopted_showing", name=name, design=design["name"])
        else:
            message = await messages.async_text(hass, "adopted", name=name)
        title = await messages.async_text(hass, "adopted_title")
        persistent_notification.async_create(hass, message, title, f"{DOMAIN}_adopted_{entry_id}")

    hass.async_create_task(notify(), eager_start=True)


def _bracketed(host: str) -> str:
    return f"[{host}]" if ":" in host and not host.startswith("[") else host


async def _lan_address(hass: HomeAssistant) -> str:
    """HA's own address on the LAN, which a panel reaches the add-on's broker at."""
    try:
        return await async_get_source_ip(hass)
    except (HomeAssistantError, OSError):
        return urlsplit(hass.config.internal_url or "http://homeassistant.local").hostname or "homeassistant.local"


# --- websocket ------------------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/install/link",
        vol.Optional("name"): vol.All(str, vol.Length(min=1, max=60)),
        vol.Optional("area_id"): str,
        vol.Optional("design_id"): str,
        vol.Optional("board"): vol.Any(str, dict),
        vol.Optional("replace_panel_id"): str,
        vol.Optional("detect"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_link(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    fields = {k: msg[k] for k in ("name", "area_id", "design_id", "board", "replace_panel_id", "detect") if k in msg}
    try:
        link = await hass.data[INSTALLS].async_link(**fields)
    except (HomeAssistantError, vol.Invalid) as err:
        send_translated(connection, msg["id"], "invalid", err)
        return
    connection.send_result(msg["id"], link)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/install/boards", vol.Optional("q"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_boards(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The install dialog's board list: the fleet API's boards through this backend; the service away, only the
    boards built into the panel firmware, said (`source: "builtin"`) and counted.  @req HA-84 @req HA-85"""
    relay = hass.data[fingerprint.SETUP_DATA].relay
    cards = await relay.async_boards(msg.get("q", ""))
    if cards is None:
        boards = fingerprint.builtin_boards(away=relay.base is not None)
        answer = {"boards": boards, "source": "builtin", "failures": relay.failures}
    else:
        answer = {"boards": [r for c in cards if (r := fingerprint.board_from_card(c))], "source": "api"}
    connection.send_result(msg["id"], answer)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/install/cancel", vol.Required("panel_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_cancel(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        await hass.data[INSTALLS].async_cancel(msg["panel_id"])
    except HomeAssistantError as err:
        send_translated(connection, msg["id"], websocket_api.ERR_NOT_FOUND, err)
        return
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/install/pending"})
@websocket_api.require_admin
@callback
def ws_pending(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Links not used yet: for "waiting for a Kitchen panel" on a design's card."""
    connection.send_result(msg["id"], {"pending": hass.data[INSTALLS].pending()})


async def async_setup(hass: HomeAssistant, page: str | None = None) -> None:
    hass.data[INSTALLS] = Installs(hass, page=page)
    await hass.data[INSTALLS].async_load()
    for command in (ws_link, ws_boards, ws_cancel, ws_pending):
        websocket_api.async_register_command(hass, command)
