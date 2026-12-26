"""Panels find this Home Assistant on the home network and join it with the code on their glass (PROV-2, SEC-36).

HA announces `_lumilang._tcp` over its own zeroconf while the broker serves panels: TXT `v=1`, `id` (a random
server id kept in the store), `name`, `tr` (`ws`) and `path`; nothing secret. Every connection is found this way, so
a Home Assistant that changes address breaks nothing: a panel looks for its server's id again (SEC-36 verify).
Join (a panel with no server, signed in as a JOIN guest): it announces itself with an `adopt` nonce N, which opens a
discovery card. For each code C the person types, HA sends `c.<S>` (S: 32 hex, fresh) on `dn/adopt`; the panel answers
`{"proof": hmac(C_glass, "proof.N.S")}` on `up/adopt`. A wrong proof gets `wrong` (the panel draws a new
code) and nothing else; a right one gets `<hmac(C, "N.J")>.<J>`, J holding the login HA mints as an install link
does and a pairing key K, and the panel is added once it answers `{"ok":true}`. So a guest that does not know the code
never sees a login.
Finding it again (a panel whose stored address stopped answering, signed in as a VERIFY guest under its own id): it
publishes `{"nonce": V}` on `up/verify`; HA answers `hmac(K, "verify.V.<server id>.<host:port it was dialed at>")` on
`dn/verify`, so neither a stranger nor a relay at another address can pass as this server. All MACs are lowercase hex
HMAC-SHA256; the vectors in tests/fixtures/lan-join-hmac.json are lumilang-interfaces' vectors/lan-join-hmac.json.

Residual risk (SEC-36 note): an active attacker on the LAN who answers the panel's search during a window can take
one proof and try all codes offline, the reach plain local MQTT already gives.
"""  # @req PROV-2 @req SEC-36

from __future__ import annotations

import asyncio
from collections import OrderedDict
import contextlib
from dataclasses import dataclass, field
from enum import Enum
import hashlib
import hmac
import json
import logging
import re
import secrets
from typing import Any

from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import discovery_flow, issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey

from . import wslink
from .const import DOMAIN, TOPIC_ROOT, UP_ANNOUNCE

_LOGGER = logging.getLogger(__name__)
SERVICE = "_lumilang._tcp.local."
NONCE = re.compile(r"[0-9a-f]{16}")
VERIFY_NONCE = re.compile(r"[0-9a-f]{32}")
CODE = re.compile(r"[0-9]{6}")
UP_ADOPT = "up/adopt"
DN_ADOPT = "dn/adopt"
UP_VERIFY = "up/verify"
DN_VERIFY = "dn/verify"
ANSWER_WITHIN = 10.0  # s the panel has to answer on up/adopt, each time
WINDOW = 600.0  # s a card stays after the panel's last announce: the guest's own limit (wslink_broker.GUEST_FOR)
MAX_PENDING = 8  # panels waiting for their code; the oldest card goes first
NO_ADDRESS = "no_panel_address"  # nothing on the home network a panel could dial
HTTPS_ONLY = "no_panel_address_https"  # Home Assistant answers only over TLS, which a panel cannot speak
LAN: HassKey[LanJoin] = HassKey(f"{DOMAIN}_lan")
SIGNAL_WAITING = f"{DOMAIN}_lan_waiting"  # a panel began or stopped waiting for its code


def _mac(key: str, message: str) -> str:
    return hmac.new(key.encode("ascii"), message.encode(), hashlib.sha256).hexdigest()


def sign(code: str, nonce: str, body: str) -> str:
    """The hex MAC the panel checks before it reads the body."""
    return _mac(code, f"{nonce}.{body}")


def proof(code: str, nonce: str, challenge: str) -> str:
    """The panel's answer to a challenge: only the code on its glass makes it."""
    return _mac(code, f"proof.{nonce}.{challenge}")


def verify_answer(key: str, nonce: str, server_id: str, dialed: str) -> str:
    """The server's answer to a panel finding it again: its pairing key, bound to the endpoint the panel dialed."""
    return _mac(key, f"verify.{nonce}.{server_id}.{dialed}")


def record(server_id: str, name: str) -> dict[str, str]:
    """The TXT keys of the announcement: the endpoint a panel dials is the WebSocket on this server."""
    return {"v": "1", "id": server_id, "name": name[:63], "tr": "ws", "path": wslink.PATH}


@dataclass
class Waiting:
    """A guest that announced itself with a nonce, and the card it opened."""

    announce: dict[str, Any]
    nonce: str
    panel: Any = field(repr=False)  # its connection: the nonce ends with it
    joining: bool = False  # a code is being checked: a second one would end the first's card
    expire: CALLBACK_TYPE | None = None
    answer: asyncio.Future[dict[str, Any] | None] | None = field(default=None, repr=False)  # None: the panel went


class JoinEnd(Enum):
    """Why a code did not bring the panel in."""

    WRONG = "wrong"  # the panel refused the code and shows a new one
    BUSY = "busy"  # another code for it is being checked
    DECLINED = "declined"  # the code was right, but the panel could not keep the login: it shows no code now
    GONE = "gone"  # it left or stayed silent


class LanJoin:
    """The announcement on the LAN and the panels waiting for their code."""

    def __init__(self, hass: HomeAssistant, state: wslink.WsLinkState) -> None:
        self.hass, self.state = hass, state
        self.server_id = ""
        self.waiting: OrderedDict[str, Waiting] = OrderedDict()
        self._store: Store[dict[str, str]] = Store(hass, 1, f"{DOMAIN}.lan", private=True)
        self._info: Any = None  # zeroconf.asyncio.AsyncServiceInfo while announced
        self._lock = asyncio.Lock()

    async def async_start(self) -> None:
        stored = await self._store.async_load() or {}
        self.server_id = stored.get("id") or secrets.token_hex(8)
        if not stored.get("id"):
            await self._store.async_save({"id": self.server_id})
        self.state.link.listeners.append(self._heard)
        await self.async_announce()

    # --- the announcement ------------------------------------------------------------------------------------------

    async def _where(self) -> tuple[list[str], int] | None:
        """The addresses and port a panel dials, or None with a repair naming why no panel could reach it.

        A panel speaks a plain WebSocket and carries no certificate store, so a TLS endpoint is no endpoint for it
        and none is announced: what it checks instead is the pairing proof, which only this server's key makes.
        """
        api = self.hass.config.api
        https_only = api is not None and api.use_ssl
        addresses = [] if api is None or https_only else await wslink.async_lan_addresses(self.hass)
        self._tell(HTTPS_ONLY, https_only)
        self._tell(NO_ADDRESS, not https_only and not addresses)
        return (addresses, api.port) if addresses and api is not None else None

    def _tell(self, key: str, wrong: bool) -> None:
        """Raise the repair while it is true, and take it back once it is not."""
        if wrong:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                key,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=key,
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, key)

    async def async_announce(self, *_args: Any) -> None:
        """Announce what the broker serves now, or withdraw the record when it serves no one."""
        from homeassistant.components import zeroconf
        from zeroconf.asyncio import AsyncServiceInfo

        async with self._lock:
            where = await self._where()
            name = self.hass.config.location_name or "Home Assistant"
            info = None
            if where is not None:
                addresses, port = where
                info = AsyncServiceInfo(
                    SERVICE,
                    f"{name[:40]} {self.server_id[:4]}.{SERVICE}",
                    port=port,
                    properties=record(self.server_id, name),
                    parsed_addresses=addresses,
                    server=f"lumilang-{self.server_id}.local.",
                )
            old = self._info
            same = old is not None and info is not None
            if same and (old.properties, old.port, old.parsed_addresses()) == (
                info.properties,
                info.port,
                info.parsed_addresses(),
            ):
                return
            aiozc = await zeroconf.async_get_async_instance(self.hass)
            if same and old.name == info.name:
                await aiozc.async_update_service(info)  # one instance throughout: no gap a browsing panel falls into
            else:
                if old is not None:
                    with contextlib.suppress(Exception):  # zeroconf may already be closing
                        await aiozc.async_unregister_service(old)
                if info is not None:
                    await aiozc.async_register_service(info, allow_name_change=True)
            self._info = info
            if where is not None:
                _LOGGER.debug("announced the endpoint on %s port %s", ", ".join(where[0]), where[1])

    async def async_withdraw(self, _event: Any = None) -> None:
        from homeassistant.components import zeroconf

        async with self._lock:
            if (old := self._info) is not None:
                self._info = None
                with contextlib.suppress(Exception):  # at stop zeroconf may close first
                    await (await zeroconf.async_get_async_instance(self.hass)).async_unregister_service(old)

    # --- the guests ------------------------------------------------------------------------------------------------

    def _guest(self, panel_id: str) -> str | None:
        """What a live guest came for (wslink_broker.JOIN or VERIFY); None for a login or nobody."""
        panel = self.state.link.live.get(panel_id)
        return panel.guest if panel is not None else None

    def showing(self) -> dict[str, Waiting]:
        """The panels that show a code and are connected now."""
        return {panel_id: waiting for panel_id, waiting in self.waiting.items() if self._here(panel_id, waiting)}

    def _here(self, panel_id: str, waiting: Waiting) -> bool:
        """The connection that announced this code is still up: a new one shows its code once it announces."""
        return self.state.link.live.get(panel_id) is waiting.panel

    async def _tell_when_gone(self, panel: Any) -> None:
        await panel.done.wait()
        async_dispatcher_send(self.hass, SIGNAL_WAITING)

    @callback
    def _heard(self, topic: str, payload: bytes, retain: bool) -> None:
        parts = topic.split("/")
        if retain or len(parts) != 4 or parts[0] != TOPIC_ROOT or not self._guest(parts[1]):
            return
        panel_id, kind = parts[1], "/".join(parts[2:])  # the broker's ACL let each guest publish only its own kinds
        try:
            message = json.loads(payload)
        except ValueError:
            return
        if not isinstance(message, dict):
            return
        panel = self.state.link.live[panel_id]
        if kind == UP_VERIFY and isinstance(nonce := message.get("nonce"), str) and VERIFY_NONCE.fullmatch(nonce):
            self._prove(panel_id, nonce, panel.connection.local)
        elif (
            kind == UP_ADOPT
            and (waiting := self.waiting.get(panel_id))
            and waiting.answer
            and not waiting.answer.done()
        ):
            waiting.answer.set_result(message)
        elif kind == UP_ANNOUNCE and isinstance(nonce := message.get("adopt"), str) and NONCE.fullmatch(nonce):
            self._announced(panel_id, {**message, "id": panel_id}, nonce)

    def _prove(self, panel_id: str, nonce: str, dialed: str) -> None:
        if (key := self.state.secrets.pairing_key(panel_id)) is None or not dialed:
            return
        answer = verify_answer(key, nonce, self.server_id, dialed)
        topic = f"{TOPIC_ROOT}/{panel_id}/{DN_VERIFY}"
        self.hass.async_create_task(self.state.link.async_publish(topic, answer.encode(), False, 1), f"{DOMAIN} verify")

    def _announced(self, panel_id: str, announce: dict[str, Any], nonce: str) -> None:
        _LOGGER.debug("%s waits for its code", panel_id)
        announce.pop("adopt")
        panel = self.state.link.live[panel_id]
        if old := self.waiting.pop(panel_id, None):
            self._cancel(old)
        if old is None or old.panel is not panel:
            self.hass.async_create_background_task(self._tell_when_gone(panel), f"{DOMAIN} waiting panel")
        self.waiting[panel_id] = waiting = Waiting(announce, nonce, panel)

        @callback
        def expired(_now: Any) -> None:
            self.drop(panel_id)

        waiting.expire = async_call_later(self.hass, WINDOW, expired)
        while len(self.waiting) > MAX_PENDING:
            self.drop(next(iter(self.waiting)))
        discovery_flow.async_create_flow(self.hass, DOMAIN, {"source": "integration_discovery"}, {"lan": announce})
        async_dispatcher_send(self.hass, SIGNAL_WAITING)

    @staticmethod
    def _cancel(waiting: Waiting) -> None:
        if waiting.expire:
            waiting.expire()
        if waiting.answer and not waiting.answer.done():
            waiting.answer.set_result(None)

    @callback
    def drop(self, panel_id: str) -> None:
        """The panel stopped waiting: its card goes."""
        if (waiting := self.waiting.pop(panel_id, None)) is None:
            return
        self._cancel(waiting)
        flows = self.hass.config_entries.flow
        for flow in flows.async_progress_by_handler(DOMAIN, match_context={"unique_id": panel_id}):
            if flow["context"].get("source") == "integration_discovery":
                flows.async_abort(flow["flow_id"])
        async_dispatcher_send(self.hass, SIGNAL_WAITING)

    async def _ask(self, panel_id: str, waiting: Waiting, payload: str) -> dict[str, Any] | None:
        """Send on dn/adopt and wait for the panel's next up/adopt; None when it went or stayed silent."""
        waiting.answer = self.hass.loop.create_future()
        try:
            await self.state.link.async_publish(f"{TOPIC_ROOT}/{panel_id}/{DN_ADOPT}", payload.encode(), False, 1)
            async with asyncio.timeout(ANSWER_WITHIN):
                return await waiting.answer
        except TimeoutError:
            return None
        finally:
            waiting.answer = None

    async def async_join(self, panel_id: str, code: str) -> str | JoinEnd:
        """The login for a panel that proved the code, or why there is none."""
        waiting = self.waiting.get(panel_id)
        if waiting is None:
            return JoinEnd.GONE
        if waiting.joining:
            return JoinEnd.BUSY
        waiting.joining = True
        try:
            return await self._join(panel_id, code, waiting)
        finally:
            waiting.joining = False

    async def _join(self, panel_id: str, code: str, waiting: Waiting) -> str | JoinEnd:
        uri = await wslink.async_ws_uri(self.hass)
        if uri is None or not self._here(panel_id, waiting):
            return JoinEnd.GONE
        challenge = secrets.token_hex(16)
        answer = await self._ask(panel_id, waiting, f"c.{challenge}")
        if answer is None:
            return JoinEnd.GONE
        made = answer.get("proof")
        if not isinstance(made, str) or not hmac.compare_digest(made, proof(code, waiting.nonce, challenge)):
            await self.state.link.async_publish(f"{TOPIC_ROOT}/{panel_id}/{DN_ADOPT}", b"wrong", False, 1)
            return JoinEnd.WRONG
        account = f"dfp_{secrets.token_hex(8)}"  # as install.py names an install link's login
        password, key = await self.state.secrets.async_mint_paired(account, panel_id)
        body = json.dumps(
            {"v": 1, "server": self.server_id, "uri": uri, "login": account, "password": password, "key": key},
            separators=(",", ":"),
        )
        confirmed = False
        try:
            answer = await self._ask(panel_id, waiting, f"{sign(code, waiting.nonce, body)}.{body}")
            confirmed = answer is not None and answer.get("ok") is True
        finally:
            if not confirmed:  # refused, silent or cancelled: a login left behind would keep the panel from joining
                await self.state.secrets.async_revoke(account)
        if answer is None:
            return JoinEnd.GONE
        if self.waiting.get(panel_id) is waiting:
            del self.waiting[panel_id]
        self._cancel(waiting)
        async_dispatcher_send(self.hass, SIGNAL_WAITING)
        return account if confirmed else JoinEnd.DECLINED


async def async_join(hass: HomeAssistant, panel_id: str, code: str) -> str | JoinEnd:
    """LanJoin.async_join; the panel counts as gone when the LAN join is off."""
    join = hass.data.get(LAN)
    return JoinEnd.GONE if join is None else await join.async_join(panel_id, code)


async def async_setup(hass: HomeAssistant) -> None:
    """Announce the local broker on the LAN and open cards for guests; nothing when the broker is off."""
    state = hass.data.get(wslink.WSLINK)
    if state is None or not state.on:
        return
    join = hass.data[LAN] = LanJoin(hass, state)
    try:
        await join.async_start()
    except Exception as err:  # zeroconf off or failing: panels still join by install link
        _LOGGER.warning("panels cannot find this Home Assistant on the LAN: %s", err)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, join.async_withdraw)
