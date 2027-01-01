"""Connected assistants (HA-80, HA-105): what an outside assistant may read of this home, and the one list of them.

One concept, two ways in. Signing in with a LumiLang account is the normal one: the person presses Connect, the first
assistant that signs in at the MCP server address takes the connection, and it lasts for the time the person chose
with Connect (1 hour to 14 days, counted from the press), or until they revoke it. One made before there was a choice
lasts until it is revoked. A trial link is the smaller way for somebody who has no account: it always expires, and its
secret sits in its own address because nothing else identifies it.

Home Assistant is the register: only what the person accepted here (`grants`) reads anything. The hub's list may end a
connection, never add one: a row Home Assistant did not make stands in the list as unknown, reads nothing and can be
ended there. A connection being ended (`ending`) is written down before the hub is asked and asked again until the hub
confirms, over a restart too; a connect whose answer never came is ended the same way. Each time the socket comes up HA
pulls every pad version the history lacks. The assistant never makes HA act: it reads the entities and its renders are
checked here.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
import hashlib
import json
import logging
import re
import secrets
import time
from typing import Any

from homeassistant.components import persistent_notification, websocket_api
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import assist, catalog, messages, pictures, relay_protocol as proto, screen_read, studio, theme as looks
from .account import ACCOUNT, SIGNED_OUT, linked, signed_in
from .ai import SETTINGS
from .assist_history import HISTORY, AssistHistory, digest
from .const import CONF_CLOUD, CONF_LUMILANG_MCP, DEFAULT_CLOUD_URL, DOMAIN
from .designs import DESIGNS
from .display import CATALOGUE
from .relay import Relay, RelayError, address_problem, installation
from .spec import PAGE_KEY
from .tiles import WHILE_CAP
from .websocket import async_compile, theme_for
from .write_out import trend_before

_LOGGER = logging.getLogger(__name__)
ASSISTANTS: HassKey[Assistants] = HassKey(f"{DOMAIN}_links")
MAX_ASSISTANTS = 4  # grants open at once: a person connects Claude, ChatGPT and one more, and still sees all of them
MAX_RENDERINGS = 3
_PAD_CAPS = frozenset({WHILE_CAP})
MAX_PAD = proto.MAX_FRAME - 64 * 1024  # leaves the frame its envelope
MODES = ("light", "dark")
MAX_NAME = 80  # characters of what an assistant calls itself
MAX_READ = 20  # screens a connection has read that are remembered
MAX_PROBLEMS, MAX_PROBLEM = 20, 300  # of a refused try: how many, and how long each
MAX_UNKNOWN = 20  # rows of the hub's list Home Assistant did not make that are shown; the count says how many there are
GRACE = 5.0  # seconds past the end of a wait before the hub is asked whether an assistant came
END_RETRY = 60.0  # seconds until the hub is asked again to end what it has not confirmed
RESTORE_RETRY = (5.0, 60.0)  # seconds between tries to reach the cloud for restored links: first, most
STRANGE = "was made with another sign-in than the present one and reads nothing here"
KINDS = (proto.KIND_ACCOUNT, proto.KIND_TRIAL)
KEPT = (
    "id",
    "kind",
    "until",
    "unused_until",
    "consent",
    "origin",
    "first_seen",
    "last_used",
    "seen",
    "owed",
    "shares",
    "others",
    "mode",
    "carried",
    "name",
    "host",
    "owner",
    "read",
    "told",
    "lifetime",
)  # what storage keeps of a grant


def _epoch(iso: Any) -> float | None:
    when = dt_util.parse_datetime(iso) if isinstance(iso, str) else None
    return when.timestamp() if when else None


def _name(said: Any) -> str | None:
    """What an assistant calls itself, as one short printable line; None when it says nothing usable."""
    if not isinstance(said, str):
        return None
    return " ".join("".join(c if c.isprintable() else " " for c in said).split())[:MAX_NAME] or None


def _host(said: Any) -> str | None:
    """The host an assistant's sign-in was checked against, as the hub says it; None for anything that is no host."""
    return said if isinstance(said, str) and re.fullmatch(r"[a-z0-9.:\[\]-]{1,253}", said) else None


def _rows(said: Any, name: str) -> dict[str, dict[str, Any]]:
    """The rows of a hub's list by their id."""
    return {row[name]: row for row in said or [] if isinstance(row, dict) and isinstance(row.get(name), str)}


def _unexpired(until: float | None, now: float) -> bool:
    """Whether an end has not passed; no end at all never passes."""
    return until is None or until > now


@dataclass
class Grant:
    """One connected assistant: what it may read, how long it lasts, and what it has done."""

    id: str
    until: float | None  # its end, an epoch; None: it waits, or was made without a time and lasts until it is revoked
    unused_until: float | None  # the end while nobody has connected
    consent: dict[str, Any]
    origin: dict[str, Any] | None
    kind: str = proto.KIND_TRIAL  # a stored grant from before the account route was one of these
    first_seen: float | None = None
    last_used: float | None = None
    shares: int | None = None  # entities it was given when it was made; None: made before this was recorded
    carried: bool = False  # stored before the fixed address: it keeps working at the address the person pasted
    name: str | None = None  # what the assistant calls itself: its own claim, shown as that
    host: str | None = None  # where that assistant signed in from, checked by the service
    lifetime: int | None = None  # the seconds the person chose; they run from the moment an assistant takes it
    owner: str | None = None  # who Home Assistant was at the hub when it was made: only that one can end it there
    told: bool = True  # whether the person was told who took it
    elsewhere: dict[str, Any] | None = None  # {name, host, revoked}: it wants this one, and only the person can give it
    others: int = 0  # connections from another address than the first
    ops: int = 0
    missed: list[dict[str, Any]] = field(default_factory=list)  # pad versions the cloud has and the history lacks
    # by pad: the last version number that was caught up with; None: kept by a release that did not count them
    seen: dict[str, int] | None = field(default_factory=dict)
    owed: dict[str, list[int]] = field(default_factory=dict)  # by pad: returns up to there that could not be pulled
    listed: dict[str, int] = field(default_factory=dict, repr=False)  # the last number each pad had when asked
    pad_gone: bool = False  # the cloud no longer has the pad
    mode: str | None = (
        None  # HA's light or dark as the person who made the link sees it: the look an assistant draws in
    )
    timers: list[CALLBACK_TYPE] = field(default_factory=list, repr=False)
    editing: dict[str, Any] | None = field(default=None, repr=False)  # the screen its last `screens.read` named
    refused: dict[str, Any] | None = field(default=None, repr=False)
    read: list[dict[str, Any]] = field(default_factory=list, repr=False)  # the screens it has read, the last one last
    editing_op: int | None = field(default=None, repr=False)  # `ops` when it was read: that call named it

    def chosen_end(self, start: float) -> float | None:
        """The end the person chose, counted from `start`; None where they chose none."""
        return start + self.lifetime if self.lifetime else None

    def over(self) -> bool:
        """Whether its time is up: it reads nothing, and is kept a while so that the person can extend it."""
        return (
            self.kind == proto.KIND_ACCOUNT and self.first_seen is not None and not _unexpired(self.until, time.time())
        )

    def expires_at(self) -> float | None:
        """When it stops working: its own end once an assistant has connected, the unused end before that. None while
        it lasts until the person revokes it."""
        return self.until if self.first_seen else self.unused_until

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "expires_at": self.expires_at(),
            "ended": self.over(),
            "first_seen": self.first_seen,
            "last_used": self.last_used,
            "shares": self.shares,
            "name": self.name,
            "host": self.host,
            "lifetime_s": self.lifetime,
            "elsewhere": self.elsewhere,
            "carried": self.carried,
            "others": self.others,
            "ops": self.ops,
            "missed": len(self.missed),
            "pad_gone": self.pad_gone,
            "origin": self.origin,
            # the screen its last `screens.read` named: the one it is editing. Never what is in the document.
            "editing": self.editing,
            "editing_op": self.editing_op if self.editing else None,
            "refused": self.refused,  # its last try, where that was not drawn: {screen, at, errors, problems}
            "all": bool(self.consent.get("all")),  # False: a picked list, which `screens.read` refuses (HA-176)
        }


def hub_address(hass: HomeAssistant) -> str:
    """The hub this home talks to: a cloud address typed in the options wins, then the service the account signed in
    with, else the one every installation shares. Never empty, so connecting an assistant asks nothing of the person
    first; nothing is dialled until a grant is open or being made."""
    settings = hass.data.get(SETTINGS)
    if typed := ((settings.data.get(CONF_CLOUD) if settings else None) or "").strip().rstrip("/"):
        return typed
    account = hass.data.get(ACCOUNT)
    return account.client.base if account is not None else DEFAULT_CLOUD_URL


def assistant_host(hass: HomeAssistant) -> str:
    """The host the MCP server is on: the LumiLang MCP server option when one names a self-hosted one, else the hub."""
    settings = hass.data.get(SETTINGS)
    return proto.mcp_host(settings.data.get(CONF_LUMILANG_MCP) if settings else None, hub_address(hass))


def mcp_address(hass: HomeAssistant) -> str:
    """The MCP server address a person pastes into their assistant."""
    return proto.mcp_address(assistant_host(hass))


class Assistants:
    """The connected assistants and the socket they ride; the answerers of `bindings.list` and `document.check`."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.grants: dict[str, Grant] = {}
        self.ending: dict[
            str, dict[str, Any]
        ] = {}  # id: {kind, name, owner}, revoked here and not yet confirmed by the hub
        self.unknown: list[dict[str, Any]] = []  # {id, kind, name}: what the hub lists and Home Assistant never made
        self.unknown_count = 0
        self._creating = asyncio.Lock()
        self._listeners: list[Callable[[], None]] = []  # `link/subscribe`: told after every change a page shows
        self._opening: str | None = None  # the grant being made: neither unknown nor to be ended meanwhile
        self._again: CALLBACK_TYPE | None = None
        self.relay = Relay(
            hass,
            lambda: hub_address(hass),
            self.handle,
            self._needed,
            self._on_event,
        )
        self.studio: Any = None  # studio.Studio, set at setup: it shares this socket
        self.relay.on_change = self._changed
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.links", private=True)
        self._syncing = asyncio.Lock()
        self._restoring: asyncio.Task[None] | None = None  # the catch-up after a restart; it must not outlive the stop

    async def async_load(self) -> None:
        """The grants of before a restart that have not ended; the socket is dialled again and what was missed pulled.
        A grant stored before the account route existed was a trial link and stays one: it keeps working at the address
        the person pasted until it expires, and stands in the list with that end time.
        A copy of another installation (a backup restored elsewhere) renews its identity and takes none of them: they
        are the other home's. Their history stays."""
        now = time.time()
        data = await self._store.async_load() or {}
        stored, ending = [*data.get("links", []), *data.get("grants", [])], data.get("ending", {})
        if await installation(self.hass).async_load(make=False) == "restored":
            if stored or ending:
                await self._store.async_save({"links": []})
            self.audit(
                f"Assistant identity renewed: this Home Assistant was restored from a backup or copied; "
                f"{len(stored)} connected assistants from before are not used here"
            )
            return
        for kept in stored:
            grant = Grant(**{"seen": None} | {k: kept[k] for k in KEPT if k in kept})
            grant.carried = grant.carried or "kind" not in kept  # written before the account route was one of two
            waited = grant.kind == proto.KIND_ACCOUNT  # taken while Home Assistant was off, perhaps: the hub says
            kept = proto.ENDED_KEPT if waited else 0  # one whose time is up can still be extended
            if _unexpired(grant.until and grant.until + kept, now) and (
                grant.first_seen or waited or _unexpired(grant.unused_until, now)
            ):
                self.grants[grant.id] = grant
                self._arm(grant)
        self.ending = {i: e for i, e in ending.items() if isinstance(e, dict) and e.get("kind") in KINDS}
        if self.grants or self.ending:  # after start: the cloud address and the account are set up after this
            async_at_started(self.hass, self._restored)

    async def _restored(self, _hass: HomeAssistant | None = None) -> None:
        """Dial for the restored links and catch up, again with backoff until the socket answers or no link is left."""

        async def run() -> None:
            delay = RESTORE_RETRY[0]
            while self._needed() and not await self._resync(dial=True):
                await asyncio.sleep(delay)
                delay = min(delay * 2, RESTORE_RETRY[1])

        self._restoring = self.hass.async_create_background_task(run(), "lumilang assistant restore")

    def _kept(self) -> dict[str, Any]:
        """`links` holds trial links alone, as every release writes it: 0.3.0 fails to start on a row without an end."""
        rows: dict[str, list[dict[str, Any]]] = {kind: [] for kind in KINDS}
        for grant in self.grants.values():
            rows[grant.kind].append({k: getattr(grant, k) for k in KEPT})
        return {
            "links": rows[proto.KIND_TRIAL],
            "grants": rows[proto.KIND_ACCOUNT],
            "ending": {i: dict(row) for i, row in self.ending.items()},
        }

    def _save(self) -> None:
        self._store.async_delay_save(self._kept, 0)
        self.notify()

    @callback
    def listen(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Call `listener` after every change of what `status` answers (a call by an assistant, a connection made, taken
        or ended): the pages learn of it by push, not by asking again (HA-176)."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @callback
    def notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    def _touch(self, grant: Grant) -> None:
        """Note it was just used. Written at most once a minute: an assistant asks many times in a row, and the list
        reads the time from memory anyway."""
        now, before = time.time(), grant.last_used
        grant.last_used = now
        if before is None or now - before >= 60:
            self._save()
        else:
            self.notify()

    def _arm(self, grant: Grant) -> None:
        """The timers that end it. An account's grant ends only while it waits, and the hub is asked first: an
        assistant may have taken it while the socket was down. `callback` keeps each on the event loop; without it
        Home Assistant runs the timer in an executor thread, where `_forget` writing the logbook is an error."""
        now = time.time()

        @callback
        def unused(_now: datetime) -> None:
            if grant.first_seen:
                return
            if grant.kind == proto.KIND_ACCOUNT:
                self.hass.async_create_background_task(self._retry(), "lumilang assistant resync")
            else:
                self._forget(grant.id, "unused")

        @callback
        def expired(_now: datetime) -> None:
            if grant.kind != proto.KIND_ACCOUNT:
                self._forget(grant.id, "expired")
            elif grant.first_seen:
                self._over(grant)

        for cancel in grant.timers:
            cancel()
        slack = GRACE if grant.kind == proto.KIND_ACCOUNT else 0.0  # the hub's clock may be a little behind
        if grant.over():
            gone = callback(lambda _now: self._forget(grant.id, "can no longer be extended"))
            grant.timers = [async_call_later(self.hass, max(0.0, grant.until + proto.ENDED_KEPT - now), gone)]
            return
        ends = ((grant.until, expired), (grant.unused_until and grant.unused_until + slack, unused))
        grant.timers = [async_call_later(self.hass, max(0.0, end - now), then) for end, then in ends if end]

    @callback
    def _over(self, grant: Grant) -> None:
        """The time the person chose is up: said in the list and the logbook, and the socket rests if nothing else
        needs it. The hub keeps the end itself; Home Assistant answers nothing after it either."""
        self._arm(grant)
        self._save()
        self.audit(f"Assistant {grant.id[:8]}: its time is over")
        self._rest()

    def look(self, link: Grant) -> dict[str, Any] | None:
        """The home's look for an assistant on `link`: the `dn/lumilang/theme` a panel showing HA's look is sent, in the
        mode HA was in when the link was made (else as a panel takes it). Colours only: it is no part of the consent."""
        return theme_for(self.hass, {"theme": looks.DEFAULT_THEME}, link.mode)

    def audit(self, message: str) -> None:
        """A logbook line: what was done, never what was shared."""
        self.hass.bus.async_fire("logbook_entry", {"name": "LumiLang", "message": message, "domain": DOMAIN})

    def status(self) -> dict[str, Any]:
        """Everything the page needs: the MCP server address, whether somebody is signed in (what `create` goes by),
        and every connection: connected, being ended, and unknown here."""
        address, account = hub_address(self.hass), self.hass.data.get(ACCOUNT)
        confirmed = signed_in(self.hass)
        return {
            "address": mcp_address(self.hass),
            "signed_in": confirmed.status() if confirmed else None,
            "account_state": account.state if account else None,
            "insecure": address_problem(address) == "insecure",  # typed, but plain http outside the home network
            "unusable": address_problem(address) == "off",  # typed, and not a web address at all
            # the account is linked to another service than the typed address names: its bearer is not sent there
            "account_elsewhere": account is not None and not account.serves(address),
            "state": self.relay.state,
            "assistants": [grant.view() for grant in self.grants.values()],
            "ending": [{"id": i, "kind": row["kind"], "name": row["name"]} for i, row in self.ending.items()],
            "unknown": self.unknown,
            "unknown_count": self.unknown_count,
            "max": MAX_ASSISTANTS,
            # INTERIM (SRV-24): who HA signs in as; the identity's dates only, never its id or secret
            "identity": {
                "kind": "account" if account else "installation",
                **installation(self.hass).view(),
            },
        }

    async def reset_identity(self) -> dict[str, Any]:
        """Reset the assistant identity: every open link is revoked at the cloud, the hub is asked to retire the old
        installation, and a new id and secret are made. {revoked, unreached, hub}: links the cloud confirmed, links it
        could not be told about (ended here all the same), and what the hub said ("retired", "unsupported" while it has
        no retire, "unreachable", "account" when an account is linked, "unused" when the hub never saw it)."""
        ended = [await self._revoke(link_id) for link_id in list(self.grants)]  # the socket stays for the retire
        revoked, unreached = ended.count(True), ended.count(False)
        ident = installation(self.hass)
        if self.hass.data.get(ACCOUNT) is not None:
            hub = "account"
        elif not ident.view()["used"]:
            hub = "unused"
        else:
            try:
                await self.relay.request(proto.INSTALLATION_RETIRE, {})
                hub = "retired"
            except RelayError as err:
                hub = "unsupported" if err.code == "op_unknown" else "unreachable"
        # The new identity cannot speak for the old one's links: they lapse, and nothing here answers them.
        self.ending = {i: row for i, row in self.ending.items() if row["kind"] == proto.KIND_ACCOUNT}
        await self._store.async_save(self._kept())
        await self.relay.async_close()
        await ident.renew("reset")
        self.relay.keep()  # a linked account's socket for the studio dials again
        self.audit(f"Assistant identity reset: {revoked + unreached} connected assistants ended, hub {hub}")
        return {"revoked": revoked, "unreached": unreached, "hub": hub}

    @callback
    def _changed(self) -> None:
        self.notify()  # the socket's state is part of the status
        if self.relay.state == "online":
            self.hass.async_create_background_task(self._resync(), "lumilang assistant resync")

    async def _listed(self, op: str, key: str, name: str) -> dict[str, dict[str, Any]]:
        """The hub's rows for this home by id."""
        return _rows((await self.relay.request(op, {}) or {}).get(key), name)

    async def _resync(self, dial: bool = False) -> bool:
        """After a redial or a restart: end what is still to be ended, drop what the hub no longer has, take the news
        of what it has, and show the rows Home Assistant did not make (HA-105). Then pull every pad version the
        history lacks (pushes that came while the socket was down), unasked. False when the cloud could not be asked.
        `dial`: the catch-up after a restart may open the socket; a resync riding one may not."""
        async with self._syncing:  # a restart's resync and the socket coming up must not pull the same version twice
            if not dial and self.relay.state != "online":
                return False  # the socket went while this was queued; a resync rides a connection, it never makes one
            waits: dict[str, dict[str, Any]] = {}  # one that waits in another home of the account, which may end it
            known = {i: grant.kind for i, grant in self.grants.items()}  # made before the hub was asked
            try:
                for ended in list(self.ending):
                    await self._end(ended)
                held = {proto.KIND_TRIAL: await self._listed(proto.LINK_LIST, "links", "link_id")}
                try:
                    answer = await self.relay.request(proto.GRANT_LIST, {}) or {}
                    held[proto.KIND_ACCOUNT] = _rows(answer.get("grants"), "grant_id")
                    waits = _rows([answer.get("waiting_elsewhere")], "grant_id")
                except RelayError as err:
                    if err.code not in ("op_unknown", "account_needed"):
                        raise  # else: this hub, or this sign-in, says nothing about them, so nothing is dropped
            except RelayError as err:
                _LOGGER.info("connected assistants resync: %s", err.code)
                return False
            for link_id, kind in known.items():
                if kind in held and link_id not in held[kind]:
                    stranger = self._strange(self.grants[link_id].owner) if link_id in self.grants else False
                    self._forget(link_id, STRANGE if stranger else "ended")
            for grant_id, row in held.get(proto.KIND_ACCOUNT, {}).items():
                self._claimed(grant_id, row)
            strange = [
                {"id": i, "kind": kind, "name": _name(row.get("name"))}
                for kind, rows in held.items()
                for i, row in rows.items()
                if i not in self.grants and i not in self.ending and i != self._opening
            ]
            strange += [{"id": i, "kind": proto.KIND_ACCOUNT, "name": None, "waits": True} for i in waits]
            self.unknown, self.unknown_count = strange[-MAX_UNKNOWN:], len(strange)
            for link in list(self.grants.values()):
                if link.kind == proto.KIND_ACCOUNT:
                    continue  # its scratchpads are the account's, not this home's
                await self._gap(link)
                if link.missed:
                    try:
                        added = await self.catch_up(link.id)
                    except RelayError:
                        continue  # still counted as missed: the page offers Catch up
                    self.audit(f"Assistant {link.id[:8]}: {added} missed versions caught up")
            self._rest()
            return True

    @callback
    def _claimed(self, grant_id: str, row: dict[str, Any]) -> None:
        """What the hub says about a grant Home Assistant made: who took it, and when it was last used."""
        grant, at = self.grants.get(grant_id), _epoch(row.get("claimed_at"))
        if grant is None:
            return
        wanted = row.get("elsewhere") if at is None else None
        grant.elsewhere = (
            {
                "name": _name(wanted.get("name")),
                "host": _host(wanted.get("host")),
                "revoked": bool(wanted.get("revoked")),
            }
            if isinstance(wanted, dict)
            else None
        )
        if at is None:
            return
        # The chosen end holds here: the hub may name an earlier one, never a later one, and one from before the choice
        # names none.
        ends = (_epoch(row.get("until")), grant.until or grant.chosen_end(min(at, time.time())))
        until = min((end for end in ends if end), default=None)
        moved, grant.until = until != grant.until, until
        grant.first_seen = grant.first_seen or at
        grant.name, grant.host = grant.name or _name(row.get("name")), grant.host or _host(row.get("host"))
        grant.last_used = max(filter(None, (grant.last_used, _epoch(row.get("last_used")), at)))
        news, grant.told = not grant.told, True
        self._save()
        if moved:
            self._arm(grant)
        if news:
            self.audit(
                f"Assistant {grant_id[:8]} connected: it calls itself {grant.name or 'nothing'}, "
                f"from {grant.host or 'an unknown address'}"
            )
            self.hass.async_create_task(self._tell_who(grant), "lumilang assistant connected")

    async def _tell_who(self, grant: Grant) -> None:
        """The wait may last days, so the person need not be looking when an assistant takes the connection: Home
        Assistant says which one did, and where to end it (HA-176)."""
        # The notification is markdown and the name the assistant's: nothing in it may make a link or a picture.
        name = _name(re.sub(r"[^\w' -]+", " ", grant.name)) if grant.name else None
        who = " ".join(filter(None, (name, grant.host and f"(`{grant.host}`)")))
        text = await messages.async_text(self.hass, "taken" if who else "taken_nameless", name=who)
        title = await messages.async_text(self.hass, "taken_title")
        if grant.id in self.grants:
            persistent_notification.async_create(self.hass, text, title, f"{DOMAIN}_taken_{grant.id}")

    async def _gap(self, grant: Grant) -> None:
        """Which pad versions the cloud holds that the history lacks (pushes that never arrived); only counted here."""
        try:
            result = await self.relay.request(proto.PAD_VERSIONS, {"link_id": grant.id})
        except RelayError:
            grant.pad_gone = True  # expired or deleted while away: the history keeps what it has
            return
        grant.pad_gone = False
        history = self.hass.data[HISTORY]
        grant.missed, grant.listed = [], {}
        for pad in (result or {}).get("pads", []):
            if not isinstance(pad, dict):
                continue
            versions = [
                v
                for v in pad.get("versions", [])
                if isinstance(v, dict) and isinstance(v.get("sha256"), str) and type(v.get("seq")) is int
            ]
            if not versions:
                continue
            versions.sort(key=lambda v: v["seq"])
            if versions[0]["seq"] == 1 and grant.origin:
                await history.async_known(versions[0]["sha256"])  # the start HA uploaded
            pad_id = str(pad.get("pad_id"))
            grant.listed[pad_id] = versions[-1]["seq"]
            # a return from before returns were counted may be one that was deleted: none of those is listed
            seen = versions[-1]["seq"] if grant.seen is None else grant.seen.get(pad_id, 0)
            numbered = [(v["seq"], v["sha256"]) for v in versions]
            lacks = history.lacks(grant.id, numbered, seen, grant.owed.get(pad_id, []))
            grant.missed += [
                {"pad_id": pad_id, "seq": v["seq"], "sha": v["sha256"], "at": v.get("at"), "again": lacks[v["seq"]]}
                for v in versions
                if v["seq"] in lacks
            ]
        if not grant.missed:
            self._caught_up(grant, {})
        if grant.missed:
            self.audit(f"Assistant {grant.id[:8]}: {len(grant.missed)} versions were missed")

    def _caught_up(self, grant: Grant, owed: dict[str, list[int]]) -> None:
        """The history has every version the pads had when they were asked, but the returns in `owed`: those are asked
        for again on the next reconnect."""
        grant.missed = []
        if (grant.seen, grant.owed) != (grant.listed, owed):
            grant.seen, grant.owed = dict(grant.listed), owed
            self._save()

    async def catch_up(self, link_id: str) -> int:
        """Pull each missed version and keep it as an entry marked caught up; how many were new. Not drawn here:
        Try it draws it with this Home Assistant's own renderer, so it may differ slightly from the cloud's picture."""
        if (link := self.grants.get(link_id)) is None:
            raise RelayError("unknown_link")
        added = 0
        history = self.hass.data[HISTORY]
        owed: dict[str, list[int]] = {}
        for v in list(link.missed):
            document = await self._pull_document(link_id, v["pad_id"], v["seq"])
            if document is None:
                if v["again"]:
                    owed.setdefault(v["pad_id"], []).append(v["seq"])
                continue
            document, ref = self._edited(link, document, None)  # as a push of it would have been
            if not v["again"] and history.has(digest(document)):
                await history.async_known(v["sha"])  # held already: not pulled again on the next reconnect
                continue
            source = await screen_read.source(self.hass, ref)
            found = await catalog.findings(
                self.hass,
                link.consent,
                document,
                handled={**(await self.own_sidecar(link.origin))["actions"], **source["actions"]},
                bound={*source["bindings"], *source["state"]},
            )
            await history.async_add(
                link_id,
                document,
                [],
                found,
                None,
                pad_version=v["sha"],
                caught_up=True,
                again=v["again"],
                theme=self.look(link),
                when=v["at"] if isinstance(v.get("at"), str) else None,
                screen=ref,
                read=None if ref else link.read,
            )
            added += 1
        self._caught_up(link, owed)
        return added

    async def _pull_document(self, link_id: str, pad_id: str, seq: int) -> dict[str, Any] | None:
        """The LumiLang document of a pad version, pulled in chunks and checked against its hash; None if it has
        none."""
        base = {"link_id": link_id, "pad_id": pad_id, "seq": seq}
        files = ((await self.relay.request(proto.PAD_PULL, base)) or {}).get("files", [])
        name = next((f for f in files if isinstance(f, dict) and str(f.get("path")).endswith(".lumi.json")), None)
        if name is None or not isinstance(name.get("size"), int) or name["size"] > MAX_PAD:
            return None
        raw = b""
        while len(raw) < name["size"]:
            part = await self.relay.request(proto.PAD_PULL, {**base, "path": name["path"], "offset": len(raw)})
            chunk = proto.text_of(part or {})
            if not chunk:
                return None
            raw += chunk
        if hashlib.sha256(raw).hexdigest() != name.get("sha256"):
            return None
        try:
            document = json.loads(raw)
        except ValueError:
            return None
        return document if isinstance(document, dict) else None

    def handed_over(self, link_id: str) -> None:
        """The cloud took the pad and ended the link: forgotten here without a revoke."""
        self._forget(link_id, "handed over")

    def _forget(self, link_id: str, why: str) -> None:
        if (link := self.grants.pop(link_id, None)) is None:
            return
        for cancel in link.timers:
            cancel()
        persistent_notification.async_dismiss(self.hass, f"{DOMAIN}_taken_{link_id}")
        self._save()
        self.audit(f"Assistant {link_id[:8]} {why}")
        self._rest()

    def _needed(self) -> bool:
        """Whether the socket has something to do: the studio, or a connection to serve or to end that this sign-in
        can speak for (an account's only while the account is)."""
        kinds = [grant.kind for grant in self.grants.values() if not grant.over()] + [
            row["kind"] for row in self.ending.values()
        ]
        ours = proto.KIND_TRIAL in kinds or (proto.KIND_ACCOUNT in kinds and linked(self.hass) is not None)
        return ours or (self.studio is not None and self.studio.wanted())

    @callback
    def _rest(self) -> None:
        """Close the socket when nothing needs it any more."""
        if not self._needed():
            self.hass.async_create_background_task(self.relay.async_close(), "lumilang relay close")

    async def pad(self, design_id: str | None) -> dict[str, Any] | None:
        """The design as the start of the assistant's pad, in the hub's shape: every page as a document of its own,
        the sidecar (bindings and actions, so entity ids are real) and an origin tag; None to start empty."""
        if design_id is None:
            return None
        design = self.hass.data[DESIGNS].get(design_id)
        if design is None:
            raise RelayError("no_design")
        board = design["board"] or next(iter(CATALOGUE))
        # The hub's checker refuses `states` (UI-66): the pad is `while`, as a panel announcing it is sent.
        first = await async_compile(
            self.hass, design["spec"], board, 0, design.get("area_id"), caps=_PAD_CAPS, named=True
        )
        screens = [first]
        if first["pages"] > 1 and PAGE_KEY not in first["state"]:  # one document per page, not one holding them all
            screens += [
                await async_compile(
                    self.hass, design["spec"], board, n, design.get("area_id"), caps=_PAD_CAPS, named=True
                )
                for n in range(1, first["pages"])
            ]
        if len(screens) > proto.MAX_DOCUMENTS:
            raise RelayError("pad_too_big")
        bindings: dict[str, Any] = {}
        actions: dict[str, Any] = {}
        for screen in screens:
            bindings |= screen["bindings"]
            actions |= screen["actions"]
        pad: dict[str, Any] = {
            "documents": [
                {"slug": f"page-{n}", "document": trend_before(s["document"])} for n, s in enumerate(screens, 1)
            ],
            "origin": proto.origin_tag(design["id"], design["rev"]),
        }
        if bindings or actions:
            pad["sidecar"] = {"bindings": bindings, "actions": actions}
        if len(json.dumps(pad)) > MAX_PAD:
            raise RelayError("pad_too_big")
        return pad

    async def own_sidecar(self, ref: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
        """The bindings and actions Home Assistant compiles for the design (its id and rev) a pad started from, none
        once it changed: tiles are named by position, so after an edit `t0` may be another device."""
        try:
            design = self.hass.data[DESIGNS].get(ref["id"]) if ref else None
            pad = await self.pad(ref["id"]) if ref and design and design["rev"] == ref["rev"] else None
        except RelayError:  # the design is gone, or has outgrown a pad
            pad = None
        own = (pad or {}).get("sidecar") or {}
        return {k: own.get(k) or {} for k in ("bindings", "actions")}

    async def preview(self, design_id: str | None, raw: dict[str, Any] | None) -> dict[str, Any]:
        """Exactly what an assistant connected now would share, and the hash a create must quote."""
        domains, safety = catalog.counts(self.hass)
        consent = catalog.normalise(raw, domains)
        shown = await catalog.build(self.hass, consent)
        pad = await self.pad(design_id)
        text = json.dumps([pad["documents"], pad.get("sidecar")]) if pad else ""
        entity_ids = [e for e in self.hass.states.async_entity_ids() if e in text]
        return {
            "consent": consent,
            "domains": [
                {"domain": d, "count": n, "ticked": d in consent["domains"]} for d, n in sorted(domains.items())
            ],
            "safety": [{"group": g, "count": n, "ticked": g in consent["safety"]} for g, n in sorted(safety.items())],
            "catalog": shown,
            "pad": {
                "origin": proto.origin_ref(pad["origin"]),
                "documents": len(pad["documents"]),
                "sidecar": "sidecar" in pad,
                "entity_ids": entity_ids,
                "bytes": len(text),
            }
            if pad
            else None,
            # What the person chose, not what the home holds this minute: values move, entities come and go (an event
            # entity a minute), a compiled page has a clock. The hash is the consent (domains, safety, names, areas,
            # exclusions) and the design by id, revision and the entity ids it hands over: an edit asks again.
            "sha": catalog.sha_of(consent, pad and {"origin": pad["origin"], "entity_ids": entity_ids}),
        }

    async def create(
        self,
        design_id: str | None,
        raw: dict[str, Any] | None,
        accepted: str,
        mode: str | None = None,
        kind: str = proto.KIND_ACCOUNT,
        lifetime: int | None = None,
        replace: bool = False,
    ) -> dict[str, Any]:
        """Connect an assistant after the person accepted `accepted` (a preview's hash). `kind`: through the account
        sign-in, which opens a connection the first assistant of that account takes and keeps for `lifetime` seconds
        from then on (None, as a page from before the choice asks: until it is revoked), or a trial link, whose secret
        address is returned this once. `replace`: the person wants it in place of one that still waits, here or in
        another home of the account. `mode`: HA's light or dark as the person sees it, the look it draws in.

        The hub is asked last, after every refusal this can make, so no flow that stops short leaves a credential
        behind (`discovery_lan.async_join` minted a panel login before the panel had confirmed it and a cancelled
        dialog stranded it)."""
        async with self._creating:
            self._room()
            if kind == proto.KIND_ACCOUNT:
                if design_id is not None:
                    raise RelayError("design_by_link")  # a grant has no pad: a design travels with a trial link
                await self._verified()
            shown = await self.preview(design_id, raw)
            if shown["sha"] != accepted:
                raise RelayError("consent_stale")
            pad = await self.pad(design_id)
            if kind == proto.KIND_ACCOUNT:
                link_id, until, unused = await self._open_grant(lifetime, replace)
                url = mcp_address(self.hass)
            else:
                asked = {"pad": pictures.blanked(pad)} if pad else {}
                result = await self.relay.request(proto.LINK_CREATE, asked) or {}
                link_id, secret = result.get("link_id"), result.get("secret")
                until, unused = _epoch(result.get("until")), _epoch(result.get("unused_until"))
                if not (isinstance(link_id, str) and isinstance(secret, str) and until and unused):
                    raise RelayError("bad_answer")
                url = proto.trial_url(assistant_host(self.hass), secret)
            shares = len(shown["catalog"]["entities"])
            grant = Grant(
                link_id,
                until,
                unused,
                shown["consent"],
                proto.origin_ref(pad["origin"]) if pad else None,
                kind=kind,
                shares=shares,
                owner=self.relay.signed_as,
                mode=mode if mode in MODES else None,
                told=kind != proto.KIND_ACCOUNT,
                lifetime=lifetime if kind == proto.KIND_ACCOUNT else None,
            )
            self.grants[link_id] = grant
            if replace:
                away = [row for row in self.unknown if row.get("waits")]
                self.unknown = [row for row in self.unknown if row not in away]
                self.unknown_count -= len(away)
            self.ending.pop(link_id, None)
            self._opening = None
            self._arm(grant)
            self._save()
        if kind == proto.KIND_TRIAL:
            await self._known_at_start(grant)
        if pad:  # the uploaded start is the history's first entry
            start = pad["documents"][0]["document"]
            own = (pad.get("sidecar") or {}).get("actions") or {}
            found = await catalog.findings(self.hass, grant.consent, start, handled=own)
            await self.hass.data[HISTORY].async_add(link_id, start, [], found, None, theme=self.look(grant))
        self.audit(f"Assistant {link_id[:8]} may connect ({kind}); shares {shares} entities")
        return {"link_id": link_id, "kind": kind, "expires_at": grant.expires_at(), "url": url}

    def _room(self) -> None:
        if sum(not grant.over() for grant in self.grants.values()) >= MAX_ASSISTANTS:
            raise RelayError("too_many_links")

    async def _verified(self) -> None:
        """The service confirms the sign-in now; anything else counts as signed out."""
        account = self.hass.data.get(ACCOUNT)
        if account is not None:
            await account.async_update()
        if signed_in(self.hass) is None:
            raise RelayError("no_account" if account is None or account.state == SIGNED_OUT else "account_unreachable")

    async def _open_grant(self, lifetime: int | None, replace: bool) -> tuple[str, None, float]:
        """Open a grant that waits for its assistant: (id, no end yet, the end of the wait). Its id is chosen and
        written down as one to end before the hub is asked, so one whose answer never comes is ended, not left."""
        grant_id = secrets.token_hex(16)
        self._opening = grant_id
        self.ending[grant_id] = {"kind": proto.KIND_ACCOUNT, "name": None, "owner": self.relay.signed_as}
        await self._store.async_save(self._kept())
        try:
            ask = {"grant_id": grant_id}
            chosen = {"lifetime_s": lifetime} if lifetime else {}
            try:
                result = await self.relay.request(
                    proto.GRANT_CREATE, {**ask, **chosen, **({"replace": True} if replace else {})}
                )
            except RelayError as err:
                if err.code != "args_invalid" or not (lifetime or replace):
                    raise
                # A hub from before the choice: it waits ten minutes and knows no end, so Home Assistant keeps it alone.
                result = await self.relay.request(proto.GRANT_CREATE, ask)
            result = result or {}
            if result.get("grant_id") != grant_id or not (waits := _epoch(result.get("claim_until"))):
                raise RelayError("bad_answer")
        except BaseException as err:
            self._opening = None
            self.ending[grant_id]["owner"] = self.relay.signed_as  # the socket it was asked on
            if isinstance(err, RelayError) and err.code not in ("offline", "timeout", "bad_answer", "internal"):
                self.ending.pop(grant_id, None)  # refused: the hub made none
                self._save()
                if err.code == "grant_waiting":
                    await self._resync()  # so that the list says which one waits, and where
            else:
                self._end_later()
            raise
        return grant_id, None, waits

    async def _known_at_start(self, link: Grant) -> None:
        """What the link's pad holds as it is made (the cloud's own blank start, or the design HA uploaded) is no
        assistant's version: remembered as known, so a catch-up never adds it as an empty "No picture yet" version.
        A cloud that can't be asked now leaves it to `_gap` as before."""
        try:
            result = await self.relay.request(proto.PAD_VERSIONS, {"link_id": link.id})
        except RelayError:
            return
        history = self.hass.data[HISTORY]
        for pad in (result or {}).get("pads", []):
            for v in pad.get("versions", []) if isinstance(pad, dict) else []:
                if isinstance(v, dict) and isinstance(v.get("sha256"), str):
                    await history.async_known(v["sha256"])

    async def widen(self, link_id: str, accepted: str) -> None:
        """The person accepted that this account connection reads everything (`accepted`: that preview's hash). What a
        connection may read is Home Assistant's alone to say, so the assistant keeps the one it holds: the hub gives an
        assistant that holds one no second, and one opened beside it would wait its ten minutes in vain (HA-176)."""
        shown = await self.preview(None, {"all": True})
        if shown["sha"] != accepted:
            raise RelayError("consent_stale")
        grant = self.grants.get(link_id)  # after the wait above: it may have ended meanwhile
        if grant is None or grant.kind != proto.KIND_ACCOUNT:
            raise RelayError("unknown_link")
        grant.consent = shown["consent"]
        grant.shares = len(shown["catalog"]["entities"])
        self._save()
        self.audit(f"Assistant {link_id[:8]} may now read the whole home; shares {grant.shares} entities")

    async def extend(self, link_id: str, lifetime: int) -> float:
        """The person gives an account connection a new end, `lifetime` seconds from now, also after it ended: the
        same assistant goes on without signing in again. One made without an end stays as it is."""
        grant = self.grants.get(link_id)
        if grant is None or grant.kind != proto.KIND_ACCOUNT or grant.until is None:
            raise RelayError("unknown_link")
        await self._verified()
        if grant.over():
            self._room()
        try:
            result = await self.relay.request(proto.GRANT_EXTEND, {"grant_id": link_id, "lifetime_s": lifetime}) or {}
        except RelayError as err:
            if err.code != "grant_unknown":
                raise
            await self._resync()  # it connected again by itself, or too late: the list says which
            raise RelayError("unknown_link") from err
        if (until := _epoch(result.get("until"))) is None:
            raise RelayError("bad_answer")
        if link_id not in self.grants:  # revoked while the hub was asked
            raise RelayError("unknown_link")
        grant.lifetime = lifetime
        until = grant.until = min(until, time.time() + lifetime)  # never longer than the person just chose
        self._arm(grant)
        self._save()
        self.relay.keep()
        self.audit(f"Assistant {link_id[:8]}: extended to {dt_util.utc_from_timestamp(until).isoformat()}")
        return until

    async def revoke(self, link_id: str) -> bool:
        """End a connection, one Home Assistant does not know included. It reads nothing from here on, whatever the
        hub answers; whether the hub confirmed it. Until it does the connection stands in the list as being ended."""
        confirmed = await self._revoke(link_id)
        self._rest()
        return confirmed

    async def _revoke(self, link_id: str) -> bool:
        grant = self.grants.get(link_id)
        found = next((row for row in self.unknown if row["id"] == link_id), None)
        if grant is None and found is None and link_id not in self.ending:
            raise RelayError("unknown_link")
        if grant is not None:
            self.ending[link_id] = {"kind": grant.kind, "name": grant.name, "owner": grant.owner}
            self._forget(link_id, "revoked")
        elif found is not None:
            self.ending[link_id] = {"kind": found["kind"], "name": found["name"], "owner": self.relay.signed_as}
            self.unknown.remove(found)
            self.unknown_count -= 1
        await self._store.async_save(self._kept())
        if (confirmed := await self._end(link_id)) is None:
            raise RelayError("grant_taken")
        return confirmed

    async def _end(self, link_id: str) -> bool | None:
        """Ask the hub to end one; it leaves `ending` only when the hub says it did. None: another home has it now."""
        row = self.ending.get(link_id)
        if row is None or link_id == self._opening:
            return False
        if row["kind"] == proto.KIND_ACCOUNT and linked(self.hass) is None:
            return False  # only that account can: asked again once it is signed in
        ask = (
            (proto.GRANT_REVOKE, {"grant_id": link_id})
            if row["kind"] == proto.KIND_ACCOUNT
            else (proto.LINK_REVOKE, {"link_id": link_id})
        )
        try:
            result = await self.relay.request(*ask)
            if not isinstance(result, dict) or result.get("revoked") is not True:
                raise RelayError("bad_answer")
        except RelayError as err:
            _LOGGER.info("ending an assistant's connection: %s", err.code)
            if err.code == "grant_taken":  # it waited in another home, whose assistant was faster: ended there
                self.ending.pop(link_id, None)
                self._save()
                return None
            self._end_later()
            return False
        self.ending.pop(link_id, None)
        self._save()
        if self._strange(row.get("owner")):  # the hub says "revoked" of what it does not find, too
            self.audit(f"Assistant {link_id[:8]} {STRANGE}; the cloud could not end it")
            return False
        self.audit(f"Assistant {link_id[:8]}: the cloud confirmed that it is ended")
        return True

    def _strange(self, owner: str | None) -> bool:
        """Whether the hub that just answered took Home Assistant for somebody else than the one it was made as; what
        was stored without an owner is ours."""
        return owner is not None and owner != self.relay.signed_as

    async def move(self, link_id: str) -> None:
        """The person confirmed it: the assistant that wants the waiting connection leaves its other home."""
        if (grant := self.grants.get(link_id)) is None or grant.kind != proto.KIND_ACCOUNT:
            raise RelayError("unknown_link")
        await self._verified()
        try:
            taken = await self.relay.request(proto.GRANT_MOVE, {"grant_id": link_id})
        except RelayError as err:
            if err.code == "grant_not_wanted":
                await self._resync()  # it came by itself, or too late: the list says which
            raise
        self._claimed(link_id, taken or {})

    def _end_later(self) -> None:
        """Ask again in a while; the socket coming up asks sooner."""
        if self._again is not None:
            return

        @callback
        def again(_now: datetime) -> None:
            self._again = None
            if self._unsettled() and self._needed():
                self.hass.async_create_background_task(self._retry(), "lumilang assistant end")

        self._again = async_call_later(self.hass, END_RETRY, again)

    def _unsettled(self) -> bool:
        """Whether only the hub can say how something stands: an end not confirmed, or a wait that is over."""
        now = time.time()
        waits = (g.unused_until for g in self.grants.values() if g.kind == proto.KIND_ACCOUNT and not g.first_seen)
        return bool(self.ending) or any(not _unexpired(end, now) for end in waits)

    async def _retry(self) -> None:
        if not await self._resync(dial=True) and self._unsettled():
            self._end_later()

    async def handle(self, op: str, args: dict[str, Any]) -> Any:
        """What the cloud asks of HA. A grant HA does not know gets nothing, revoked ones included; the studio's ops
        name no grant."""
        if op in proto.STUDIO_OPS:
            if self.studio is None or proto.link_of(args):  # a connected assistant shows nothing on a panel (HA-176)
                raise RelayError("unsupported")
            return await self.studio.handle(op, args)
        link = self.grants.get(proto.link_of(args) or "")
        if link is None or not _unexpired(link.until, time.time()):
            raise RelayError("unknown_link")
        link.ops += 1
        if link.kind == proto.KIND_ACCOUNT:  # the news of its claim may not have come; a trial link's is an event
            link.first_seen = link.first_seen or time.time()
            if link.until is None and link.lifetime:
                link.until = link.chosen_end(time.time())
                self._arm(link)
            if not link.told:
                self.hass.async_create_background_task(self._resync(), "lumilang assistant resync")  # who it is
        self._touch(link)
        self.audit(f"Assistant {link.id[:8]} asked {op}")
        if op == proto.BINDINGS_LIST:  # with the home's look, which the cloud draws in by default
            return {**await catalog.build(self.hass, link.consent), "theme": self.look(link)}
        if op == proto.SCREENS_READ:
            return await self._read_screen(link, args.get("name"))
        if op == proto.HISTORY_ADD:
            return await self._render(link, args)
        if op == proto.HISTORY_REFUSED:
            return self._refused(link, args)
        raise RelayError("unsupported")

    async def _read_screen(self, link: Grant, name: Any) -> dict[str, Any]:
        """The home's screens, or the one `name` means (HA-148). Refused for a connection with a picked list."""
        if not link.consent.get("all"):
            raise RelayError("reconnect_needed")
        if name is not None and not (isinstance(name, str) and 0 < len(name) <= MAX_NAME):
            raise RelayError("bad_args")
        answer, ref = await screen_read.read(self.hass, name)
        if ref is not None:
            before = next((r for r in link.read if (r["kind"], r["id"]) == (ref["kind"], ref["id"])), None)
            # Read again after a change: a version that does not say which one it is of could be of either.
            kept = ref if before in (None, ref) else {k: v for k, v in ref.items() if k != "rev"}
            link.read = [*(r for r in link.read if r is not before), kept][-MAX_READ:]
            link.editing, link.editing_op = ref, link.ops
            self._save()  # `_touch` told the pages of the call; which screen it named is news too
        return answer

    def _edited(self, link: Grant, document: Any, named: Any) -> tuple[Any, dict[str, Any] | None]:
        """(the document with its own id, the screen of this home it is an edit of): the one its id says, else the one
        screen of the name the assistant gives that this connection has read. None where neither says: never the screen
        read last, which is another one as soon as the assistant has two open."""
        document, ref = screen_read.unmarked(self.hass, document)
        if ref is None and isinstance(named, str):
            called = [r for r in link.read if r["name"] == named]
            ref = called[0] if len(called) == 1 else None
        return document, ref

    async def assign(self, entry_id: str, kind: str, screen_id: str) -> dict[str, Any]:
        """The person says which screen a version is of that did not say so itself; it is judged again as that one's."""
        history = self.hass.data[HISTORY]
        entry = history.get(entry_id)
        ref = screen_read.named(self.hass, kind, screen_id)
        if entry is None or ref is None or entry.get("screen"):
            raise RelayError("bad_args")
        read = next((r for r in entry.get("read") or [] if (r["kind"], r["id"]) == (kind, screen_id)), None)
        if read and "rev" in read:
            ref["rev"] = read["rev"]
        source = await screen_read.source(self.hass, ref)
        domains, safety = catalog.counts(self.hass)
        seen = {"domains": sorted(domains), "names": True, "areas": True, "safety": sorted(safety), "exclude": []}
        found = await catalog.findings(
            self.hass,
            seen,
            entry["document"],
            state=entry.get("state"),
            handled=source["actions"],
            bound={*source["bindings"], *source["state"]},
        )
        await history.async_assign(entry, ref, found)
        return ref

    async def _ask_to_save(self, entry: dict[str, Any], wanted: dict[str, Any]) -> str:
        """Put the person's question up: the version waits, and Home Assistant says so. Nothing is saved (HA-149)."""
        said = wanted.get("name") or (entry.get("screen") or {}).get("name")
        # The notification is markdown and the name the assistant's: nothing in it may make a link or a picture.
        name = _name(re.sub(r"[^\w' -]+", " ", said) if isinstance(said, str) else None)
        await self.hass.data[HISTORY].async_save_request(entry, name)
        persistent_notification.async_create(
            self.hass,
            await messages.async_text(self.hass, "save_asked", name=name or "?"),
            await messages.async_text(self.hass, "save_asked_title"),
            f"{DOMAIN}_save_{entry['link']}",
        )
        self.audit(f"Assistant {entry['link']} asked the person to save a version")
        return name or ""

    def _refused(self, link: Grant, args: dict[str, Any]) -> dict[str, Any]:
        """A try the cloud's checker refused, so there is no picture: its problems are shown until the next version of
        the same screen comes. Kept in memory only. `shown` is False where it does not say which screen it was for."""
        _, ref = self._edited(link, {"id": args.get("document_id")}, args.get("screen"))
        rows = args.get("findings") if isinstance(args.get("findings"), list) else []
        said = [
            {k: r[k][:MAX_PROBLEM] for k in ("message", "code", "part") if isinstance(r.get(k), str)}
            for r in rows
            if isinstance(r, dict) and isinstance(r.get("message"), str)
        ]
        if ref is None or not said:
            return {"shown": False}
        count, problems = args.get("errors"), said[:MAX_PROBLEMS]
        link.refused = {
            "screen": ref,
            "at": time.time(),
            "errors": max(count, len(problems)) if type(count) is int else len(said),
            "problems": problems,
        }
        self.notify()
        return {"shown": True}

    async def _render(self, link: Grant, args: dict[str, Any]) -> dict[str, Any]:
        """The cloud drew a document without errors: check it here, keep it, answer with the findings to show."""
        document, base = args.get("document"), args.get("base_version")
        shots = args.get("renderings")
        if shots is None and isinstance(args.get("png"), list):  # the hub's shape: pictures beside one board
            shots = [{"board": args.get("board"), "png": p} for p in args["png"]]
        if not isinstance(shots, list) or not all(isinstance(x, dict) for x in shots) or len(shots) > MAX_RENDERINGS:
            raise RelayError("bad_args")
        actions = args.get("actions")
        document, ref = self._edited(link, document, args.get("screen"))
        was = link.refused["screen"] if link.refused else None
        if was and ref and (was["kind"], was["id"]) == (ref["kind"], ref["id"]):
            link.refused = None  # the assistant got past it
            self.notify()
        source = await screen_read.source(self.hass, ref)
        found = await catalog.findings(
            self.hass,
            link.consent,
            document,
            actions if isinstance(actions, dict) else None,
            args["state"] if isinstance(args.get("state"), dict) else None,
            handled={**(await self.own_sidecar(link.origin))["actions"], **source["actions"]},
            bound={*source["bindings"], *source["state"]},
        )
        board, state, touch = args.get("board"), args.get("state"), args.get("touch_errors")
        drawn = looks.check_message(args.get("theme")) if isinstance(args.get("theme"), dict) else None
        entry = await self.hass.data[HISTORY].async_add(
            link.id,
            document,
            shots,
            found,
            base if isinstance(base, str) else None,
            pad_version=args.get("version_sha256") if isinstance(args.get("version_sha256"), str) else None,
            board=board if isinstance(board, str) else None,
            state=state if isinstance(state, dict) else None,
            touch_errors=touch if type(touch) is int else None,
            theme=_drawn_in(drawn),
            when=args["made_at"]
            if isinstance(args.get("made_at"), str)
            else None,  # a push sent late, once HA was back
            screen=ref,
            read=None if ref else link.read,
        )
        answer = {"entry_id": entry["id"], "findings": found, "errors": entry["errors"], "warnings": entry["warnings"]}
        if isinstance(wanted := args.get("save"), dict):
            answer |= {"save_requested": True, "save_name": await self._ask_to_save(entry, wanted)}
        return answer

    @callback
    def _on_event(self, name: str, args: dict[str, Any]) -> None:
        """The hub says a link was used (first connection, or another address), or a studio screen was saved."""
        if name == proto.EVENT_SCREEN_SAVED and self.studio is not None:
            self.studio.on_saved(args)
            return
        if name == proto.EVENT_GRANT_CLAIMED:
            self._claimed(str(args.get("grant_id")), args)
            if any(grant.over() for grant in self.grants.values()):  # it may have been this assistant's: the hub says
                self.hass.async_create_background_task(self._resync(), "lumilang assistant resync")
            return
        if name == proto.EVENT_GRANT_ENDED:
            if (ended := self.grants.get(str(args.get("grant_id")))) and ended.first_seen and not ended.over():
                ended.until = time.time()  # the hub's clock is ahead of this one
                self._over(ended)
            elif ended and not ended.first_seen:
                self._forget(ended.id, "was ended or replaced in another Home Assistant of the account")
            return
        if name == proto.EVENT_GRANT_ELSEWHERE:
            self._claimed(str(args.get("grant_id")), {"elsewhere": args})
            return
        if name == proto.EVENT_GRANT_MOVED:
            self._forget(str(args.get("grant_id")), "moved to another Home Assistant of the account")
            return
        link = self.grants.get(args.get("link_id") or "")
        if name != proto.EVENT_LINK_USED or link is None:
            return
        link.last_used = time.time()  # saved below with the rest of what this event changes
        if args.get("first") and link.first_seen is None:
            link.first_seen = time.time()
            self.audit(f"Assistant {link.id[:8]} connected for the first time")
        else:
            link.others += 1
            self.audit(f"Assistant {link.id[:8]}: another client connected")
        self._save()

    async def async_stop(self, _event: Event | None = None) -> None:
        if self._again is not None:
            self._again()
        if self._restoring is not None:
            self._restoring.cancel()
        await self.relay.async_stop()


# --- websocket (admin only) -----------------------------------------------------------------


def _drawn_in(checked: dict[str, Any] | None) -> dict[str, Any] | None:
    """The theme an entry was drawn in, as a panel would take it; None when the cloud sent none or one it refuses."""
    if not checked or checked["refused"] or not checked["colors"]:
        return None
    return {k: checked[k] for k in ("seed", "mode", "colors") if k in checked}


_CONSENT = vol.Schema(
    {
        vol.Optional("all"): bool,  # everything is read, nothing picked (HA-146)
        vol.Optional("domains"): [str],
        vol.Optional("names"): bool,
        vol.Optional("areas"): bool,
        vol.Optional("safety"): [str],
        vol.Optional("exclude"): [str],
    }
)
_LIFETIME = vol.All(int, vol.Range(min=proto.LIFETIME_MIN, max=proto.LIFETIME_MAX))
_ASK = {vol.Optional("design_id"): vol.Any(None, str), vol.Optional("consent"): _CONSENT}
_CODES = {
    "off": "link_address_unusable",
    "insecure": "link_insecure",
    "account_elsewhere": "link_account_elsewhere",
    "no_account": "link_sign_in_first",
    "signed_out": "link_signed_out",
    "account_needed": "link_signed_out",
    "account_unreachable": "link_account_unreachable",
    "op_unknown": "link_unsupported",
    "grant_waiting": "link_waiting",
    "grant_limit": "link_full",
    "grant_not_wanted": "link_not_wanted",
    "grant_taken": "link_taken",
    "link_limit": "link_trial_limit",
    "design_by_link": "link_design_by_trial",
    "offline": "link_offline",
    "timeout": "link_timeout",
    "consent_stale": "link_stale",
    "too_many_links": "link_full",
    "no_design": "link_no_design",
    "pad_too_big": "link_pad_big",
    "unknown_link": "link_not_connected",
}


def _fail(connection: websocket_api.ActiveConnection, msg_id: int, err: RelayError) -> None:
    key = _CODES.get(err.code, "link_refused")
    messages.send_error(connection, msg_id, err.code, key)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/link/status"})
@websocket_api.require_admin
@callback
def ws_status(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """{address, signed_in, state, assistants}: the MCP server address, who is signed in, the socket's state, and
    every connected assistant.  @req HA-105"""
    connection.send_result(msg["id"], hass.data[ASSISTANTS].status())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/link/subscribe"})
@websocket_api.require_admin
@callback
def ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """`link/status`'s answer, now and after every change of it: a call by an assistant (which screen it read, when),
    a connection made, taken or ended. The editor and the page of Connect your own AI show what the assistant does
    without asking again.  @req HA-176"""
    links = hass.data[ASSISTANTS]

    @callback
    def send() -> None:
        connection.send_message(websocket_api.event_message(msg["id"], links.status()))

    connection.subscriptions[msg["id"]] = links.listen(send)
    connection.send_result(msg["id"])
    send()


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/link/preview", **_ASK})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_preview(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What a link made now would share, exactly, with the hash `link/create` must quote."""
    try:
        connection.send_result(msg["id"], await hass.data[ASSISTANTS].preview(msg.get("design_id"), msg.get("consent")))
    except RelayError as err:
        _fail(connection, msg["id"], err)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/link/create",
        vol.Required("accepted"): str,
        vol.Optional("mode"): vol.In(MODES),
        vol.Optional("kind"): vol.In(KINDS),
        vol.Optional("lifetime_s"): _LIFETIME,
        vol.Optional("replace"): bool,
        **_ASK,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_create(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Connect an assistant for the consent whose preview hash is `accepted`: {link_id, kind, url, expires_at}; a trial
    link's url carries its secret and is shown this once.  @req HA-80"""
    try:
        result = await hass.data[ASSISTANTS].create(
            msg.get("design_id"),
            msg.get("consent"),
            msg["accepted"],
            msg.get("mode"),
            msg.get("kind", proto.KIND_ACCOUNT),
            msg.get("lifetime_s"),
            msg.get("replace", False),
        )
    except RelayError as err:
        _fail(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/link/catch_up", vol.Required("link_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_catch_up(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Pull the pad versions the history missed (HA was offline): {added}."""
    try:
        added = await hass.data[ASSISTANTS].catch_up(msg["link_id"])
    except RelayError as err:
        _fail(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {"added": added})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/link/reset_identity"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_reset_identity(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Revoke every open grant, tell the hub, and make a new installation identity: {revoked, unreached, hub}."""
    connection.send_result(msg["id"], await hass.data[ASSISTANTS].reset_identity())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/link/revoke", vol.Required("link_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_revoke(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """End one connection, whichever way it came in: {confirmed}, false while the cloud has not said so.  @req HA-105"""
    try:
        confirmed = await hass.data[ASSISTANTS].revoke(msg["link_id"])
    except RelayError as err:
        _fail(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {"confirmed": confirmed})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/link/widen",
        vol.Required("link_id"): str,
        vol.Required("accepted"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_widen(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Let an account connection made with a picked list read everything, for the preview hash `accepted`: {widened}.
    @req HA-176"""
    try:
        await hass.data[ASSISTANTS].widen(msg["link_id"], msg["accepted"])
    except RelayError as err:
        _fail(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {"widened": True})


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/link/move", vol.Required("link_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_move(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Take the assistant that wants the waiting connection from its other Home Assistant: {moved}.  @req HA-105"""
    try:
        await hass.data[ASSISTANTS].move(msg["link_id"])
    except RelayError as err:
        _fail(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {"moved": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/assist/assign",
        vol.Required("entry_id"): str,
        vol.Required("kind"): vol.In([screen_read.FILE, screen_read.DESIGN]),
        vol.Required("screen_id"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_assign(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The person says which screen of this home a version is of: {screen}.  @req HA-148"""
    try:
        screen = await hass.data[ASSISTANTS].assign(msg["entry_id"], msg["kind"], msg["screen_id"])
    except RelayError:
        messages.send_error(connection, msg["id"], websocket_api.ERR_NOT_FOUND, "no_entry", entry_id=msg["entry_id"])
        return
    connection.send_result(msg["id"], {"screen": screen})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/link/extend",
        vol.Required("link_id"): str,
        vol.Required("lifetime_s"): _LIFETIME,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_extend(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Give a connected assistant more time, counted from now: {expires_at}.  @req HA-176"""
    try:
        until = await hass.data[ASSISTANTS].extend(msg["link_id"], msg["lifetime_s"])
    except RelayError as err:
        _fail(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {"expires_at": until})


async def async_setup(hass: HomeAssistant) -> None:
    hass.data[HISTORY] = AssistHistory(hass)
    await hass.data[HISTORY].async_load()
    links = hass.data[ASSISTANTS] = Assistants(hass)
    await links.async_load()
    links.studio = await studio.async_setup(hass, links)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, links.async_stop)
    assist.async_setup(hass)
    for command in (
        ws_status,
        ws_subscribe,
        ws_preview,
        ws_create,
        ws_catch_up,
        ws_revoke,
        ws_widen,
        ws_extend,
        ws_move,
        ws_assign,
        ws_reset_identity,
    ):
        websocket_api.async_register_command(hass, command)
