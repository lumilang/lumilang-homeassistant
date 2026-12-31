"""Panels find this Home Assistant on the home network and join it with the code on their glass (PROV-4, SEC-36).

HA announces `_lumilang._tcp` over its own zeroconf while the broker serves panels; nothing in the record is secret.
Join (a panel with no server, signed in as a guest): it announces itself with `"pair":2` and a nonce, which opens a
discovery card. For each code the person types, one exchange runs over `dn/adopt` and `up/adopt` (pairing.py): shares
first, then the login HA mints as an install link does, sealed so that only a panel showing that code opens it. The
panel is added once its last answer proves it did, so a guest that does not know the code never has a login.
Finding it again (a panel whose stored address stopped answering, signed in as a guest under its own id): it publishes
`{"nonce": V}` on `up/verify`; HA answers with the pairing key's MAC over V, its own id, the address the panel dialed
and how the certificate there is checked, so neither a stranger nor a relay elsewhere can pass as this server.
"""  # @req PROV-2 @req PROV-4 @req SEC-36 @req SEC-37

from __future__ import annotations

import asyncio
from collections import OrderedDict
import contextlib
from dataclasses import dataclass, field
from datetime import timedelta
from enum import Enum
from functools import partial
import hashlib
import hmac
import ipaddress
import logging
import re
import secrets
import time
from typing import Any
from urllib.parse import urlsplit

from homeassistant.components.http import current_request
from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntry
from homeassistant.const import EVENT_CORE_CONFIG_UPDATE, EVENT_HOMEASSISTANT_STOP, SERVER_PORT
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import discovery_flow, issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey

from . import endpoints, pairing, wslink
from .const import (
    CONF_ANNOUNCE,
    CONF_BROKER,
    CONF_LOGIN,
    CONF_PANEL_ID,
    CONF_TRANSPORT,
    DOMAIN,
    INSTALLS_KEY,
    TOPIC_ROOT,
    TRANSPORT_WS,
    UP_ANNOUNCE,
)
from .transport import read_announce, read_message

_LOGGER = logging.getLogger(__name__)
SERVICE = "_lumilang._tcp.local."
NONCE = re.compile(r"[0-9a-f]{32}")
PAIR = 2  # the exchange this server speaks (pairing.py); a panel that speaks another gets no card
CODE = re.compile(r"[0-9]{6}")
UP_ADOPT = "up/adopt"
DN_ADOPT = "dn/adopt"
UP_VERIFY = "up/verify"
DN_VERIFY = "dn/verify"
ANSWER_WITHIN = 10.0  # s the panel has to answer on up/adopt, each time
WINDOW = 600.0  # s a card stays after the panel's last announce: the guest's own limit (wslink_broker.GUEST_FOR)
GONE_FOR = 30.0  # s a panel may be away without a goodbye before its card goes: its Wi-Fi may come back
ENTRY_WITHIN = 30.0  # s after the panel took its login until its entry must be there
MAX_TRIES = 9  # codes tried at one panel within its window: three of its own codes, all typed wrong
REFRESH = timedelta(minutes=5)  # how soon a changed address or certificate is announced
MAX_PENDING = 8  # panels waiting for their code; a newcomer takes the place of one that left, never of one still here
MAX_PENDING_PER_ADDRESS = 2
NO_ADDRESS = "no_panel_address"  # nothing on the home network a panel could dial
MAX_OTHERS = 4  # looked at, this one included: any device here may announce a name, of any length
OTHERS_WITHIN = 2.0  # s other Home Assistants have to answer
LAN: HassKey[LanJoin] = HassKey(f"{DOMAIN}_lan")
SIGNAL_WAITING = f"{DOMAIN}_lan_waiting"  # a panel began or stopped waiting for its code
SIGNAL_CARD_ENDED = f"{DOMAIN}_lan_card_ended"  # with the id of a panel whose code is over: another server may offer it


def verify_answer(key: str, nonce: str, server_id: str, dialed: str, tls: str = "") -> str:
    """The server's answer to a panel finding it again: its pairing key, bound to the address the panel dialed and, over
    TLS, to how the certificate there is checked, which follows the MAC."""
    text = f"verify.{nonce}.{server_id}.{dialed}" + (f".{tls}" if tls else "")
    mac = hmac.new(key.encode("ascii"), text.encode(), hashlib.sha256).hexdigest()
    return f"{mac}.{tls}" if tls else mac


def record(server_id: str, name: str, tls: bool = False, beside: endpoints.Endpoint | None = None) -> dict[str, str]:
    """The TXT keys of the announcement (PROV-2); `tls` when Home Assistant's own port speaks it, `beside` the HTTPS
    address that leads to a plain one."""
    out = {"v": "1", "id": server_id, "name": name.encode()[:63].decode(errors="ignore")}
    out |= {"tr": "wss" if tls else "ws", "path": wslink.PATH, "pair": str(PAIR)}
    return out | ({"tls": beside.address} if beside else {})


@dataclass
class Waiting:
    """A guest that announced itself with a nonce, and the card it opened."""

    announce: dict[str, Any]
    nonce: str
    panel: Any = field(repr=False)  # its connection: the nonce ends with it
    tries: int = 0
    joining: bool = False  # a code is being checked: a second one would end the first's card
    over: bool = False  # it went or its time was up meanwhile: the card goes once the check has ended
    since: float = field(default_factory=time.monotonic)  # when its code was announced
    expire: CALLBACK_TYPE | None = None
    answer: asyncio.Future[dict[str, Any] | None] | None = field(default=None, repr=False)  # None: the panel went


class JoinEnd(Enum):
    """Why a code did not bring the panel in."""

    WRONG = "wrong"  # the code did not match, or the exchange was disturbed: neither side can tell which
    BUSY = "busy"  # another code for it is being checked
    TRIES = "tries"  # MAX_TRIES codes failed at this panel
    ADDRESS = "address"  # no address of this server the panel could keep
    GONE = "gone"  # it left or stayed silent
    EXPIRED = "expired"  # its code ran out: the card waits for the next one


class LanJoin:
    """The announcement on the LAN and the panels waiting for their code."""

    def __init__(self, hass: HomeAssistant, state: wslink.WsLinkState) -> None:
        self.hass, self.state = hass, state
        self.server_id = ""
        self.waiting: OrderedDict[str, Waiting] = OrderedDict()
        self.lapsed: dict[str, CALLBACK_TYPE] = {}  # cards whose code ran out
        self._store: Store[dict[str, str]] = Store(hass, 1, f"{DOMAIN}.lan", private=True)
        self._info: Any = None  # zeroconf.asyncio.AsyncServiceInfo while announced
        self.own: endpoints.Endpoint | None = None  # what is announced: Home Assistant's own port...
        self.beside: endpoints.Endpoint | None = None  # ...and the HTTPS address that leads to it
        self._lock = asyncio.Lock()

    async def async_start(self) -> None:
        stored = await self._store.async_load() or {}
        self.server_id = stored.get("id") or secrets.token_hex(8)
        if not stored.get("id"):
            await self._store.async_save({"id": self.server_id})
        self.state.link.server_id = self.server_id
        self.state.link.guest_listener = self._heard
        await self.state.secrets.async_prune()
        self.hass.bus.async_listen(EVENT_CORE_CONFIG_UPDATE, self.async_announce)
        async_track_time_interval(self.hass, self.async_announce, REFRESH, cancel_on_shutdown=True)
        # The HTTP server listens only once Home Assistant has started, and a certificate is read from what it serves.
        api = self.hass.config.api
        if api is None or not api.use_ssl:
            await self.async_announce()
        async_at_started(self.hass, self.async_announce)

    # --- the announcement ------------------------------------------------------------------------------------------

    async def _where(self) -> tuple[list[str], int] | None:
        """The addresses and port a panel dials, or None with a repair when no panel could reach it."""
        self.own = await endpoints.async_own(self.hass)
        plain = self.own is not None and not self.own.tls
        self.beside = await endpoints.async_beside(self.hass, self.server_id) if plain else None
        self._tell(NO_ADDRESS, self.own is None)
        return (await wslink.async_lan_addresses(self.hass), self.own.port) if self.own else None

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
                    properties=record(self.server_id, name, bool(self.own and self.own.tls), self.beside),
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

    @property
    def announced(self) -> bool:
        return self._info is not None

    async def async_others(self) -> list[str]:
        """The names of the other Home Assistants that announce themselves to panels here."""
        from homeassistant.components import zeroconf
        from zeroconf.asyncio import AsyncServiceBrowser, AsyncServiceInfo

        found: dict[str, str] = {}

        async def read(zc: Any, name: str) -> None:
            info = AsyncServiceInfo(SERVICE, name)
            if await info.async_request(zc, OTHERS_WITHIN * 1000):
                text = info.decoded_properties
                if (one := text.get("id")) and one != self.server_id:
                    found[one] = (text.get("name") or "Home Assistant")[:40]

        names: set[str] = set()
        zc = (await zeroconf.async_get_async_instance(self.hass)).zeroconf
        browser = AsyncServiceBrowser(
            zc, SERVICE, handlers=[lambda zeroconf, service_type, name, state_change: names.add(name)]
        )
        try:
            await asyncio.sleep(OTHERS_WITHIN)
        finally:
            await browser.async_cancel()
        await asyncio.gather(*(read(zc, name) for name in sorted(names)[:MAX_OTHERS]))
        return sorted(found.values())

    async def async_withdraw(self, _event: Any = None) -> None:
        from homeassistant.components import zeroconf

        async with self._lock:
            if (old := self._info) is not None:
                self._info = None
                with contextlib.suppress(Exception):  # at stop zeroconf may close first
                    await (await zeroconf.async_get_async_instance(self.hass)).async_unregister_service(old)

    # --- the guests ------------------------------------------------------------------------------------------------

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
        def gone(_now: Any) -> None:
            if (waiting := self.waiting.get(panel.id)) is not None and waiting.panel is panel:
                self.drop(panel.id)

        said_goodbye = (
            panel.clean and self.state.link.live.get(panel.id) is None
        )  # it joined another server, or gave up
        async_call_later(self.hass, 0 if said_goodbye else GONE_FOR, gone)

    @callback
    def _heard(self, topic: str, payload: bytes) -> None:
        """A guest's message; the broker let it publish only its own kinds."""
        parts = topic.split("/")
        panel_id, kind = parts[1], "/".join(parts[2:])
        message = (read_announce if kind == UP_ANNOUNCE else read_message)(payload)
        panel = self.state.link.live.get(panel_id)
        if kind == UP_ADOPT and message is None:
            message = {}  # an answer that is none: a wrong code, not silence
        if message is None or panel is None:
            return
        if kind == UP_VERIFY and isinstance(nonce := message.get("nonce"), str) and NONCE.fullmatch(nonce):
            self.hass.async_create_task(self._prove(panel_id, nonce, panel.connection), f"{DOMAIN} verify")
        elif (
            kind == UP_ADOPT
            and (waiting := self.waiting.get(panel_id))
            and waiting.answer
            and not waiting.answer.done()
        ):
            waiting.answer.set_result(message)
        elif kind == UP_ANNOUNCE:
            nonce = message.pop("nonce", None)
            if (
                message.get("v") == 1
                and message.pop("pair", None) == PAIR
                and isinstance(nonce, str)
                and NONCE.fullmatch(nonce)
            ):
                self._announced(panel_id, {**message, "id": panel_id}, nonce)
            else:
                _LOGGER.debug("%s joins in a way this version does not speak: its firmware needs an update", panel_id)

    async def _prove(self, panel_id: str, nonce: str, connection: Any) -> None:
        key = self.state.secrets.pairing_key(panel_id)
        dialed, tls = connection.local, self.own.tls if self.own is not None else ""
        host = endpoints.split_address(connection.host)
        if self.beside is not None and host == (self.beside.host, self.beside.port):  # through the proxy, by its name
            dialed, tls = self.beside.address, self.beside.tls
        if key is None or not dialed:
            return
        answer = verify_answer(key, nonce, self.server_id, dialed, tls)
        await self.state.link.async_publish(f"{TOPIC_ROOT}/{panel_id}/{DN_VERIFY}", answer.encode(), False, 1)

    def _seat(self, panel: Any) -> bool:
        """Room for one more card: a stranger with many ids never pushes out a panel that is still here."""
        mine = [one for one, held in self.waiting.items() if held.panel.connection.address == panel.connection.address]
        for oldest in mine[: len(mine) + 1 - MAX_PENDING_PER_ADDRESS]:
            self.drop(oldest)
        if len(self.waiting) >= MAX_PENDING:
            left = next((one for one, held in self.waiting.items() if not self._here(one, held)), None)
            if left is None:
                return False
            self.drop(left)
        return True

    def _announced(self, panel_id: str, announce: dict[str, Any], nonce: str) -> None:
        _LOGGER.debug("%s waits for its code", panel_id)
        panel = self.state.link.live[panel_id]
        if old := self.waiting.pop(panel_id, None):
            self._cancel(old)
        elif not self._seat(panel):
            _LOGGER.warning("%s panels wait for their code already; %s is not shown", MAX_PENDING, panel_id)
            return
        if cancel := self.lapsed.pop(panel_id, None):
            cancel()
        if old is None or old.panel is not panel:
            self.hass.async_create_background_task(self._tell_when_gone(panel), f"{DOMAIN} waiting panel")
        # a new code on the same connection is the same panel: what it was tried with counts on
        tries = old.tries if old is not None and old.panel is panel else 0
        self.waiting[panel_id] = waiting = Waiting(announce, nonce, panel, tries)

        @callback
        def expired(_now: Any) -> None:
            self.drop(panel_id)

        waiting.expire = async_call_later(self.hass, WINDOW, expired)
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
        if (waiting := self.waiting.get(panel_id)) is None:
            return
        self._cancel(waiting)
        if waiting.joining:  # its flow is at work: ended under it, a login could stay with no entry
            waiting.over = True
            return
        del self.waiting[panel_id]
        if time.monotonic() - waiting.since >= WINDOW * 0.95:  # ran out: an open dialog must be able to say so
            self._lapse(panel_id)
        else:
            self._end_card(panel_id)
        async_dispatcher_send(self.hass, SIGNAL_WAITING)

    def _lapse(self, panel_id: str) -> None:
        """The card outlives its code by one window: the panel's next code fills the same dialog."""
        if len(self.lapsed) >= MAX_PENDING:
            self._forget_lapsed(next(iter(self.lapsed)))

        @callback
        def over(_now: Any) -> None:
            self._forget_lapsed(panel_id)

        self.lapsed[panel_id] = async_call_later(self.hass, WINDOW, over)

    def _forget_lapsed(self, panel_id: str) -> None:
        self.lapsed.pop(panel_id)()
        self._end_card(panel_id)

    def _end_card(self, panel_id: str) -> None:
        flows = self.hass.config_entries.flow
        for flow in flows.async_progress_by_handler(DOMAIN, match_context={"unique_id": panel_id}):
            if flow["step_id"] in ("join", "join_again") and flow["context"].get("source") != "user":
                flows.async_abort(flow["flow_id"])
        async_dispatcher_send(self.hass, SIGNAL_CARD_ENDED, panel_id)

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

    def over_both(self, panel_id: str) -> bool:
        """Whether the person has a choice: this server answers plain and over HTTPS, and the panel came in plain."""
        waiting = self.waiting.get(panel_id)
        return self.beside is not None and waiting is not None and waiting.announce.get("tls") is not True

    def _address(self, waiting: Waiting, connection: str | None) -> endpoints.Endpoint | None:
        """The address the panel keeps, always one Home Assistant knows as its own: what the panel came through may be
        a stranger's relay, whose address and certificate would stay with the panel. A pick of HTTPS is never answered
        with HTTP."""
        if waiting.announce.get("tls") is not True and connection != "https":
            return self.own if connection == "http" or self.beside is None else self.beside
        host = endpoints.split_address(waiting.panel.connection.host)
        for known in (self.own, self.beside):
            if known is not None and known.tls and host == (known.host, known.port):
                return known
        return next((known for known in (self.beside, self.own) if known is not None and known.tls), None)

    async def async_join(self, panel_id: str, code: str, connection: str | None = None) -> str | JoinEnd:
        """The login for a panel that showed this code, or why there is none."""
        waiting = self.waiting.get(panel_id)
        if panel_id in self.lapsed:
            return JoinEnd.EXPIRED
        if waiting is None or not self._here(panel_id, waiting):
            return JoinEnd.GONE
        if waiting.joining:
            return JoinEnd.BUSY
        waiting.joining = True
        self.state.link.pairing.add(panel_id)
        try:
            where = self._address(waiting, connection)
            return JoinEnd.ADDRESS if where is None else await self._join(panel_id, code, waiting, where)
        finally:
            waiting.joining = False
            self.state.link.pairing.discard(panel_id)
            if waiting.over and self.waiting.get(panel_id) is waiting:
                self.hass.loop.call_soon(self.drop, panel_id)  # after the flow has taken this answer

    async def _join(self, panel_id: str, code: str, waiting: Waiting, where: endpoints.Endpoint) -> str | JoinEnd:
        if waiting.tries >= MAX_TRIES:
            waiting.over = True
            return JoinEnd.TRIES
        waiting.tries += 1
        exchange = pairing.Exchange(code, panel_id, self.server_id, waiting.nonce)
        answer = await self._ask(panel_id, waiting, exchange.begin())
        if answer is None:
            return JoinEnd.GONE
        if not exchange.take(answer.get("y")):
            return JoinEnd.WRONG
        account = f"dfp_{secrets.token_hex(8)}"  # as install.py names an install link's login
        confirmed = False
        try:
            password = await self.state.secrets.async_mint_paired(account, panel_id, exchange.pairing_key())
            body = {"v": 2, "server": self.server_id, "uri": where.uri, "login": account, "password": password}
            answer = await self._ask(panel_id, waiting, exchange.seal(body | ({"tls": where.tls} if where.tls else {})))
            confirmed = answer is not None and exchange.confirmed(answer.get("ok"))
        finally:
            if not confirmed:  # refused, silent or cancelled: a login left behind would keep the panel from joining
                await self.state.secrets.async_revoke(account)
        if not confirmed:
            return JoinEnd.GONE if answer is None else JoinEnd.WRONG
        if self.waiting.get(panel_id) is waiting:  # before anything is awaited: the panel says goodbye now
            del self.waiting[panel_id]
        self._cancel(waiting)
        self.state.link.pairing.discard(panel_id)  # it signs in with the new login next
        async_dispatcher_send(self.hass, SIGNAL_WAITING)
        async_call_later(self.hass, ENTRY_WITHIN, partial(self._settle, account, panel_id, waiting.announce))
        await self.state.secrets.async_only(account, panel_id)
        return account

    async def _settle(self, account: str, panel_id: str, announce: dict[str, Any], _now: Any) -> None:
        """The dialog was closed while the panel checked the code. A panel that is added keeps its entry, with the login
        it has now; for a new one no entry came of it, so its login ends too."""
        if self.state.secrets.bound(account) != panel_id:
            return  # paired again since, or removed
        entry = self.hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, panel_id)
        if entry is None or entry.source == SOURCE_IGNORE:
            await self.state.secrets.async_revoke(account)
            await self.state.link.async_close(panel_id)
        elif entry.data.get(CONF_LOGIN) != account:
            await async_give_login(self.hass, entry, account, announce)


async def async_give_login(hass: HomeAssistant, entry: ConfigEntry, login: str, announce: dict[str, Any]) -> None:
    """The entry of a panel that paired again, wherever it dialed before: its new login; an install's old one ends."""
    old = entry.data.get(CONF_LOGIN)
    data = {key: value for key, value in entry.data.items() if key != CONF_BROKER}
    data |= {CONF_TRANSPORT: TRANSPORT_WS, CONF_LOGIN: login, CONF_ANNOUNCE: announce}
    hass.config_entries.async_update_entry(entry, data=data)
    hass.config_entries.async_schedule_reload(entry.entry_id)
    if old and old != login and (installs := hass.data.get(INSTALLS_KEY)):
        await installs.async_revoke(entry.data[CONF_PANEL_ID], old)


async def async_join(hass: HomeAssistant, panel_id: str, code: str, connection: str | None = None) -> str | JoinEnd:
    """LanJoin.async_join; the panel counts as gone when the LAN join is off."""
    join = hass.data.get(LAN)
    return JoinEnd.GONE if join is None else await join.async_join(panel_id, code, connection)


async def async_reach(hass: HomeAssistant, opened: str = "") -> dict[str, Any]:
    """What a person types on a panel that finds nothing, and what keeps it from finding this Home Assistant.

    `opened` is the origin the page was opened at. An address there that Home Assistant does not have itself leads to it
    through a forwarded port, as into a container's own network: panels reach it at that one alone, and no announcement
    leaves. `others` are the Home Assistants of the network that would be offered the same code."""
    join = hass.data.get(LAN)
    if join is None:
        return {"address": None, "problem": "off", "others": []}
    if forwarded := await _forwarded(hass, opened):
        return {"address": forwarded, "problem": "forwarded", "others": []}
    if join.own is None:
        return {"address": None, "problem": "no_address", "others": []}
    problem = None if join.announced else "silent"
    return {"address": _typed(join.own), "problem": problem, "others": await join.async_others()}


async def _forwarded(hass: HomeAssistant, opened: str) -> str | None:
    """The home address the page was opened at when it is none of Home Assistant's own and no proxy says it is one's."""
    request, api = current_request.get(), hass.config.api
    try:
        parts = urlsplit(opened)
        host, port = str(ipaddress.IPv4Address(parts.hostname or "")), parts.port
    except ValueError:  # a name: whose it is cannot be told
        return None
    if request is None or api is None or "X-Forwarded-For" in request.headers:
        return None
    if (parts.scheme == "https") is not api.use_ssl or not wslink.home_address(host):
        return None
    if host in await wslink.async_lan_addresses(hass, all_adapters=True):
        return None
    return _typed(endpoints.Endpoint(host, port or (443 if api.use_ssl else 80), "tls" if api.use_ssl else ""))


def _typed(where: endpoints.Endpoint) -> str:
    """The shortest address that means this one on the panel, which takes a bare one as http on port 8123."""
    if where.tls:
        return f"https://{where.host}" + ("" if where.port == endpoints.PORT_HTTPS else f":{where.port}")
    return where.host if where.port == SERVER_PORT else where.address


def reached_over_both(hass: HomeAssistant, panel_id: str) -> bool:
    join = hass.data.get(LAN)
    return join is not None and join.over_both(panel_id)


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
