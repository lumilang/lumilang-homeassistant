"""Connected assistants (HA-80, HA-105): what an outside assistant may read of this home, and the one list of them.

One concept, two ways in. Signing in with a LumiLang account is the normal one: the person chooses on the grant itself
whether it expires or lasts until they revoke it, and the assistant connects to the MCP server address every
installation shares. A trial link is the smaller way for somebody who has no account: it needs no sign-in and nothing
configured, it always expires, and its secret sits in its own address because nothing else identifies it.

A grant is minted at the hub, as the last act of the flow that creates it, and the hub is the register: every grant the
hub holds for this home stands in the list, a grant Home Assistant lost the record of included (`_adopt`), so no
assistant can read here without being shown and revocable. Home Assistant keeps each grant's id, lifetime and consent
in its own storage, so one outlives a restart. Each time the socket comes up HA pulls every pad version the history
lacks. The assistant never makes HA act: it reads the entities and its renders are checked here.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hashlib
import json
import logging
import time
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util
from homeassistant.util.hass_dict import HassKey
import voluptuous as vol

from . import assist, catalog, messages, pictures, relay_protocol as proto, studio, theme as looks
from .account import ACCOUNT
from .ai import SETTINGS
from .assist_history import HISTORY, AssistHistory, digest
from .const import CONF_CLOUD, CONF_LUMILANG_MCP, DEFAULT_CLOUD_URL, DOMAIN
from .designs import DESIGNS
from .display import CATALOGUE
from .relay import Relay, RelayError, address_problem, installation
from .spec import PAGE_KEY
from .tiles import WHILE_CAP
from .websocket import async_compile, theme_for

_LOGGER = logging.getLogger(__name__)
ASSISTANTS: HassKey[Assistants] = HassKey(f"{DOMAIN}_links")
MAX_ASSISTANTS = 4  # grants open at once: a person connects Claude, ChatGPT and one more, and still sees all of them
MAX_RENDERINGS = 3
_PAD_CAPS = frozenset({WHILE_CAP})
MAX_PAD = proto.MAX_FRAME - 64 * 1024  # leaves the frame its envelope
MODES = ("light", "dark")
RESTORE_RETRY = (5.0, 60.0)  # seconds between tries to reach the cloud for restored links: first, most
KEPT = (
    "id",
    "kind",
    "until",
    "unused_until",
    "consent",
    "origin",
    "first_seen",
    "last_used",
    "shares",
    "others",
    "mode",
    "recovered",
    "carried",
)  # what storage keeps of a grant


def _epoch(iso: Any) -> float | None:
    when = dt_util.parse_datetime(iso) if isinstance(iso, str) else None
    return when.timestamp() if when else None


def _unexpired(until: float | None, now: float) -> bool:
    """Whether an end has not passed; no end at all never passes."""
    return until is None or until > now


# What a recovered grant shares until the person has looked at it: not one entity, not a name, not an area.
NOTHING_SHARED: dict[str, Any] = {"domains": [], "names": False, "areas": False, "safety": [], "exclude": []}


@dataclass
class Grant:
    """One connected assistant: what it may read, how long it lasts, and what it has done."""

    id: str
    until: float | None  # the cloud's end for it, an epoch; None: it lasts until the person revokes it
    unused_until: float | None  # the end while nobody has connected; None: it waits
    consent: dict[str, Any]
    origin: dict[str, Any] | None
    kind: str = proto.KIND_TRIAL  # a stored grant from before the account route was one of these
    first_seen: float | None = None
    last_used: float | None = None
    shares: int | None = None  # entities it was given when it was made; None: made before this was recorded
    recovered: bool = False  # adopted from the hub, which holds it and HA did not: it shares nothing until reviewed
    carried: bool = False  # stored before the fixed address: it keeps working at the address the person pasted
    others: int = 0  # connections from another address than the first
    ops: int = 0
    missed: list[dict[str, Any]] = field(default_factory=list)  # pad versions the cloud has and the history lacks
    pad_gone: bool = False  # the cloud no longer has the pad
    mode: str | None = (
        None  # HA's light or dark as the person who made the link sees it: the look an assistant draws in
    )
    timers: list[CALLBACK_TYPE] = field(default_factory=list, repr=False)

    def expires_at(self) -> float | None:
        """When it stops working: its own end once an assistant has connected, the unused end before that. None while
        it lasts until the person revokes it."""
        return self.until if self.first_seen else self.unused_until

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "expires_at": self.expires_at(),
            "first_seen": self.first_seen,
            "last_used": self.last_used,
            "shares": self.shares,
            "recovered": self.recovered,
            "carried": self.carried,
            "others": self.others,
            "ops": self.ops,
            "missed": len(self.missed),
            "pad_gone": self.pad_gone,
            "origin": self.origin,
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
        self.relay = Relay(
            hass,
            lambda: hub_address(hass),
            self.handle,
            lambda: bool(self.grants) or (self.studio is not None and self.studio.wanted()),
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
        stored = (await self._store.async_load() or {}).get("links", [])
        if await installation(self.hass).async_load(make=False) == "restored":
            if stored:
                await self._store.async_save({"links": []})
            self.audit(
                f"Assistant identity renewed: this Home Assistant was restored from a backup or copied; "
                f"{len(stored)} connected assistants from before are not used here"
            )
            return
        for kept in stored:
            grant = Grant(**{k: kept[k] for k in KEPT if k in kept})
            grant.carried = grant.carried or "kind" not in kept  # written before the account route was one of two
            if _unexpired(grant.until, now) and (grant.first_seen or _unexpired(grant.unused_until, now)):
                self.grants[grant.id] = grant
                self._arm(grant)
        if self.grants:  # after start: the cloud address and the account are set up after this
            async_at_started(self.hass, self._restored)

    async def _restored(self, _hass: HomeAssistant | None = None) -> None:
        """Dial for the restored links and catch up, again with backoff until the socket answers or no link is left."""

        async def run() -> None:
            delay = RESTORE_RETRY[0]
            while self.grants and not await self._resync(dial=True):
                await asyncio.sleep(delay)
                delay = min(delay * 2, RESTORE_RETRY[1])

        self._restoring = self.hass.async_create_background_task(run(), "lumilang assistant restore")

    def _save(self) -> None:
        """The store's name and its `links` key stay as they were: a release before this one wrote them."""
        grants = [{k: getattr(grant, k) for k in KEPT} for grant in self.grants.values()]
        self._store.async_delay_save(lambda: {"links": grants}, 0)

    def _touch(self, grant: Grant) -> None:
        """Note it was just used. Written at most once a minute: an assistant asks many times in a row, and the list
        reads the time from memory anyway."""
        now, before = time.time(), grant.last_used
        grant.last_used = now
        if before is None or now - before >= 60:
            self._save()

    def _arm(self, grant: Grant) -> None:
        """The timers that end it. A grant made to last until the person revokes it gets none: that is the whole
        difference between the two lifetimes. `callback` keeps each on the event loop; without it Home Assistant runs
        the timer in an executor thread, where `_forget` writing the logbook is a thread-safety error."""
        now = time.time()
        timers = []
        if grant.until:
            timers.append(
                async_call_later(
                    self.hass, max(0.0, grant.until - now), callback(lambda _now: self._forget(grant.id, "expired"))
                )
            )
        if grant.unused_until:
            timers.append(
                async_call_later(
                    self.hass,
                    max(0.0, grant.unused_until - now),
                    callback(lambda _now: grant.first_seen or self._forget(grant.id, "unused")),
                )
            )
        grant.timers = timers

    def look(self, link: Grant) -> dict[str, Any] | None:
        """The home's look for an assistant on `link`: the `dn/lumilang/theme` a panel showing HA's look is sent, in the
        mode HA was in when the link was made (else as a panel takes it). Colours only: it is no part of the consent."""
        return theme_for(self.hass, {"theme": looks.DEFAULT_THEME}, link.mode)

    def audit(self, message: str) -> None:
        """A logbook line: what was done, never what was shared."""
        self.hass.bus.async_fire("logbook_entry", {"name": "LumiLang", "message": message, "domain": DOMAIN})

    def status(self) -> dict[str, Any]:
        """Everything the page needs: the MCP server address, who is signed in, and every connected assistant."""
        address, account = hub_address(self.hass), self.hass.data.get(ACCOUNT)
        return {
            "address": mcp_address(self.hass),
            "signed_in": account.status() if account else None,
            "insecure": address_problem(address) == "insecure",  # typed, but plain http outside the home network
            "unusable": address_problem(address) == "off",  # typed, and not a web address at all
            # the account is linked to another service than the typed address names: its bearer is not sent there
            "account_elsewhere": account is not None and not account.serves(address),
            "state": self.relay.state,
            "assistants": [grant.view() for grant in self.grants.values()],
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
        revoked = unreached = 0
        for link_id in list(self.grants):
            try:
                await self.relay.request(proto.LINK_REVOKE, {"link_id": link_id})
                revoked += 1
            except RelayError:
                unreached += 1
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
        for link_id in list(self.grants):
            self._forget(link_id, "revoked (assistant identity reset)")
        await self.relay.async_close()
        await ident.renew("reset")
        self.relay.keep()  # a linked account's socket for the studio dials again
        self.audit(f"Assistant identity reset: {revoked + unreached} connected assistants ended, hub {hub}")
        return {"revoked": revoked, "unreached": unreached, "hub": hub}

    @callback
    def _changed(self) -> None:
        if self.relay.state == "online":
            self.hass.async_create_background_task(self._resync(), "lumilang assistant resync")

    async def _resync(self, dial: bool = False) -> bool:
        """After a redial or a restart, the hub's list is the register (HA-105): drop what it no longer has, and adopt
        what it has and Home Assistant does not, so no grant can read this home without standing in the list. Then pull
        every pad version the history lacks (pushes that came while the socket was down), unasked. False when the cloud
        could not be asked. `dial`: the catch-up after a restart may open the socket; a resync riding one may not."""
        async with self._syncing:  # a restart's resync and the socket coming up must not pull the same version twice
            if not dial and self.relay.state != "online":
                return False  # the socket went while this was queued; a resync rides a connection, it never makes one
            try:
                result = await self.relay.request(proto.LINK_LIST, {})
            except RelayError as err:
                _LOGGER.info("connected assistants resync: %s", err.code)
                return False
            rows = (result or {}).get("links", [])
            held = [x for x in rows if isinstance(x, dict) and isinstance(x.get("link_id"), str)]
            alive = {x["link_id"] for x in held}
            for link_id in [i for i in self.grants if i not in alive]:
                self._forget(link_id, "ended")
            for found in held:
                if found["link_id"] not in self.grants:
                    self._adopt(found)
            for link in list(self.grants.values()):
                await self._gap(link)
                if link.missed:
                    try:
                        added = await self.catch_up(link.id)
                    except RelayError:
                        continue  # still counted as missed: the page offers Catch up
                    self.audit(f"Assistant {link.id[:8]}: {added} missed versions caught up")
            return True

    @callback
    def _adopt(self, found: dict[str, Any]) -> None:
        """A grant the hub holds for this home that Home Assistant has no record of: the create that minted it never
        got its answer, or its row was lost. It stands in the list, sharing nothing until the person looks at it, and is
        revoked from there like any other - so an orphan never needs a person to edit storage."""
        grant = Grant(
            found["link_id"],
            _epoch(found.get("until")),
            _epoch(found.get("unused_until")),
            dict(NOTHING_SHARED),
            None,
            kind=found["kind"] if found.get("kind") in (proto.KIND_ACCOUNT, proto.KIND_TRIAL) else proto.KIND_TRIAL,
            first_seen=_epoch(found.get("first_seen")),
            last_used=_epoch(found.get("last_used")),
            shares=0,
            recovered=True,
        )
        self.grants[grant.id] = grant
        self._arm(grant)
        self._save()
        self.audit(f"Assistant {grant.id[:8]} found at the cloud and taken into the list; it shares nothing")

    async def _gap(self, grant: Grant) -> None:
        """Which pad versions the cloud holds that the history lacks (pushes that never arrived); only counted here."""
        try:
            result = await self.relay.request(proto.PAD_VERSIONS, {"link_id": grant.id})
        except RelayError:
            grant.pad_gone = True  # expired or deleted while away: the history keeps what it has
            return
        grant.pad_gone = False
        history = self.hass.data[HISTORY]
        grant.missed = [
            {"pad_id": pad.get("pad_id"), "seq": v.get("seq"), "sha": v["sha256"], "at": v.get("at")}
            for pad in (result or {}).get("pads", [])
            if isinstance(pad, dict)
            for v in pad.get("versions", [])
            if isinstance(v, dict)
            and isinstance(v.get("sha256"), str)
            and not history.has(v["sha256"])
            and not (v.get("seq") == 1 and grant.origin)  # the start HA uploaded
        ]
        if grant.missed:
            self.audit(f"Assistant {grant.id[:8]}: {len(grant.missed)} versions were missed")

    async def catch_up(self, link_id: str) -> int:
        """Pull each missed version and keep it as an entry marked caught up; how many were new. Not drawn here:
        Try it draws it with this Home Assistant's own renderer, so it may differ slightly from the cloud's picture."""
        if (link := self.grants.get(link_id)) is None:
            raise RelayError("unknown_link")
        added = 0
        history = self.hass.data[HISTORY]
        for v in list(link.missed):
            document = await self._pull_document(link_id, v["pad_id"], v["seq"])
            if document is None:
                continue
            if history.has(digest(document)):
                await history.async_known(v["sha"])  # held already: not pulled again on the next reconnect
                continue
            found = await catalog.findings(self.hass, link.consent, document)
            await history.async_add(
                link_id,
                document,
                [],
                found,
                None,
                pad_version=v["sha"],
                caught_up=True,
                theme=self.look(link),
                when=v["at"] if isinstance(v.get("at"), str) else None,
            )
            added += 1
        link.missed = []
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
        self._save()
        self.audit(f"Assistant {link_id[:8]} {why}")
        if not self.grants and not (self.studio is not None and self.studio.wanted()):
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
        first = await async_compile(self.hass, design["spec"], board, 0, design.get("area_id"), caps=_PAD_CAPS)
        screens = [first]
        if first["pages"] > 1 and PAGE_KEY not in first["state"]:  # one document per page, not one holding them all
            screens += [
                await async_compile(self.hass, design["spec"], board, n, design.get("area_id"), caps=_PAD_CAPS)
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
            "documents": [{"slug": f"page-{n}", "document": s["document"]} for n, s in enumerate(screens, 1)],
            "origin": proto.origin_tag(design["id"], design["rev"]),
        }
        if bindings or actions:
            pad["sidecar"] = {"bindings": bindings, "actions": actions}
        if len(json.dumps(pad)) > MAX_PAD:
            raise RelayError("pad_too_big")
        return pad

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
        lifetime: str = proto.EXPIRING,
    ) -> dict[str, Any]:
        """Connect an assistant after the person accepted `accepted` (a preview's hash). `kind`: through the account
        sign-in, or a trial link, whose secret address is returned this once. `lifetime`: an account grant may also
        last until the person revokes it. `mode`: HA's light or dark as the person sees it, the look it draws in.

        The hub mints last, after every refusal this can make, so no flow that stops short leaves a credential behind
        (`discovery_lan.async_join` minted a panel login before the panel had confirmed it and a cancelled dialog
        stranded it). What is minted and then lost all the same is adopted by `_resync`."""
        if kind == proto.KIND_ACCOUNT and self.hass.data.get(ACCOUNT) is None:
            raise RelayError("no_account")
        if kind == proto.KIND_TRIAL:
            lifetime = proto.EXPIRING  # nothing but a sign-in earns a grant that waits for a revoke
        if len(self.grants) >= MAX_ASSISTANTS:
            raise RelayError("too_many_links")
        shown = await self.preview(design_id, raw)
        if shown["sha"] != accepted:
            raise RelayError("consent_stale")
        pad = await self.pad(design_id)
        asked: dict[str, Any] = {"kind": kind, "lifetime": lifetime}
        if pad:
            asked["pad"] = pictures.blanked(pad)
        result = await self.relay.request(proto.LINK_CREATE, asked)
        link_id, secret = result.get("link_id"), result.get("secret")
        until, unused = _epoch(result.get("until")), _epoch(result.get("unused_until"))
        wanted_secret = kind == proto.KIND_TRIAL
        if not (isinstance(link_id, str) and isinstance(secret, str) == wanted_secret):
            raise RelayError("bad_answer")
        if lifetime == proto.EXPIRING and not (until and unused):
            raise RelayError("bad_answer")  # it was asked for an end and the hub named none
        shares = len(shown["catalog"]["entities"])
        if (stale := self.grants.get(link_id)) is not None:
            for cancel in stale.timers:  # a resync that adopted this id while the hub was answering
                cancel()
        grant = Grant(
            link_id,
            until,
            unused,
            shown["consent"],
            proto.origin_ref(pad["origin"]) if pad else None,
            kind=kind,
            shares=shares,
            mode=mode if mode in MODES else None,
        )
        self.grants[link_id] = grant
        self._arm(grant)
        self._save()
        await self._known_at_start(grant)
        if pad:  # the uploaded start is the history's first entry
            start = pad["documents"][0]["document"]
            found = await catalog.findings(self.hass, grant.consent, start)
            await self.hass.data[HISTORY].async_add(link_id, start, [], found, None, theme=self.look(grant))
        self.audit(f"Assistant {link_id[:8]} connected ({kind}); shares {shares} entities")
        url = proto.trial_url(assistant_host(self.hass), secret) if wanted_secret else mcp_address(self.hass)
        return {"link_id": link_id, "kind": kind, "expires_at": grant.expires_at(), "url": url}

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

    async def revoke(self, link_id: str) -> None:
        if link_id not in self.grants:
            raise RelayError("unknown_link")
        try:
            await self.relay.request(proto.LINK_REVOKE, {"link_id": link_id})
        finally:
            self._forget(link_id, "revoked")  # revoked here whether or not the cloud heard

    async def handle(self, op: str, args: dict[str, Any]) -> Any:
        """What the cloud asks of HA. A grant HA does not know gets nothing, revoked ones included; the studio's ops
        name no grant."""
        if op in proto.STUDIO_OPS:
            if self.studio is None:
                raise RelayError("unsupported")
            return await self.studio.handle(op, args)
        named = proto.link_of(args)
        one = next(iter(self.grants.values())) if len(self.grants) == 1 else None
        link = self.grants.get(named) if named else one
        if link is None:
            raise RelayError("unknown_link")
        link.ops += 1
        self._touch(link)
        self.audit(f"Assistant {link.id[:8]} asked {op}")
        if op == proto.BINDINGS_LIST:  # with the home's look, which the cloud draws in by default
            return {**await catalog.build(self.hass, link.consent), "theme": self.look(link)}
        if op == proto.HISTORY_ADD:
            return await self._render(link, args)
        raise RelayError("unsupported")

    async def _render(self, link: Grant, args: dict[str, Any]) -> dict[str, Any]:
        """The cloud drew a document without errors: check it here, keep it, answer with the findings to show."""
        document, base = args.get("document"), args.get("base_version")
        shots = args.get("renderings")
        if shots is None and isinstance(args.get("png"), list):  # the hub's shape: pictures beside one board
            shots = [{"board": args.get("board"), "png": p} for p in args["png"]]
        if not isinstance(shots, list) or not all(isinstance(x, dict) for x in shots) or len(shots) > MAX_RENDERINGS:
            raise RelayError("bad_args")
        actions = args.get("actions")
        found = await catalog.findings(
            self.hass,
            link.consent,
            document,
            actions if isinstance(actions, dict) else None,
            args["state"] if isinstance(args.get("state"), dict) else None,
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
        )
        return {"entry_id": entry["id"], "findings": found, "errors": entry["errors"], "warnings": entry["warnings"]}

    @callback
    def _on_event(self, name: str, args: dict[str, Any]) -> None:
        """The hub says a link was used (first connection, or another address), or a studio screen was saved."""
        if name == proto.EVENT_SCREEN_SAVED and self.studio is not None:
            self.studio.on_saved(args)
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
        if self._restoring is not None:
            self._restoring.cancel()  # it would dial again after the socket and the session have gone
        await self.relay.async_close()


# --- websocket (admin only) -----------------------------------------------------------------


def _drawn_in(checked: dict[str, Any] | None) -> dict[str, Any] | None:
    """The theme an entry was drawn in, as a panel would take it; None when the cloud sent none or one it refuses."""
    if not checked or checked["refused"] or not checked["colors"]:
        return None
    return {k: checked[k] for k in ("seed", "mode", "colors") if k in checked}


_CONSENT = vol.Schema(
    {
        vol.Optional("domains"): [str],
        vol.Optional("names"): bool,
        vol.Optional("areas"): bool,
        vol.Optional("safety"): [str],
        vol.Optional("exclude"): [str],
    }
)
_ASK = {vol.Optional("design_id"): vol.Any(None, str), vol.Optional("consent"): _CONSENT}
_CODES = {
    "off": "link_off",
    "insecure": "link_insecure",
    "account_elsewhere": "link_account_elsewhere",
    "no_account": "link_no_account",
    "offline": "link_offline",
    "timeout": "link_timeout",
    "consent_stale": "link_stale",
    "too_many_links": "link_too_many",
    "no_design": "link_no_design",
    "pad_too_big": "link_pad_big",
    "unknown_link": "link_unknown",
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
        vol.Optional("kind"): vol.In((proto.KIND_ACCOUNT, proto.KIND_TRIAL)),
        vol.Optional("lifetime"): vol.In((proto.EXPIRING, proto.UNTIL_REVOKED)),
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
            msg.get("lifetime", proto.EXPIRING),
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
    """End one connected assistant, whichever way it came in.  @req HA-105"""
    try:
        await hass.data[ASSISTANTS].revoke(msg["link_id"])
    except RelayError as err:
        _fail(connection, msg["id"], err)
        return
    connection.send_result(msg["id"])


async def async_setup(hass: HomeAssistant) -> None:
    hass.data[HISTORY] = AssistHistory(hass)
    await hass.data[HISTORY].async_load()
    links = hass.data[ASSISTANTS] = Assistants(hass)
    await links.async_load()
    links.studio = await studio.async_setup(hass, links)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, links.async_stop)
    assist.async_setup(hass)
    for command in (ws_status, ws_preview, ws_create, ws_catch_up, ws_revoke, ws_reset_identity):
        websocket_api.async_register_command(hass, command)
