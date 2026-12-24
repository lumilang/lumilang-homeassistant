"""Connect an assistant (HA-80): an admin asks for a temporary MCP link, sees exactly what it shares, and may revoke it.

provisional: replaced when SRV-24 MCP sign-in lands. The link is a capability the cloud mints over the relay socket;
HA keeps its id, expiry and consent in its own storage, so a link outlives a Home Assistant restart (a cloud restart
ends links; the person asks again). Each time the socket comes up (a redial, a restart) HA pulls every pad version the
history lacks. The assistant never makes HA act: it reads the entities and its renders are checked here.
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
from .const import CONF_CLOUD, CONF_LUMILANG_MCP, DOMAIN
from .designs import DESIGNS
from .display import CATALOGUE
from .relay import Relay, RelayError, address_problem, installation
from .spec import PAGE_KEY
from .tiles import WHILE_CAP
from .websocket import async_compile, theme_for

_LOGGER = logging.getLogger(__name__)
LINKS: HassKey[Links] = HassKey(f"{DOMAIN}_links")
MAX_LINKS = 2
MAX_RENDERINGS = 3
_PAD_CAPS = frozenset({WHILE_CAP})
MAX_PAD = proto.MAX_FRAME - 64 * 1024  # leaves the frame its envelope
MODES = ("light", "dark")
RESTORE_RETRY = (5.0, 60.0)  # seconds between tries to reach the cloud for restored links: first, most
KEPT = (
    "id",
    "until",
    "unused_until",
    "consent",
    "origin",
    "first_seen",
    "others",
    "mode",
)  # what storage keeps of a link


def _epoch(iso: Any) -> float | None:
    when = dt_util.parse_datetime(iso) if isinstance(iso, str) else None
    return when.timestamp() if when else None


@dataclass
class Link:
    id: str
    until: float  # the cloud's end for it, an epoch
    unused_until: float  # the end while nobody has connected
    consent: dict[str, Any]
    origin: dict[str, Any] | None
    first_seen: float | None = None
    others: int = 0  # connections from another address than the first
    ops: int = 0
    missed: list[dict[str, Any]] = field(default_factory=list)  # pad versions the cloud has and the history lacks
    pad_gone: bool = False  # the cloud no longer has the pad
    mode: str | None = (
        None  # HA's light or dark as the person who made the link sees it: the look an assistant draws in
    )
    timers: list[CALLBACK_TYPE] = field(default_factory=list, repr=False)

    def view(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "expires_at": self.until if self.first_seen else self.unused_until,
            "first_seen": self.first_seen,
            "others": self.others,
            "ops": self.ops,
            "missed": len(self.missed),
            "pad_gone": self.pad_gone,
            "origin": self.origin,
        }


class Links:
    """The live links and the socket they ride; the answerers of `bindings.list` and `document.check`."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.links: dict[str, Link] = {}
        self.relay = Relay(
            hass,
            lambda: hass.data[SETTINGS].data.get(CONF_CLOUD),
            self.handle,
            lambda: bool(self.links) or (self.studio is not None and self.studio.wanted()),
            self._on_event,
        )
        self.studio: Any = None  # studio.Studio, set at setup: it shares this socket
        self.relay.on_change = self._changed
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.links", private=True)
        self._syncing = asyncio.Lock()

    async def async_load(self) -> None:
        """The links of before a restart that have not ended; the socket is dialled again and what was missed pulled.
        A copy of another installation (a backup restored elsewhere) renews its identity and takes none of them: they
        are the other home's. Their history stays."""
        now = time.time()
        stored = (await self._store.async_load() or {}).get("links", [])
        if await installation(self.hass).async_load(make=False) == "restored":
            if stored:
                await self._store.async_save({"links": []})
            self.audit(
                f"Assistant identity renewed: this Home Assistant was restored from a backup or copied; "
                f"{len(stored)} links made before are not used here"
            )
            return
        for kept in stored:
            link = Link(**{k: kept[k] for k in KEPT if k in kept})
            if link.until > now and (link.first_seen or link.unused_until > now):
                self.links[link.id] = link
                self._arm(link)
        if self.links:  # after start: the cloud address and the account are set up after this
            async_at_started(self.hass, self._restored)

    async def _restored(self, _hass: HomeAssistant | None = None) -> None:
        """Dial for the restored links and catch up, again with backoff until the socket answers or no link is left."""

        async def run() -> None:
            delay = RESTORE_RETRY[0]
            while self.links and not await self._resync():
                await asyncio.sleep(delay)
                delay = min(delay * 2, RESTORE_RETRY[1])

        self.hass.async_create_background_task(run(), "lumilang link restore")

    def _save(self) -> None:
        links = [{k: getattr(link, k) for k in KEPT} for link in self.links.values()]
        self._store.async_delay_save(lambda: {"links": links}, 0)

    def _arm(self, link: Link) -> None:
        gone = lambda why: lambda _now: self._forget(link.id, why)  # noqa: E731
        now = time.time()
        link.timers = [
            async_call_later(self.hass, max(0.0, link.until - now), gone("expired")),
            async_call_later(
                self.hass,
                max(0.0, link.unused_until - now),
                lambda _n: link.first_seen or self._forget(link.id, "unused"),
            ),
        ]

    def look(self, link: Link) -> dict[str, Any] | None:
        """The home's look for an assistant on `link`: the `dn/lumilang/theme` a panel showing HA's look is sent, in the
        mode HA was in when the link was made (else as a panel takes it). Colours only: it is no part of the consent."""
        return theme_for(self.hass, {"theme": looks.DEFAULT_THEME}, link.mode)

    def audit(self, message: str) -> None:
        """A logbook line: what was done, never what was shared."""
        self.hass.bus.async_fire("logbook_entry", {"name": "LumiLang", "message": message, "domain": DOMAIN})

    def status(self) -> dict[str, Any]:
        address, account = self.hass.data[SETTINGS].data.get(CONF_CLOUD), self.hass.data.get(ACCOUNT)
        return {
            "enabled": bool(address),
            "insecure": address_problem(address) == "insecure",  # set, but plain http outside the home network
            # the account is linked to another service than the address names: its bearer is not sent there
            "account_elsewhere": bool(address) and account is not None and not account.serves(address),
            "state": self.relay.state,
            "links": [link.view() for link in self.links.values()],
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
        for link_id in list(self.links):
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
        for link_id in list(self.links):
            self._forget(link_id, "revoked (assistant identity reset)")
        await self.relay.async_close()
        await ident.renew("reset")
        self.relay.keep()  # a linked account's socket for the studio dials again
        self.audit(f"Assistant identity reset: {revoked + unreached} links ended, hub {hub}")
        return {"revoked": revoked, "unreached": unreached, "hub": hub}

    @callback
    def _changed(self) -> None:
        if self.relay.state == "online" and self.links:
            self.hass.async_create_background_task(self._resync(), "lumilang link resync")

    async def _resync(self) -> bool:
        """After a redial or a restart: the cloud may have forgotten links (it restarted); drop what it no longer has.
        Then pull every pad version the history lacks (pushes that came while the socket was down), unasked. False when
        the cloud could not be asked."""
        async with self._syncing:  # a restart's resync and the socket coming up must not pull the same version twice
            try:
                result = await self.relay.request(proto.LINK_LIST, {})
            except RelayError as err:
                _LOGGER.info("link resync: %s", err.code)
                return False
            alive = {x.get("link_id") for x in (result or {}).get("links", []) if isinstance(x, dict)}
            for link_id in [i for i in self.links if i not in alive]:
                self._forget(link_id, "ended")
            for link in list(self.links.values()):
                await self._gap(link)
                if link.missed:
                    try:
                        added = await self.catch_up(link.id)
                    except RelayError:
                        continue  # still counted as missed: the page offers Catch up
                    self.audit(f"Assistant link {link.id[:8]}: {added} missed versions caught up")
            return True

    async def _gap(self, link: Link) -> None:
        """Which pad versions the cloud holds that the history lacks (pushes that never arrived); only counted here."""
        try:
            result = await self.relay.request(proto.PAD_VERSIONS, {"link_id": link.id})
        except RelayError:
            link.pad_gone = True  # expired or deleted while away: the history keeps what it has
            return
        link.pad_gone = False
        history = self.hass.data[HISTORY]
        link.missed = [
            {"pad_id": pad.get("pad_id"), "seq": v.get("seq"), "sha": v["sha256"], "at": v.get("at")}
            for pad in (result or {}).get("pads", [])
            if isinstance(pad, dict)
            for v in pad.get("versions", [])
            if isinstance(v, dict)
            and isinstance(v.get("sha256"), str)
            and not history.has(v["sha256"])
            and not (v.get("seq") == 1 and link.origin)  # the start HA uploaded
        ]
        if link.missed:
            self.audit(f"Assistant link {link.id[:8]}: {len(link.missed)} versions were missed")

    async def catch_up(self, link_id: str) -> int:
        """Pull each missed version and keep it as an entry marked caught up; how many were new. Not drawn here:
        Try it draws it with this Home Assistant's own renderer, so it may differ slightly from the cloud's picture."""
        if (link := self.links.get(link_id)) is None:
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
        if (link := self.links.pop(link_id, None)) is None:
            return
        for cancel in link.timers:
            cancel()
        self._save()
        self.audit(f"Assistant link {link_id[:8]} {why}")
        if not self.links and not (self.studio is not None and self.studio.wanted()):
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
        """Exactly what a link made now would share, and the hash a create must quote."""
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
        self, design_id: str | None, raw: dict[str, Any] | None, accepted: str, mode: str | None = None
    ) -> dict[str, Any]:
        """Mint a link after the person accepted `accepted` (a preview's hash); the secret URL is returned once.
        `mode`: HA's light or dark as the person sees it, the look the assistant draws in."""
        if len(self.links) >= MAX_LINKS:
            raise RelayError("too_many_links")
        shown = await self.preview(design_id, raw)
        if shown["sha"] != accepted:
            raise RelayError("consent_stale")
        pad = await self.pad(design_id)
        result = await self.relay.request(proto.LINK_CREATE, {"pad": pictures.blanked(pad)} if pad else {})
        link_id, secret = result.get("link_id"), result.get("secret")
        until, unused = _epoch(result.get("until")), _epoch(result.get("unused_until"))
        base = proto.link_base(
            self.hass.data[SETTINGS].data.get(CONF_CLOUD), self.hass.data[SETTINGS].data.get(CONF_LUMILANG_MCP)
        )
        if not (isinstance(link_id, str) and isinstance(secret, str) and until and unused and base):
            raise RelayError("bad_answer")
        link = Link(
            link_id,
            until,
            unused,
            shown["consent"],
            proto.origin_ref(pad["origin"]) if pad else None,
            mode=mode if mode in MODES else None,
        )
        self.links[link_id] = link
        self._arm(link)
        self._save()
        await self._known_at_start(link)
        if pad:  # the uploaded start is the history's first entry
            start = pad["documents"][0]["document"]
            found = await catalog.findings(self.hass, link.consent, start)
            await self.hass.data[HISTORY].async_add(link_id, start, [], found, None, theme=self.look(link))
        self.audit(f"Assistant link {link_id[:8]} made; shares {len(shown['catalog']['entities'])} entities")
        return {"link_id": link_id, "url": proto.mcp_url(base, secret), "expires_at": unused}

    async def _known_at_start(self, link: Link) -> None:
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
        if link_id not in self.links:
            raise RelayError("unknown_link")
        try:
            await self.relay.request(proto.LINK_REVOKE, {"link_id": link_id})
        finally:
            self._forget(link_id, "revoked")  # revoked here whether or not the cloud heard

    async def handle(self, op: str, args: dict[str, Any]) -> Any:
        """What the cloud asks of HA. A link HA does not know gets nothing; the studio's ops name no link."""
        if op in proto.STUDIO_OPS:
            if self.studio is None:
                raise RelayError("unsupported")
            return await self.studio.handle(op, args)
        named = proto.link_of(args)
        link = self.links.get(named) if named else next(iter(self.links.values())) if len(self.links) == 1 else None
        if link is None:
            raise RelayError("unknown_link")
        link.ops += 1
        self.audit(f"Assistant link {link.id[:8]} asked {op}")
        if op == proto.BINDINGS_LIST:  # with the home's look, which the cloud draws in by default
            return {**await catalog.build(self.hass, link.consent), "theme": self.look(link)}
        if op == proto.HISTORY_ADD:
            return await self._render(link, args)
        raise RelayError("unsupported")

    async def _render(self, link: Link, args: dict[str, Any]) -> dict[str, Any]:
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
        link = self.links.get(args.get("link_id") or "")
        if name != proto.EVENT_LINK_USED or link is None:
            return
        if args.get("first") and link.first_seen is None:
            link.first_seen = time.time()
            self.audit(f"Assistant link {link.id[:8]} connected for the first time")
        else:
            link.others += 1
            self.audit(f"Assistant link {link.id[:8]}: another client connected")
        self._save()

    async def async_stop(self, _event: Event | None = None) -> None:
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
    """{enabled, state, links}: whether a cloud address is set, the socket's state, and the live links."""
    connection.send_result(msg["id"], hass.data[LINKS].status())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/link/preview", **_ASK})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_preview(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What a link made now would share, exactly, with the hash `link/create` must quote."""
    try:
        connection.send_result(msg["id"], await hass.data[LINKS].preview(msg.get("design_id"), msg.get("consent")))
    except RelayError as err:
        _fail(connection, msg["id"], err)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/link/create",
        vol.Required("accepted"): str,
        vol.Optional("mode"): vol.In(MODES),
        **_ASK,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_create(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Mint a link for the consent whose preview hash is `accepted`: {link_id, url, expires_at}, the url shown once."""
    try:
        result = await hass.data[LINKS].create(
            msg.get("design_id"), msg.get("consent"), msg["accepted"], msg.get("mode")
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
        added = await hass.data[LINKS].catch_up(msg["link_id"])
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
    """Revoke every open link, tell the hub, and make a new installation identity: {revoked, unreached, hub}."""
    connection.send_result(msg["id"], await hass.data[LINKS].reset_identity())


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/link/revoke", vol.Required("link_id"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_revoke(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        await hass.data[LINKS].revoke(msg["link_id"])
    except RelayError as err:
        _fail(connection, msg["id"], err)
        return
    connection.send_result(msg["id"])


async def async_setup(hass: HomeAssistant) -> None:
    hass.data[HISTORY] = AssistHistory(hass)
    await hass.data[HISTORY].async_load()
    links = hass.data[LINKS] = Links(hass)
    await links.async_load()
    links.studio = await studio.async_setup(hass, links)
    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, links.async_stop)
    assist.async_setup(hass)
    for command in (ws_status, ws_preview, ws_create, ws_catch_up, ws_revoke, ws_reset_identity):
        websocket_api.async_register_command(hass, command)
