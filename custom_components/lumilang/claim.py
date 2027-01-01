"""Claim what an assistant made as a screen file pair in this Home Assistant (HA-82, admin only).

Three sources: a history entry (its document alone), the live pad of an open link (handed over: the cloud deletes
it afterwards) and a pasted claim URL of a session that had no link (redeemed with the account's token). The result
is always a screen file pair, a document and its sidecar as a store install writes them, never a tile design: it can
no longer be edited in the tile editor. Only documents and the sidecar are read from a pad; any other file, a
generator's source included, is never fetched, written, imported or run (SEC-18).

A claim is two steps so the person sees the differences first: `review` fetches and checks and keeps the bytes in
memory for a quarter of an hour, `apply` writes. Nothing is written by a review.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import time
from typing import Any, Protocol
from urllib.parse import urlsplit
import uuid

import aiohttp
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.util.hass_dict import HassKey
from homeassistant.util.yaml import dump, parse_yaml
import voluptuous as vol

from . import (
    assistant_document,
    catalog,
    controls,
    drawn_for,
    messages,
    pictures,
    relay_protocol as proto,
    screen_edit,
    screen_read,
)
from .account import AccountError, linked
from .ai import SETTINGS
from .assist_history import HISTORY
from .bindings import SHORT, implied, named_entity, numeric_keys, short_names
from .const import CONF_CLOUD, DOMAIN
from .designs import DESIGNS
from .files import DOC_SUFFIXES, FILES, SCREENS_DIR, SIDECAR, SIDECAR_SCHEMA, templated
from .health import HEALTH
from .lineage import async_shares
from .link import ASSISTANTS, MAX_PAD
from .lumilang import (
    MOST_ENDS,
    LumiLangError,
    declared_verbs,
    emit_verbs,
    ends_together,
    parse_document,
    parse_outside,
    state_keys,
    written_keys,
)
from .relay import RelayError, address_problem
from .spec import PAGE_KEY
from .write_out import async_readable

_LOGGER = logging.getLogger(__name__)
CLAIMS: HassKey[Claims] = HassKey(f"{DOMAIN}_claims")
T = f"{DOMAIN}/claim"
KEEP_S = 15 * 60  # how long a review's bytes wait for the person
MAX_PENDING = 4
MAX_PADS = 4
MAX_FILE = 256 * 1024  # a document or the sidecar, as the cloud caps them
MAX_BODY = 2 * 1024 * 1024
TIMEOUT = aiohttp.ClientTimeout(total=30)
TOKEN = re.compile(r"[A-Za-z0-9_-]{16,200}")
SLUG = re.compile(r"[a-z0-9-]{1,40}")
NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,47}$")
UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
MAIN, DOC, SIDE = "main.lumi.json", re.compile(r"state/doc-([a-z0-9-]{1,40})\.json"), "state/sidecar.json"
_DOC = ".lumi.json"
UNDO_KEEP = 20
SHOWN = 10  # names listed of a long list


class ClaimError(Exception):
    """Why a claim stopped; `code` has a `claim_<code>` message in strings.json."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class Hub(Protocol):
    """Where a pad comes from: the link's relay socket, or the hub's claim redemption."""

    async def summary(self) -> Any: ...
    async def chunk(self, pad_id: str, path: str, offset: int) -> Any: ...
    async def done(self, acks: list[dict[str, str]]) -> None: ...


_KEPT = ("off", "no_account", "account_elsewhere", "offline", "timeout")


def _relay_error(err: RelayError) -> ClaimError:
    return ClaimError(
        {"pad_unknown": "gone", "link_unknown": "gone", "claim_mismatch": "mismatch", "rate_limited": "limit"}.get(
            err.code, err.code if err.code in _KEPT else "failed"
        )
    )


class LinkHub:
    """The pad of an open link, over the relay socket (pad.summary, pad.pull, pad.done)."""

    def __init__(self, hass: HomeAssistant, link_id: str) -> None:
        self.relay, self.link_id = hass.data[ASSISTANTS].relay, link_id

    async def _ask(self, op: str, args: dict[str, Any]) -> Any:
        try:
            return await self.relay.request(op, {"link_id": self.link_id, **args})
        except RelayError as err:
            raise _relay_error(err) from err

    async def summary(self) -> Any:
        return ((await self._ask(proto.PAD_SUMMARY, {})) or {}).get("pads")

    async def chunk(self, pad_id: str, path: str, offset: int) -> Any:
        return await self._ask(proto.PAD_PULL, {"pad_id": pad_id, "path": path, "offset": offset})

    async def done(self, acks: list[dict[str, str]]) -> None:
        await self._ask(proto.PAD_DONE, {"acks": acks})


def claim_token(text: str, address: str | None) -> str:
    """The token of a pasted claim URL, or ClaimError: our cloud's host only (the configured address), the path shape
    `<address path>/claim/<token>`, https unless the configured address is http (the dev cluster), nothing else."""
    base = urlsplit((address or "").strip())
    if base.scheme not in ("http", "https") or not base.hostname:
        raise ClaimError("off")
    if address_problem(address) == "insecure":  # the claim goes with the account's token
        raise ClaimError("insecure")
    try:
        url = urlsplit(text.strip())
        same = (url.scheme, url.hostname, url.port or {"http": 80, "https": 443}.get(url.scheme)) == (
            base.scheme if base.scheme == "http" else "https",
            base.hostname,
            base.port or {"http": 80, "https": 443}[base.scheme],
        )
    except ValueError as err:
        raise ClaimError("url") from err
    prefix = base.path.rstrip("/") + "/claim/"
    token = url.path[len(prefix) :] if url.path.startswith(prefix) else ""
    if not same or url.username or url.password or url.query or url.fragment or not TOKEN.fullmatch(token):
        raise ClaimError("url")
    return token


class TokenHub:
    """A session without a link: the hub's claim redemption with the account's token, no redirect followed."""

    def __init__(self, hass: HomeAssistant, address: str, token: str) -> None:
        self.hass, self.url, self.token = hass, f"{address.rstrip('/')}{proto.CLAIM_PATH}", token

    async def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        account = linked(self.hass)
        if account is None:
            raise ClaimError("no_account")
        if not account.serves(self.url):  # the account's token goes to the service it was issued by, never elsewhere
            raise ClaimError("account_elsewhere")
        try:
            bearer = await account.async_token()
            async with async_get_clientsession(self.hass).post(
                self.url,
                json={"token": self.token, **body},
                headers={"Authorization": f"Bearer {bearer}"},
                allow_redirects=False,
                timeout=TIMEOUT,
            ) as resp:
                status, raw = resp.status, await resp.content.read(MAX_BODY + 1)
        except AccountError as err:
            raise ClaimError("no_account") from err
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.info("claim redeem: %s", type(err).__name__)  # never the text: it may hold the token
            raise ClaimError("offline") from err
        if status == 404:  # claimed, expired and unknown alike
            raise ClaimError("unknown")
        if status == 429:
            raise ClaimError("limit")
        if b"relay-claim-mismatch" in raw[:4096]:
            raise ClaimError("mismatch")
        if status != 200 or len(raw) > MAX_BODY:
            raise ClaimError("failed")
        try:
            out = json.loads(raw)
        except ValueError as err:
            raise ClaimError("failed") from err
        if not isinstance(out, dict):
            raise ClaimError("failed")
        return out

    async def summary(self) -> Any:
        return (await self._post({})).get("pads")

    async def chunk(self, pad_id: str, path: str, offset: int) -> Any:
        return await self._post({"pad_id": pad_id, "path": path, "offset": offset})

    async def done(self, acks: list[dict[str, str]]) -> None:
        await self._post({"ack": acks})


@dataclass
class Pad:
    """One pad as fetched and parsed: what could be claimed, and why not."""

    pad_id: str
    sha: str  # the latest version's hash, which the hand-over quotes
    origin: str | None
    docs: list[tuple[str, dict[str, Any]]]  # (slug, document); the first is the cloud's main document
    sidecar: dict[str, Any]
    skipped: list[str] = field(default_factory=list)
    problems: list[str] = field(default_factory=list)
    # Per document, what was shown as working: its controls, and its design's own actions, each with its devices.
    agreed: list[dict[str, dict[str, str]]] = field(default_factory=list)
    runs: list[dict[str, list[dict[str, str]]]] = field(default_factory=list)
    own: dict[str, Any] | None = None  # what Home Assistant holds for the screen an entry edits (screen_read.source)
    board: str | dict[str, Any] | None = None  # the glass it was drawn for, where the history says it
    colours: dict[str, Any] | None = None  # the theme message it was drawn in, where the history says it


def _wanted(path: str) -> bool:
    return path in (MAIN, SIDE) or DOC.fullmatch(path) is not None


def _slug_of(path: str) -> str:
    return "main" if path == MAIN else DOC.fullmatch(path).group(1)  # type: ignore[union-attr]


async def _pull(hub: Hub, pad_id: str, listed: dict[str, Any]) -> bytes:
    """A file in chunks, its size and hash checked against the list."""
    size, raw = listed["size"], b""
    while len(raw) < size:
        part = await hub.chunk(pad_id, listed["path"], len(raw))
        chunk = proto.text_of(part if isinstance(part, dict) else {})
        if not chunk:
            raise ClaimError("bad_pad")
        raw += chunk
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != listed["sha256"]:
        raise ClaimError("bad_pad")
    return raw


def _latest(raw: dict[str, Any]) -> str | None:
    versions = [v for v in raw.get("versions") or [] if isinstance(v, dict) and isinstance(v.get("sha256"), str)]
    if versions:
        return max(versions, key=lambda v: v.get("seq") if type(v.get("seq")) is int else -1)["sha256"]
    return raw["sha256"] if isinstance(raw.get("sha256"), str) else None


async def fetch(hub: Hub) -> list[Pad]:
    """Every pad of the source: documents and sidecar pulled and hash-checked, nothing else asked for."""
    listing = await hub.summary()
    if not isinstance(listing, list) or not listing or len(listing) > MAX_PADS:
        raise ClaimError("empty")
    pads, total = [], 0
    for raw in listing:
        pad_id, sha = (raw.get("pad_id"), _latest(raw)) if isinstance(raw, dict) else (None, None)
        if not isinstance(pad_id, str) or sha is None:
            raise ClaimError("bad_pad")
        files = {
            f["path"]: f
            for f in raw.get("files") or []
            if isinstance(f, dict)
            and isinstance(f.get("path"), str)
            and type(f.get("size")) is int
            and isinstance(f.get("sha256"), str)
        }
        take = [f for p, f in files.items() if _wanted(p)]
        total += sum(f["size"] for f in take)
        if any(f["size"] > MAX_FILE for f in take) or total > MAX_PAD or len(take) > 1 + proto.MAX_DOCUMENTS:
            raise ClaimError("too_big")
        origin = raw.get("origin") if isinstance(raw.get("origin"), str) else None
        pad = Pad(pad_id, sha, origin, [], {}, [p[:80] for p in files if not _wanted(p)][:SHOWN])
        got = {f["path"]: await _pull(hub, pad_id, f) for f in take}
        for path in sorted(got, key=lambda p: (p != MAIN, len(p), p)):
            try:
                value = json.loads(got[path])
            except ValueError:
                value = None
            if not isinstance(value, dict) or (path == SIDE and ends_together(value) > MOST_ENDS):
                pad.problems.append(path)
            elif path == SIDE:
                try:
                    pad.sidecar = SIDECAR_SCHEMA({k: value[k] for k in ("bindings", "actions", "state") if k in value})
                except vol.Invalid:
                    pad.problems.append(path)
            else:
                try:
                    pad.docs.append((_slug_of(path), parse_outside(value)))
                except LumiLangError:
                    pad.problems.append(path)
        if not pad.docs and not pad.problems:
            pad.problems.append(MAIN)
        pads.append(pad)
    return pads


def _stem(text: str, letters: dict[int, str] = UMLAUTS) -> str:
    stem = re.sub(r"[^a-z0-9]+", "-", text.lower().translate(letters)).strip("-")[:30].strip("-")
    return stem if NAME.match(stem) else "assistant"


def stems(base: str, pads: list[Pad]) -> list[list[str]]:
    """The file stem of each document, per pad: the base, then `-2` per further pad and `-<slug>` per further page."""
    out = []
    for k, pad in enumerate(pads):
        first = base if k == 0 else f"{base}-{k + 1}"
        out.append([first if j == 0 else f"{first}-{slug}"[:48].strip("-") for j, (slug, _) in enumerate(pad.docs)])
    flat = [s for group in out for s in group]
    if len(set(flat)) != len(flat) or not all(NAME.match(s) for s in flat):
        raise ClaimError("name")
    return out


def _paths(folder: Path, stem: str) -> list[Path]:
    return [folder / f"{stem}{s}" for s in (*DOC_SUFFIXES, SIDECAR, ".yaml")]


def _written_by_claim(folder: Path, stem: str) -> bool:
    try:
        return "claim" in (parse_yaml((folder / f"{stem}{SIDECAR}").read_text("utf-8")) or {})
    except (OSError, ValueError, TypeError):
        return False


def _state(folder: Path, stem: str) -> str:
    """`free`, `claimed` (a pair an earlier claim wrote: may be replaced) or `taken` (any other file)."""
    if not any(p.exists() for p in _paths(folder, stem)):
        return "free"
    return "claimed" if (folder / f"{stem}{_DOC}").exists() and _written_by_claim(folder, stem) else "taken"


def _written(folder: Path, stem: str) -> str | None:
    """What is there under a name, None for nothing: a replace is of the screen the person was shown, or refused."""
    found = [[p.name, hashlib.sha256(p.read_bytes()).hexdigest()] for p in _paths(folder, stem) if p.exists()]
    return json.dumps(found) if found else None


def _ids(hass: Any, *parts: Any) -> set[str]:
    """The entities the parts name, one written by its short name as its id."""
    domains = {s.domain for s in hass.states.async_all()}
    found = [m for part in parts for _, text in catalog._walk(part) for m in catalog._ID.finditer(text)]
    short = {m.group(0) for m in found if SHORT.fullmatch(m.group(0))}
    table = short_names(hass) if short else {}
    meant = {name: state.entity_id for name in short if (state := named_entity(hass, name, table))}
    return {meant.get(m.group(0), m.group(0)) for m in found if m.group(1) in domains or m.group(0) in short}


def _texts(*docs: Any) -> set[str]:
    return {t for d in docs for p, t in catalog._walk(d) if p.endswith("/text") and 0 < len(t) <= 80}


def _nodes(value: Any) -> int:
    if isinstance(value, dict):
        return ("type" in value) + sum(_nodes(v) for v in value.values())
    return sum(_nodes(v) for v in value) if isinstance(value, list) else 0


def difference(hass: Any, old: dict[str, Any] | None, pad: Pad) -> dict[str, Any]:
    """New against the current design (`old`: its pad in the cloud's shape), as numbers and short lists."""
    new_docs = [d for _, d in pad.docs]
    old_docs = [d["document"] for d in (old or {}).get("documents", [])]
    now = _ids(hass, new_docs, pad.sidecar.get("bindings"))
    before = _ids(hass, old_docs, ((old or {}).get("sidecar") or {}).get("bindings")) if old else set()
    added, gone = _texts(*new_docs) - _texts(*old_docs), _texts(*old_docs) - _texts(*new_docs)
    return {
        "pages": [len(old_docs), len(new_docs)],
        "nodes": [sum(map(_nodes, old_docs)), sum(map(_nodes, new_docs))],
        "entities_added": sorted(now - before)[: SHOWN * 5],
        "entities_removed": sorted(before - now)[: SHOWN * 5],
        "texts_added": sorted(added)[:SHOWN],
        "texts_removed": sorted(gone)[:SHOWN],
    }


@dataclass
class Pending:
    kind: str  # entry, link, token
    pads: list[Pad]
    hub: Hub | None
    link_id: str | None
    entry_id: str | None = None
    name: str = ""  # what the review called the screen, and what stood under each of its files' names then
    shown: dict[str, str | None] = field(default_factory=dict)
    made: float = field(default_factory=time.monotonic)


class Claims:
    """The reviews waiting for the person, and the copies kept for undo."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.pending: dict[str, Pending] = {}
        self._undo: Store[dict[str, Any]] = Store(hass, 1, f"{DOMAIN}.claim_undo")
        self._items: dict[str, Any] = {}

    async def async_load(self) -> None:
        self._items = (await self._undo.async_load() or {}).get("items", {})
        await self.hass.async_add_executor_job(self._show_saved, dict(self._items))

    def _show_saved(self, items: dict[str, Any]) -> None:
        """Copies a replacement saved before it kept them in the history: they are earlier versions too."""
        for stem, item in items.items():
            try:
                if NAME.match(stem):
                    screen_edit.keep_saved(self.folder, f"{stem}{_DOC}", item["at"], item["doc"], item["sidecar"])
            except (OSError, ValueError, KeyError, TypeError) as err:
                _LOGGER.warning("saved copy of %s: %s", stem, type(err).__name__)

    @property
    def folder(self) -> Path:
        return self.hass.data[FILES].folder

    def _purge(self) -> None:
        for key in [k for k, p in self.pending.items() if time.monotonic() - p.made > KEEP_S]:
            del self.pending[key]
        while len(self.pending) >= MAX_PENDING:
            del self.pending[min(self.pending, key=lambda k: self.pending[k].made)]

    def _cloud(self) -> str | None:
        return self.hass.data[SETTINGS].data.get(CONF_CLOUD)

    async def review(self, entry_id: str | None, link_id: str | None, url: str | None) -> dict[str, Any]:
        """Fetch and check one source; what the person decides on, and `claim_id` to apply it with."""
        self._purge()
        links = self.hass.data[ASSISTANTS]
        hub: Hub | None = None
        origin: str | None = None
        if entry_id is not None:
            entry = self.hass.data[HISTORY].get(entry_id)
            if entry is None:
                raise ClaimError("no_entry")
            kind, state = "entry", entry.get("state") if isinstance(entry.get("state"), dict) else {}
            try:
                document = parse_document(entry["document"])
            except LumiLangError as err:
                raise ClaimError("bad_pad") from err
            live = next((x for x in links.grants.values() if x.id[:8] == entry["link"]), None)
            origin = proto.origin_tag(live.origin["id"], live.origin["rev"]) if live and live.origin else None
            # An entry is a document alone: what the design it started from does goes with it, as a pad brings it back.
            ref = entry.get("screen")  # the screen of this home it edits: its own bindings and actions go with it
            held = None
            if ref:
                held = await screen_read.source(self.hass, ref)
                held = SIDECAR_SCHEMA(held)
                if ref["kind"] == screen_read.DESIGN and "rev" in ref:
                    origin = proto.origin_tag(ref["id"], ref["rev"])
            own = held or await self._own(origin)
            keys, verbs = state_keys(document), emit_verbs(document)
            side = {
                "bindings": {k: b for k, b in own["bindings"].items() if k in keys},
                "actions": {v: a for v, a in own["actions"].items() if v in verbs},
                "state": {**(held["state"] if held else {}), **state},
            }
            pads = [Pad("entry", "", origin, [("main", document)], side, own=held)]
        elif link_id is not None:
            if link_id not in links.grants:
                raise ClaimError("gone")
            kind, hub = "link", LinkHub(self.hass, link_id)
            pads = await fetch(hub)
            link = links.grants[link_id]
            for pad in pads:
                if pad.origin is None and link.origin:
                    pad.origin = proto.origin_tag(link.origin["id"], link.origin["rev"])
                match = next(
                    (e for e in reversed(self.hass.data[HISTORY].entries) if e.get("pad_version") == pad.sha), None
                )
                if match and isinstance(match.get("state"), dict):
                    pad.sidecar = {**pad.sidecar, "state": {**pad.sidecar.get("state", {}), **match["state"]}}
        elif url is not None:
            address = self._cloud()
            kind, hub = "token", TokenHub(self.hass, address or "", claim_token(url, address))
            pads = await fetch(hub)
        else:
            raise ClaimError("failed")
        for pad in pads:  # a document from the cloud still says in its id which design it was made from
            pad.docs = [(name, screen_read.unmarked(self.hass, d)[0]) for name, d in pad.docs]
            await self._keep_own(pad)
            pad.board = self._drawn(entry_id, pad, drawn_for.of_entry)
            pad.colours = self._drawn(entry_id, pad, lambda e: e.get("theme"))
        for pad in pads:  # a key that names an entity of this house is bound to it, as Try it and a preview draw it
            own = pad.sidecar.get("bindings") or {}
            docs = [await async_readable(self.hass, d) for _, d in pad.docs]  # judged below as a panel gets them
            keys = {k for d in docs for k in state_keys(d) - written_keys(d)} - set(own)
            numeric = {k for d in docs for k in numeric_keys(d)}
            found: dict[str, Any] = {}
            for d in docs:  # a slider's or a drag's own key to what its control sets
                found |= controls.shown_by(self.hass, d)
            if found := {**found, **implied(self.hass, keys, numeric)}:  # a key that names an entity shows that one
                pad.sidecar = {**pad.sidecar, "bindings": {**found, **own}}
            for slug, doc in pad.docs:
                if why := await assistant_document.async_refusal(self.hass, doc, pad.sidecar):
                    pad.problems.append(f"{slug}: {await messages.async_reason(self.hass, why)}")
        claim_id = uuid.uuid4().hex
        self.pending[claim_id] = Pending(kind, pads, hub, link_id, entry_id)
        ref = self.hass.data[HISTORY].get(entry_id).get("screen") if entry_id else None
        return await self._describe(claim_id, kind, pads, origin, ref)

    def _drawn(self, entry_id: str | None, pad: Pad, what: Callable[[dict[str, Any]], Any]) -> Any:
        """What the history says of the newest picture of this version: its glass, or the colours it was drawn in."""
        history = self.hass.data[HISTORY]
        found = [history.get(entry_id)] if entry_id else reversed(history.entries)
        return next(
            (b for e in found if (entry_id or e.get("pad_version") == pad.sha) and (b := what(e))),
            None,
        )

    async def _own(self, origin: str | None) -> dict[str, Any]:
        """The bindings and actions Home Assistant compiles for the design a pad started from, none once it changed."""
        checked = SIDECAR_SCHEMA(await self.hass.data[ASSISTANTS].own_sidecar(proto.origin_ref(origin)))
        return {k: checked[k] for k in ("bindings", "actions")}

    async def _keep_own(self, pad: Pad) -> None:
        """Drop from the pad what the cloud could have written: an action, or a template, that is not the one Home
        Assistant compiles for the design the pad started from."""
        checked = pad.own or await self._own(pad.origin)
        actions, bindings = pad.sidecar.get("actions") or {}, pad.sidecar.get("bindings") or {}

        def mine(kind: str, key: str, returned: Any) -> list[Any]:
            """[the design's own] when `returned` is it, as it is or as the cloud was sent it (pictures.py)."""
            own = checked[kind].get(key)
            return [own] if own is not None and returned in (own, pictures.blanked(own)) else []

        pad.sidecar = {
            **pad.sidecar,
            "actions": {v: own[0] for v, a in actions.items() if (own := mine("actions", v, a))},
            "bindings": {
                k: own[0] if own else b
                for k, b in bindings.items()
                if (own := mine("bindings", k, b)) or not templated(b)
            },
        }

    async def _describe(
        self, claim_id: str, kind: str, pads: list[Pad], origin: str | None, edits: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        domains, safety = catalog.counts(self.hass)
        everything = {"domains": sorted(domains), "names": True, "areas": True, "safety": sorted(safety), "exclude": []}
        ref = proto.origin_ref(origin or pads[0].origin)
        design = self.hass.data[DESIGNS].get(ref["id"]) if ref else None
        current = None
        if design is not None:
            try:
                current = await self.hass.data[ASSISTANTS].pad(design["id"])
            except RelayError:
                current = None
        was = self.hass.data[FILES].screens.get(edits["id"]) if edits and edits["kind"] == screen_read.FILE else None
        if was is not None and was.document is not None:  # a file is compared with itself as it is now
            current = {"documents": [{"document": was.document}], "sidecar": was.sidecar}
        name = _stem(design["name"]) if design else _stem(edits["name"]) if edits else "assistant"
        if was is not None and NAME.match(edits["name"]):  # type: ignore[index]
            name = edits["name"]  # type: ignore[index]  # the file itself, however long its name
        elif design and self._began(old := _stem(design["name"], {})) == design["id"]:
            name = old  # kept from this design when an umlaut still became a dash: that file is its screen
        out = []
        for pad in pads:
            found: list[dict[str, str]] = []
            for slug, doc in pad.docs:
                side = {key: pad.sidecar.get(key) for key in ("state", "bindings")}
                side["handled"] = pad.sidecar.get("actions") or {}
                held = {*(side["bindings"] or {}), *(side["state"] or {})}
                found += [
                    {**f, "page": slug} for f in await catalog.findings(self.hass, everything, doc, **side, bound=held)
                ]
            diff = difference(self.hass, current, pad) if current is not None else None
            introduced = set(diff["entities_added"]) if diff else _ids(self.hass, [d for _, d in pad.docs])
            problem = {}
            for f in found:
                entity = f["message"].partition(":")[0]
                if f["id"] in ("unknown_entity", "safety"):
                    problem.setdefault(entity, f["id"])
            bound = set(pad.sidecar.get("bindings") or {}) | set(pad.sidecar.get("state") or {}) | {PAGE_KEY}
            docs = [await async_readable(self.hass, d) for _, d in pad.docs]
            needs = sorted({k for d in docs for k in state_keys(d) - written_keys(d)} - bound)
            errors = sum(f["severity"] == "error" for f in found)
            # Judged once, here: what is written on keeping is what the person was shown, not what is there by then.
            own = pad.sidecar.get("actions") or {}
            sent = [set(own) if (verbs := declared_verbs(d)) is None else set(own) & verbs for d in docs]
            runs, does, gone = controls.judged_actions(
                self.hass, {v: a for v, a in own.items() if v in set().union(*sent)}
            )
            pad.runs = [{v: its for v, its in runs.items() if v in verbs} for verbs in sent]
            # By page: one verb can be another control on each.
            named = [
                {name for verb, name in controls.names_in(d, pad.sidecar.get("state")).items() if verb not in own}
                for d in docs
            ]
            names = set().union(*named)
            agreed, absent = controls.judged(self.hass, names)
            pad.agreed = [{name: agreed[name] for name in sorted(one) if name in agreed} for one in named]
            for d in docs:
                gone += [row for row in controls.composed(d, own) if row not in gone]
            out.append(
                {
                    "pad_id": pad.pad_id,
                    "pages": len(pad.docs),
                    "sidecar": bool(pad.sidecar.get("bindings") or pad.sidecar.get("actions")),
                    "diff": diff,
                    "introduced": [
                        {"entity_id": e, "problem": problem.get(e)} for e in sorted(introduced)[: SHOWN * 5]
                    ],
                    "controls": controls.listed(self.hass, names, does),  # all: what the person agrees to
                    # The rest of what the design's own actions do: a room, a value, a message.
                    "calls": [{"action": a.service, "aim": a.aim} for a in does if a.aim or not a.entities],
                    "not_allowed": absent + gone,  # all: these stay refused
                    "needs_entity": needs[: SHOWN * 5],
                    "findings": found[: SHOWN * 5],
                    "errors": errors,
                    "warnings": len(found) - errors,
                    "skipped": pad.skipped,
                    "problems": pad.problems,
                }
            )
        names = [s for group in stems(name, pads) for s in group]
        existing = sorted(s for s in names if _state(self.folder, s) == "claimed")
        pending = self.pending[claim_id]
        pending.name = name
        pending.shown = await self.hass.async_add_executor_job(
            lambda: {s: _written(self.folder, s) for s in names} if existing else {}
        )
        # Whether the screen of that name is the one this began from, or only has the same name.
        same = edits["id"] == f"{name}{_DOC}" if edits and was else bool(design) and self._began(name) == design["id"]
        return {
            "claim_id": claim_id,
            "source": kind,
            "name": name,
            "title": self._title(name, design, edits if edits and edits["kind"] == screen_read.DESIGN else None),
            "pads": out,
            "existing": existing,
            "same": bool(existing) and same,
            "named": bool(design or edits),
            "blocked": any(p.problems for p in pads),
            "keep_seconds": KEEP_S,
        }

    def _title(self, stem: str, *of: dict[str, Any] | None) -> str | None:
        """The name a person gave the design behind the file name `stem`."""
        kept = self.hass.data[DESIGNS].get(self._began(stem) or "")
        names = [str(d["name"]) for d in (*of, kept) if d]
        either = (stem, re.sub(r"-\d+$", "", stem))  # a second screen of one design is `kueche-2`
        return next((n for s in either for n in names if s in (_stem(n), _stem(n, {}))), None)

    def _began(self, stem: str) -> str | None:
        """The id of the design a kept screen came from."""
        screen = self.hass.data[FILES].screens.get(f"{stem}{_DOC}")
        claim = ((screen.sidecar if screen else None) or {}).get("claim")
        ref = proto.origin_ref(claim.get("origin")) if isinstance(claim, dict) else None
        return ref["id"] if ref else None

    def _plan(self, pending: Pending, mode: str, name: str | None) -> list[list[str]]:
        if mode == "replace":  # the screen the review named, never another
            plan = stems(pending.name, pending.pads)
            if any(_state(self.folder, s) == "taken" for g in plan for s in g):
                raise ClaimError("taken")
            if not pending.shown or (name and name != pending.name and _stem(name) != pending.name):
                raise ClaimError("changed")
            return plan
        want = _stem(name) if name else "assistant"
        n, chosen = 1, want
        while True:
            plan = stems(chosen, pending.pads)
            if all(_state(self.folder, s) == "free" for g in plan for s in g):
                return plan
            n += 1
            if n > 99:
                raise ClaimError("taken")
            chosen = f"{want[:44]}-{n}"

    def _source(self, pending: Pending) -> dict[str, Any] | None:
        """The store version what is being kept came from, as its history entry says."""
        history = self.hass.data[HISTORY]
        shas = {p.sha for p in pending.pads}
        found = [history.get(pending.entry_id)] if pending.entry_id else []
        found += [e for e in reversed(history.entries) if e.get("pad_version") in shas]
        return next((e["source"] for e in found if e and e.get("source")), None)

    async def apply(self, claim_id: str, mode: str, name: str | None) -> dict[str, Any]:
        """Write the screen file pairs, then hand the pad over; what was written and whether the cloud was told."""
        self._purge()
        pending = self.pending.get(claim_id)
        if pending is None:
            raise ClaimError("expired")
        if any(p.problems for p in pending.pads):
            raise ClaimError("bad_pad")
        plan = self._plan(pending, mode, name)
        at = datetime.now(UTC).isoformat(timespec="seconds")
        writes = []
        for pad, group in zip(pending.pads, plan, strict=True):
            for (_, doc), agreed, runs, stem in zip(pad.docs, pad.agreed, pad.runs, group, strict=True):
                side = {
                    "claim": {
                        "source": pending.kind,
                        "at": at,
                        "actions": "design",
                        "controls": agreed,
                        "runs": runs,
                        **({"origin": pad.origin} if pad.origin else {}),
                        **({"board": pad.board} if pad.board else {}),
                        **({"colours": pad.colours} if pad.colours else {}),
                    },
                    "bindings": pad.sidecar.get("bindings") or {},
                    "actions": {v: a for v, a in (pad.sidecar.get("actions") or {}).items() if v in runs},
                    "state": pad.sidecar.get("state") or {},
                }
                SIDECAR_SCHEMA(side)
                writes.append((stem, json.dumps(doc, indent=2, ensure_ascii=False).encode(), dump(side)))
        async with screen_edit._writing(self.hass):
            shown = pending.shown if mode == "replace" else None
            kept = await self.hass.async_add_executor_job(self._write, writes, shown)
        # A kept screen that started from somebody's shared design still credits them when it is shared (HA-284).
        await (await async_shares(self.hass)).async_kept(
            [f"file:{s}{_DOC}" for s, _, _ in writes], self._source(pending)
        )
        for stem, old in kept.items():
            self._items[stem] = {**old, "at": at}
        while len(self._items) > UNDO_KEEP:
            del self._items[next(iter(self._items))]
        if kept:
            await self._undo.async_save({"items": self._items})
        await self.hass.data[FILES].async_poll()
        await self.hass.data[FILES].async_checked()
        self.hass.data[HEALTH].async_schedule()
        handed = None
        if pending.hub is not None:
            try:
                await pending.hub.done([{"pad_id": p.pad_id, "sha256": p.sha} for p in pending.pads])
                handed = True
                if pending.link_id:
                    self.hass.data[ASSISTANTS].handed_over(pending.link_id)
            except ClaimError as err:
                _LOGGER.info("claim hand-over: %s", err.code)
                handed = False  # written here; the cloud's copy ends by itself
        del self.pending[claim_id]
        if pending.entry_id:
            await self.hass.data[HISTORY].async_save_answered(pending.entry_id)
        self.hass.data[ASSISTANTS].audit(f"Assistant work claimed as {len(writes)} screen file(s)")
        return {
            "files": [{"file": f"{s}{_DOC}", "sidecar": f"{s}{SIDECAR}", "stem": s} for s, _, _ in writes],
            "folder": "/".join(SCREENS_DIR),
            "undo": sorted(kept),
            "handed_over": handed,
        }

    def _write(self, writes: list[tuple[str, bytes, str]], shown: dict[str, str | None] | None) -> dict[str, Any]:
        """Each pair beside its final names, then renamed over them; the pairs replaced, for undo. A replace (`shown`)
        keeps each pair among the screen's earlier versions, and writes nothing where one is not as it was shown."""
        folder = self.folder
        folder.mkdir(parents=True, exist_ok=True)
        kept: dict[str, Any] = {}
        for stem, _, _ in writes:
            if _state(folder, stem) == "taken" or (_state(folder, stem) == "claimed" and shown is None):
                raise ClaimError("taken")
            if shown is not None and _written(folder, stem) != shown[stem]:
                raise ClaimError("changed")
        for stem, _, _ in writes:
            if shown is not None and _state(folder, stem) == "claimed":
                screen_edit.keep(folder, f"{stem}{_DOC}")
                side = folder / f"{stem}{SIDECAR}"
                kept[stem] = {"doc": (folder / f"{stem}{_DOC}").read_text("utf-8"), "sidecar": side.read_text("utf-8")}
        done: list[Path] = []
        try:
            for stem, doc, side in writes:
                for final, data in ((f"{stem}{SIDECAR}", side.encode()), (f"{stem}{_DOC}", doc)):
                    (folder / f".{final}.tmp").write_bytes(data)
                    done.append(folder / final)
            for stem, _, _ in writes:  # the sidecar first: a document is never seen with the pin of the one before
                for final in (f"{stem}{SIDECAR}", f"{stem}{_DOC}"):
                    os.replace(folder / f".{final}.tmp", folder / final)
        finally:
            for path in done:
                (path.parent / f".{path.name}.tmp").unlink(missing_ok=True)
        return kept

    async def undo(self, stem: str) -> None:
        """Put back the pair a replace overwrote."""
        item = self._items.get(stem)
        if item is None or not NAME.match(stem):
            raise ClaimError("no_undo")
        async with screen_edit._writing(self.hass):
            await self.hass.async_add_executor_job(self._restore, stem, item)
        del self._items[stem]
        await self._undo.async_save({"items": self._items})
        await self.hass.data[FILES].async_poll()
        self.hass.data[HEALTH].async_schedule()

    def _restore(self, stem: str, item: dict[str, Any]) -> None:
        screen_edit.keep(self.folder, f"{stem}{_DOC}")
        for final, data in ((f"{stem}{SIDECAR}", item["sidecar"]), (f"{stem}{_DOC}", item["doc"])):
            (self.folder / f".{final}.tmp").write_text(data, "utf-8")
            os.replace(self.folder / f".{final}.tmp", self.folder / final)


# --- websocket (admin only) -----------------------------------------------------------------

_FAIL = {
    "off": "claim_off",
    "no_account": "claim_no_account",
    "offline": "claim_offline",
    "timeout": "claim_offline",
    "url": "claim_url",
    "unknown": "claim_unknown",
    "mismatch": "claim_mismatch",
    "limit": "claim_limit",
    "gone": "claim_gone",
    "no_entry": "claim_no_entry",
    "empty": "claim_empty",
    "bad_pad": "claim_bad_pad",
    "too_big": "claim_too_big",
    "taken": "claim_taken",
    "changed": "claim_changed",
    "name": "claim_name",
    "expired": "claim_expired",
    "no_undo": "claim_no_undo",
    "insecure": "claim_insecure",
    "account_elsewhere": "claim_account_elsewhere",
}


def _fail(connection: websocket_api.ActiveConnection, msg_id: int, err: ClaimError) -> None:
    messages.send_error(connection, msg_id, err.code, _FAIL.get(err.code, "claim_failed"))


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{T}/review",
        vol.Exclusive("entry_id", "source"): str,
        vol.Exclusive("link_id", "source"): str,
        vol.Exclusive("url", "source"): vol.All(str, vol.Length(max=2048)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_review(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Fetch and check an entry, a live link's pad or a pasted claim URL's pad; nothing is written."""  # @req HA-82
    try:
        result = await hass.data[CLAIMS].review(msg.get("entry_id"), msg.get("link_id"), msg.get("url"))
    except ClaimError as err:
        _fail(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{T}/apply",
        vol.Required("claim_id"): str,
        vol.Required("mode"): vol.In(["replace", "new"]),
        vol.Optional("name"): vol.All(str, vol.Length(max=80)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_apply(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Write the reviewed pad as screen file pairs (replace keeps the old pair for undo), then hand the pad over."""
    try:
        result = await hass.data[CLAIMS].apply(msg["claim_id"], msg["mode"], msg.get("name"))
    except ClaimError as err:
        _fail(connection, msg["id"], err)
        return
    except (OSError, vol.Invalid) as err:
        _LOGGER.warning("claim: %s", type(err).__name__)
        messages.send_error(connection, msg["id"], "write_failed", "claim_failed")
        return
    connection.send_result(msg["id"], result)


@websocket_api.websocket_command({vol.Required("type"): f"{T}/undo", vol.Required("stem"): str})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_undo(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        await hass.data[CLAIMS].undo(msg["stem"])
    except ClaimError as err:
        _fail(connection, msg["id"], err)
        return
    connection.send_result(msg["id"])


async def async_setup(hass: HomeAssistant) -> None:
    hass.data[CLAIMS] = claims = Claims(hass)
    await claims.async_load()
    for command in (ws_review, ws_apply, ws_undo):
        websocket_api.async_register_command(hass, command)
