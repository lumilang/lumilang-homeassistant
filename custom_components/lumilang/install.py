"""Install links (docs/api.md §2): a one-time link the install page reads, so nobody types a broker or an id.

HA picks a login (random, `dfp_` + 16 hex) and a random 128-bit claim, and mints the login in its own store: it signs in
to the broker inside Home Assistant (wslink.py) and to nothing else. The link carries the address, the login and the
claim to the install page, which writes them into mqtt-link's `keep`. HA keeps only a hash of the claim.

The panel proves it was installed from the link: on each broker connect, after its retained announce, it
publishes the same announce NOT retained with `"claim"`. HA reads claims only from non-retained announces of a panel
signed in with the link's own login, compares hashes in constant time, adopts once (no discovery card) and only then
acknowledges on `disp/<id>/dn/claim`; an adopted panel's matching claim is acknowledged again, as the panel resends
until it hears one. A link nobody used expires at exp + 2 h, with its login.

The panel announces under its own key's id and signs in with the account the link gave it (`announce.account`), so
a reservation is looked up by that account.

A link never names another MQTT broker, and no login is added to one (HA-109). An older version added logins to the
Mosquitto add-on: those are tracked until the add-on's options no longer hold them, and each goes with its panel or its
unused link.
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

from homeassistant import config_entries
from homeassistant.components import persistent_notification, websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar, device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_track_point_in_time
from homeassistant.helpers.hassio import is_hassio
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import discovery_lan, display as displays, fingerprint, messages, wslink
from .const import (
    ANNOUNCE_SUB,
    CONF_ANNOUNCE,
    CONF_LOGIN,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    INSTALL_PAGE,
    INSTALLS_KEY,
    TOPIC_ROOT,
    TRANSPORT_FLEET,
    TRANSPORT_WS,
)
from .designs import DESIGNS, board_ref
from .messages import send_translated
from .transport import read_announce

_LOGGER = logging.getLogger(__name__)
INSTALLS: HassKey[Installs] = HassKey(INSTALLS_KEY)
LINK_S = 30 * 60  # the page refuses a link past this
ADOPT_S = LINK_S + 2 * 3600  # a board may claim this long after the link was made (an install takes a while)
ADDON_SLUG = "core_mosquitto"
PANEL_PREFIX = "dfp_"
BOARD_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
SPEAKS_WS, SPEAKS_MQTT = "ws", "mqtt"  # what a device opening an install link can dial, as it says itself
CLAIM_BYTES = 16  # 128 bits: 22 base64url characters; the panel keeps at most 47 (MQTT_LINK_CLAIM_MAX)
CLAIM = vol.All(str, vol.Match(r"^[A-Za-z0-9_-]{1,47}$"))
DN_CLAIM = "dn/claim"
DN_LOGIN = "dn/login"  # a new password for the panel's own login: the one in the link ends once it is used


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
    login: bool = False  # an older version added an add-on login for panel_id: it goes with the link
    replaces: str | None = None  # the panel id this board takes over from
    builtin: bool = False  # the login is this Home Assistant's own; a link without one is no longer honoured

    @property
    def expires(self) -> float:
        return self.made + LINK_S

    @property
    def adoptable_until(self) -> float:
        return self.made + ADOPT_S


class AddonLogins:
    """The logins an older version added to the Mosquitto add-on's options, through the Supervisor: only taken out.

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
        """The running add-on's options, or None when there is no running add-on."""
        info = await manager.async_get_addon_info()
        if info.state.value != "running" or not isinstance(info.options.get("logins"), list):
            return None
        return dict(info.options)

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
    logins: list[str] = field(default_factory=list)  # an older version's add-on logins, until the options drop them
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
        speaks: list[str] | None = None,
    ) -> dict[str, Any]:
        """Reserve a new login and make the link.

        `speaks` is what the device that will open this link can dial, as it says itself: panel firmware takes a
        WebSocket (`ws`). A device that names only plain MQTT is told plainly that it cannot connect: a link never
        carries the address of another broker.
        """
        design = self.hass.data[DESIGNS].get(design_id) if design_id else None
        if design_id and design is None:
            raise messages.error("no_design", design_id=design_id)
        if replace_panel_id:
            entry = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, replace_panel_id)
            if entry is None:
                raise messages.error("no_panel_to_replace", panel_id=replace_panel_id)
            if entry.data.get(CONF_TRANSPORT, TRANSPORT_WS) == TRANSPORT_FLEET:
                raise messages.error("replace_on_fleet")
            name = name or entry.title
        if speaks and SPEAKS_WS not in speaks:
            raise messages.error("install_needs_websocket")
        state = self.hass.data[wslink.WSLINK]
        uri = await wslink.async_ws_uri(self.hass) if state.on else None
        if uri is None:
            raise messages.error("install_needs_address")
        if board is not None:
            board = self._board(board)
        elif detect:  # a board in the link hides the install page's own chooser (HA-84)
            board = None
        else:
            board = (design or {}).get("board")
        claim = _b64(secrets.token_bytes(CLAIM_BYTES))
        panel_id = self._new_id()
        password = await state.secrets.async_mint(panel_id)
        r = Reservation(
            panel_id,
            name or await self._async_panel_name(area_id, board),
            area_id,
            design_id,
            board,
            time.time(),
            claim_hash(claim),
        )
        r.replaces, r.builtin = replace_panel_id, True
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
            "mqtt": {"uri": uri, "id": panel_id, "pass": password, "cn": None},
            "claim": claim,
        }
        return {
            "url": f"{self.page}#t={_b64(json.dumps(token, separators=(',', ':')).encode())}",
            "panel_id": panel_id,
            "expires": int(r.expires),
            "broker": "builtin",
        }

    async def _async_panel_name(self, area_id: str | None, board: Any) -> str:
        """What a panel linked without a name is called: its room's panel, else its board's catalogue name."""
        if area_id and (area := ar.async_get(self.hass).async_get_area(area_id)):
            return await messages.async_text(self.hass, "panel_in_room", area=area.name)
        if isinstance(board, str) and (known := fingerprint.ha_board(board)):
            return displays.CATALOGUE[known].name
        return await messages.async_text(self.hass, "panel_unnamed")

    def _board(self, board: Any) -> Any:
        """The board a link names: one the install list offers, else a glass or catalogue id as a design has."""
        if isinstance(board, str) and (offered := fingerprint.install_board(board)):
            return offered
        if isinstance(board, str) and BOARD_ID.fullmatch(board):
            return board  # a board of the fleet API's list: the install page says whether it can install it
        return board_ref(board)

    def _new_id(self) -> str:
        taken = {e.unique_id for e in self.hass.config_entries.async_entries(DOMAIN)}
        taken |= {*self.reserved, *self.data.logins}
        while (panel_id := f"{PANEL_PREFIX}{secrets.token_hex(8)}") in taken:
            pass
        return panel_id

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

    def outdates(self, newer: str, older: str) -> bool:
        """Both are links no board has completed, `newer` the later one: a board that was flashed again with it did not
        finish the first (#33). Not while the first one's claim is being answered."""
        new, old, lock = self.reserved.get(newer), self.reserved.get(older), self._claim_locks.get(older)
        return new is not None and old is not None and new.made > old.made and not (lock and lock.locked())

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

    async def async_readmit(self, account: str, panel_id: str) -> bool:
        """A person confirmed that the added panel `panel_id` was installed again with the link `account`: the panel's
        entry takes that login, its older ones end, and its design, name and entities stay. False when the link ran
        out, the panel is gone, or a board with its id is online after all."""
        state = self.hass.data[wslink.WSLINK]
        async with self._claim_locks.setdefault(account, asyncio.Lock()):
            r = self.reserved.get(account)
            entry = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, panel_id)
            if r is None or not r.builtin or time.time() > r.adoptable_until or not state.on or entry is None:
                return False
            if panel_id in state.link.live or not state.secrets.may_pair_again(panel_id):
                return False
            if not await state.secrets.async_give(account, panel_id):
                return False
            self._drop(r)
            self.data.adopted[account] = r.claim_hash  # its claim is answered as an added panel's: a new password
            await self._async_save()
            await discovery_lan.async_give_login(self.hass, entry, account, entry.data[CONF_ANNOUNCE])
        state.link.reopen(panel_id)
        return True

    # --- claims -----------------------------------------------------------------------------

    async def _async_listen(self) -> None:
        """Live announces from the broker inside Home Assistant, once: its listeners carry every panel's."""
        state = self.hass.data.get(wslink.WSLINK)
        if self._local_heard is not None or state is None or not state.on:
            return
        from paho.mqtt.client import topic_matches_sub

        def heard(topic: str, payload: bytes, retain: bool) -> None:
            if not retain and topic_matches_sub(ANNOUNCE_SUB, topic):  # a retained announce is anyone's: claims live
                text = payload.decode("utf8", "replace")
                self.hass.async_create_task(self.async_claim(topic.split("/")[1], text))

        self._local_heard = heard
        state.link.listeners.append(heard)

    async def async_claim(self, panel_id: str, payload: str) -> bool:
        """A live announce that may carry a claim: adopt (or re-acknowledge) when it matches, else nothing.

        `panel_id` is the topic's id; the reservation is the link's id, which the panel signs in with (`account`).
        One claim per id at a time; the reservation is used up and the ack sent only once adoption succeeded.
        """
        try:
            announce = read_announce(payload)
            claim = CLAIM(announce.get("claim")) if announce is not None else None
        except vol.Invalid:
            return False
        if claim is None or announce.get("id") != panel_id:
            return False
        account = announce.get("account")
        key = account if isinstance(account, str) and account.startswith(PANEL_PREFIX) else panel_id
        if self.hass.data[wslink.WSLINK].secrets.bound(key) != panel_id:
            return False  # the account is the login the panel signed in with, not a claim's word
        if key not in self.reserved and key not in self.data.adopted:
            return False  # nothing to claim: no lock is kept for a made-up account
        digest = claim_hash(claim)
        async with self._claim_locks.setdefault(key, asyncio.Lock()):
            if (adopted := self.data.adopted.get(key)) is not None:
                if hmac.compare_digest(adopted, digest):
                    await self._async_renew(key, panel_id)  # the last answer may have been lost
                    await self._async_ack(panel_id)
                    return True
                return False
            r = self.reserved.get(key)
            if r is None or time.time() > r.adoptable_until or not hmac.compare_digest(r.claim_hash, digest):
                return False
            if not r.builtin:
                return False  # an older version's link to another broker: it only expires
            announce.pop("claim")
            try:
                await (self._async_take_over(r, announce) if r.replaces else self._async_adopt(r, announce))
            except HomeAssistantError as err:
                _LOGGER.warning("%s could not be adopted: %s", panel_id, err)  # the link stays until it expires
                return False
            self._drop(r)
            self.data.adopted[key] = digest
            await self._async_save()
            await self._async_renew(key, panel_id)
            await self._async_ack(panel_id)
            return True

    async def _async_renew(self, account: str, panel_id: str) -> None:
        """The link's password was in a browser's address bar: the panel gets one nobody else has seen. It goes before
        the ack, which ends the claim, so a panel that missed it asks again with its claim. Firmware that does not know
        the message keeps the old one, which then stays valid."""
        state = self.hass.data[wslink.WSLINK]
        if (secret := await state.secrets.async_renew(account)) is not None:
            topic = f"{TOPIC_ROOT}/{panel_id}/{DN_LOGIN}"
            await state.link.async_publish(topic, json.dumps({"password": secret}).encode(), False, 1)

    async def _async_ack(self, panel_id: str) -> None:
        topic, ack = f"{TOPIC_ROOT}/{panel_id}/{DN_CLAIM}", json.dumps({"adopted": True})
        await self.hass.data[wslink.WSLINK].link.async_publish(topic, ack.encode(), False, 1)

    async def _async_adopt(self, r: Reservation, announce: dict[str, Any]) -> None:
        """A new panel from its link: an entry with the link's name, room and design, and no card to confirm."""
        adopt = {"announce": {**announce, "name": r.name}, "area_id": r.area_id, "design_id": r.design_id}
        result = await self.hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_INTEGRATION_DISCOVERY},
            data={
                "adopt": adopt,
                "login": r.panel_id,
            },
        )
        if result.get("type") != "create_entry":
            raise messages.error("panel_not_added_flow", reason=result.get("reason"))
        _notify(self.hass, result["result"].entry_id, r.name, self.hass.data[DESIGNS].get(r.design_id or ""))

    async def _async_take_over(self, r: Reservation, announce: dict[str, Any]) -> None:
        """A replacement board: the old panel's entry, device and entities move to the id it announces under; then the
        old panel's login is revoked, as nothing announces with it any more."""
        new = announce["id"]
        entry = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, r.replaces or "")
        if entry is None:
            raise messages.error("replaced_panel_gone", panel_id=r.replaces)
        old = entry.unique_id or ""
        old_login = entry.data.get(CONF_LOGIN)
        devices, entities = dr.async_get(self.hass), er.async_get(self.hass)
        if device := devices.async_get_device({(DOMAIN, old)}):
            devices.async_update_device(device.id, new_identifiers={(DOMAIN, new)})
        for ent in er.async_entries_for_config_entry(entities, entry.entry_id):
            if ent.unique_id.startswith(f"{old}_"):
                entities.async_update_entity(ent.entity_id, new_unique_id=new + ent.unique_id[len(old) :])
        data = {**entry.data, CONF_PANEL_ID: new, "announce": announce}
        data |= {CONF_TRANSPORT: TRANSPORT_WS, CONF_LOGIN: r.panel_id}  # wherever the old board dialled
        self.hass.config_entries.async_update_entry(entry, unique_id=new, data=data)
        await self.hass.config_entries.async_reload(entry.entry_id)
        _notify(self.hass, entry.entry_id, entry.title, None, replaced=True)
        self.data.adopted.pop(old, None)
        await wslink.async_revoke(self.hass, old)  # a login minted here goes with the board it named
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


# --- websocket ------------------------------------------------------------------------------


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/install/link",
        vol.Optional("speaks"): [vol.In((SPEAKS_WS, SPEAKS_MQTT))],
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
    asked = ("name", "area_id", "design_id", "board", "replace_panel_id", "detect", "speaks")
    fields = {k: msg[k] for k in asked if k in msg}
    try:
        link = await hass.data[INSTALLS].async_link(**fields)
    except (HomeAssistantError, vol.Invalid) as err:
        send_translated(connection, msg["id"], "invalid", err)
        return
    connection.send_result(msg["id"], link)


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
    for command in (ws_link, ws_cancel, ws_pending):
        websocket_api.async_register_command(hass, command)
