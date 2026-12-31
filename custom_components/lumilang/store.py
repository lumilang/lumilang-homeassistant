"""A LumiLang store's read API (HA-30): read-only, small, and validated before a panel or a card sees a byte.

The address is the person's (a private tailnet store); empty means the picker keeps its pinned list. Nothing here sends
an entity, a state or an inventory to the store.
"""

from __future__ import annotations

from collections import OrderedDict
import contextlib
from dataclasses import dataclass
import hashlib
import json
import logging
import re
import time
from typing import Any
from urllib.parse import urlencode, urlsplit

import aiohttp
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import voluptuous as vol

from . import works_with
from .account import ACCOUNT, SIGNED_OUT
from .ai import SETTINGS
from .assistant_document import scripted
from .const import CONF_STORE, DOMAIN
from .files import FILES, pinned
from .lumilang import MOST_ENDS, LumiLangError, ends_together, parse_outside

_LOGGER = logging.getLogger(__name__)

TTL = 600  # s a list is kept before it is asked again (with its ETag)
TIMEOUT = aiohttp.ClientTimeout(total=8)
MAX_ENTRIES = 50
MAX_LIST = 1024 * 1024  # bytes of a list answer
MAX_DOC = 256 * 1024  # bytes of one design
MAX_STATE = 64 * 1024  # bytes of a version's sample values
KEEP_DOCS = 20
MAX_BINDINGS = 32 * 1024  # bytes of a version's bindings.json (PLAN §3.1)
QUERY_TTL = 60  # s a search's page is kept
QUERY_KEEP = 16  # searches kept
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_SHA = re.compile(r"^[0-9a-f]{64}$")
SHARE_TOKEN = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
_SHARE_PATH = re.compile(r"/(?:v1/s|d/k)/([A-Za-z0-9_-]{16,64})/?$")


@dataclass(frozen=True)
class Fetched:
    """A version's checked bytes (what install writes), their hash, the document, and what the store calls it."""

    raw: bytes
    sha: str
    document: dict[str, Any]
    item: Any
    label: Any
    seq: Any
    yanked: bool
    state_sha: str | None
    bindings_sha: str | None = None
    design_sha: str | None = None  # a tile design's own file (share_source.DESIGN_FILE), where it is one
    share: str | None = None  # the share token it was read under; its other files are read under it too


class StoreError(Exception):
    """Why the store gave nothing: unreachable, not_found, too_big, bad_answer, bad_document or hash."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def base_of(address: str | None) -> str | None:
    """The store's origin from what was typed (http or https only), or None."""
    parts = urlsplit((address or "").strip())
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}"


def _text(v: Any, cap: int) -> str:
    return v[:cap] if isinstance(v, str) else ""


def _entry(raw: Any) -> dict[str, Any] | None:
    """One list entry as the picker needs it; None where the store's answer is not the contract's shape."""
    latest = raw.get("latest") if isinstance(raw, dict) else None
    if not isinstance(latest, dict) or not _UUID.match(str(raw.get("id"))) or not _UUID.match(str(latest.get("id"))):
        return None
    boards = (latest.get("manifest") or {}).get("board_classes")
    tags = raw.get("tags")
    return {
        "id": raw["id"],
        "version": latest["id"],
        "title": _text(raw.get("title"), 80),
        "summary": _text(raw.get("summary"), 300),
        "boards": [b[:16] for b in boards if isinstance(b, str)][:12] if isinstance(boards, list) else [],
        "tags": [t[:24] for t in tags if isinstance(t, str)][:8] if isinstance(tags, list) else [],
        "licensed": raw.get("licensed") is True,
        "label": _text(latest.get("label"), 24),
        "seq": latest["seq"] if type(latest.get("seq")) is int else 0,
    }


def _num(v: Any) -> float | None:
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def web_url(v: Any, base: str | None = None) -> str | None:
    """A web address the store named, for a link the person may follow: http(s), or a path on the store itself."""
    if not isinstance(v, str) or len(v) > 300:
        return None
    if base and v.startswith("/") and not v.startswith("//"):
        return base + v
    return v if v.startswith(("https://", "http://")) else None


def based_on(raw: Any, base: str | None = None) -> dict[str, Any] | None:
    """Whose design an item was made from: `gone` when that version is no longer shared, `author` None when they
    chose no public name; None for an item made from nothing."""
    if not isinstance(raw, dict):
        return None
    return {
        "title": _text(raw.get("title"), 80) or None,
        "author": _text(raw.get("author"), 64) or None,
        "url": web_url(raw.get("url"), base),
        "gone": raw.get("gone") is True,
    }


def count(v: Any) -> int:
    return v if type(v) is int and v > 0 else 0


def row(raw: Any, base: str | None = None) -> dict[str, Any] | None:
    """A list row as the Store page needs it: the picker's entry, the rating, installs and the ports (R1)."""
    out = _entry(raw)
    if out is None:
        return None
    rating = raw.get("rating") if isinstance(raw.get("rating"), dict) else None
    ports = raw.get("ports")
    fork = raw.get("forked_from")
    out |= {
        "author": _text(raw.get("author"), 64) or None,
        "official": raw.get("official") is True,
        "installs": raw.get("installs") if type(raw.get("installs")) is int else 0,
        "based_on": based_on(raw.get("based_on"), base),
        "on_panels": count(raw.get("on_panels")),
        "updated_at": _text(raw.get("updated_at"), 40) or None,
        "rating": (
            {
                "avg": _num(rating.get("avg")),
                "count": rating["count"] if type(rating.get("count")) is int else 0,
                "score": _num(rating.get("score")),
            }
            if rating
            else None
        ),
        "ports": [
            {
                "name": p["name"][:64],
                "domain": _text(p.get("domain"), 40) or "*",
                "required": p.get("required") is True,
                "device_class": _text(p.get("device_class"), 32) or None,
                "direction": "out" if p.get("direction") == "out" else "in",
            }
            for p in (ports if isinstance(ports, list) else [])[:64]
            if isinstance(p, dict) and isinstance(p.get("name"), str)
        ],
        "forked_from": (
            {
                "item_id": _text(fork.get("item_id"), 64) or None,
                "version_id": _text(fork.get("version_id"), 64) or None,
                "seq": fork["seq"] if type(fork.get("seq")) is int else None,
                "title": _text(fork.get("title"), 80),
            }
            if isinstance(fork, dict)
            else None
        ),
    }
    return out


async def _body(resp: aiohttp.ClientResponse, cap: int) -> bytes:
    if (resp.content_length or 0) > cap:
        raise StoreError("too_big")
    buf = bytearray()
    async for chunk in resp.content.iter_chunked(16384):
        buf += chunk
        if len(buf) > cap:
            raise StoreError("too_big")
    return bytes(buf)


class Store:
    """One store address: its list (kept 10 minutes, revalidated by ETag) and the designs fetched from it."""

    def __init__(self, hass: HomeAssistant, base: str, session: aiohttp.ClientSession | None = None) -> None:
        self.hass, self.base = hass, base
        self._session = session or async_get_clientsession(hass)
        self._items: list[dict[str, Any]] | None = None
        self._etag: str | None = None
        self._at = 0.0
        self._docs: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
        self._queries: OrderedDict[str, tuple[float, list[dict[str, Any]], str | None]] = OrderedDict()
        # version id -> (share token, item id, R5 `latest`): an unlisted item's version is read under its link.
        self._shared: dict[str, tuple[str, str, dict[str, Any]]] = {}

    async def _get(self, path: str, cap: int, headers: dict[str, str] | None = None) -> tuple[int, bytes, str | None]:
        try:
            # No redirect is followed: the store answers where it was asked.
            async with self._session.get(
                self.base + path, timeout=TIMEOUT, allow_redirects=False, headers=headers
            ) as resp:
                if resp.status == 304:
                    return 304, b"", resp.headers.get("ETag")
                if resp.status == 404:
                    raise StoreError("not_found")
                if resp.status == 410:  # the author took the link back; no other word of the design is served
                    raise StoreError("stopped")
                if resp.status != 200:
                    raise StoreError("bad_answer")
                return 200, await _body(resp, cap), resp.headers.get("ETag")
        except (aiohttp.ClientError, TimeoutError) as err:
            _LOGGER.debug("store %s: %s", path, type(err).__name__)
            raise StoreError("unreachable") from err

    async def _get_list(self, path: str, headers: dict[str, str] | None = None) -> tuple[int, bytes, str | None]:
        """`_get` for a list, whose refusals are about the address and the answer, not about one design."""
        try:
            return await self._get(path, MAX_LIST, headers)
        except StoreError as err:
            code = {"not_found": "wrong_address", "too_big": "bad_answer"}.get(err.code, err.code)
            raise StoreError(code) from err

    async def async_items(self) -> list[dict[str, Any]]:
        if self._items is not None and time.monotonic() - self._at < TTL:
            return self._items
        headers = {"If-None-Match": self._etag} if self._etag and self._items is not None else None
        status, body, etag = await self._get_list(f"/v1/items?kind=scene&limit={MAX_ENTRIES}", headers)
        if status == 200:
            try:
                raw = json.loads(body)["items"]
            except (ValueError, KeyError, TypeError) as err:
                raise StoreError("bad_answer") from err
            if not isinstance(raw, list):
                raise StoreError("bad_answer")
            self._items = [e for r in raw if (e := _entry(r))][:MAX_ENTRIES]
            self._etag = etag
        self._at = time.monotonic()
        return self._items or []

    async def async_fetch(self, version: str) -> Fetched:
        """A version, hash-checked against the address the store gave it and checked as a LumiLang document. A version
        opened by a share link (`async_open_share`) is read through that link: an unlisted item has no public route."""
        if not _UUID.match(version):
            raise StoreError("not_found")
        if version in self._shared:
            return await self._fetch_shared(version)
        _, body, _etag = await self._get(f"/v1/versions/{version}", 64 * 1024)
        try:
            answer = json.loads(body)
            blob = answer["blob"]
            sha, size = blob["sha256"], blob["size"]
        except (ValueError, KeyError, TypeError) as err:
            raise StoreError("bad_answer") from err
        if not isinstance(sha, str) or not _SHA.match(sha) or not isinstance(size, int):
            raise StoreError("bad_answer")
        if size > MAX_DOC:
            raise StoreError("too_big")
        item = answer.get("item")
        return await self._fetched(
            sha,
            item.get("id") if isinstance(item, dict) else None,
            answer,
            answer.get("yanked_at") is not None,
        )

    async def _fetched(
        self, sha: str, item: Any, answer: dict[str, Any], yanked: bool, token: str | None = None
    ) -> Fetched:
        raw = await self._blob(sha, MAX_DOC, token)
        try:
            doc = parse_outside(raw.decode())
        except (UnicodeDecodeError, LumiLangError) as err:
            # The card can only name the code: the log is where the reason for an unreadable store design is.
            _LOGGER.warning("store design %s (%s) cannot be read: %s", item, sha[:12], err)
            raise StoreError("bad_document") from err
        if scripted(doc):  # what others wrote draws a screen; it brings no code (HA-76)
            raise StoreError("script")
        return Fetched(
            raw,
            sha,
            doc,
            item,
            answer.get("label"),
            answer.get("seq"),
            yanked,
            _state_sha(answer),
            _state_sha(answer, "bindings"),
            _state_sha(answer, "generator", "generator/design.json"),
            token,
        )

    async def async_open_share(self, token: str) -> dict[str, Any]:
        """R5: an unlisted item by its share link, as a Store page row; its newest version is then read under the
        link."""
        if not SHARE_TOKEN.match(token):
            raise StoreError("not_found")
        answer = await self._json(f"/v1/s/{token}")
        latest = answer.get("latest")
        if not isinstance(latest, dict):
            raise StoreError("not_found")  # nothing released under the link (yet)
        manifest = latest.get("manifest") if isinstance(latest.get("manifest"), dict) else {}
        out = row({**answer, "ports": manifest.get("placeholders")}, self.base)
        if out is None:
            raise StoreError("bad_answer")
        # The link's answer names each version's licence in its list, not on `latest`.
        listed = answer.get("versions")
        licence = next(
            (
                _text(v.get("license"), 64)
                for v in (listed if isinstance(listed, list) else [])
                if isinstance(v, dict) and v.get("id") == latest.get("id")
            ),
            "",
        )
        self._shared[out["version"]] = (token, out["id"], latest)
        while len(self._shared) > KEEP_DOCS:
            self._shared.pop(next(iter(self._shared)))
        return {
            **out,
            "share": token,
            **self._made(answer),
            "description": _text(answer.get("description"), 8000),
            "works_with": works_with.clean(answer.get("works_with")),
            "changelog": _text(latest.get("changelog"), 2000),
            # The one version the link serves, as the item sheet lists versions.
            "versions": [
                {
                    "id": out["version"],
                    "seq": out["seq"],
                    "label": out["label"],
                    "changelog": _text(latest.get("changelog"), 2000),
                    "created_at": _text(latest.get("created_at"), 40),
                    "yanked": False,
                    "license": licence
                    or _text(latest.get("license"), 64)
                    or _text((latest.get("manifest") or {}).get("license"), 64),
                }
            ],
        }

    async def async_fetch_shared(self, version: str, token: str) -> Fetched:
        """A pinned version installed from a share link: the link is opened again when this store has not seen it."""
        if version not in self._shared:
            await self.async_open_share(token)
        if version not in self._shared:  # the link's newest version moved on: the pinned one is not served under it
            raise StoreError("not_found")
        return await self._fetch_shared(version)

    async def _fetch_shared(self, version: str) -> Fetched:
        token, item, latest = self._shared[version]
        files = latest.get("files") if isinstance(latest.get("files"), list) else []
        sha = next((f.get("sha256") for f in files if isinstance(f, dict) and f.get("role") == "document"), None)
        if not isinstance(sha, str) or not _SHA.match(sha):
            raise StoreError("bad_answer")
        return await self._fetched(sha, item, latest, False, token)

    async def _blob(self, sha: str, cap: int, token: str | None = None) -> bytes:
        # The blob's path is built here from its hash (and the link's token), never taken from the answer.
        _, raw, _etag = await self._get(f"/v1/s/{token}/blobs/{sha}" if token else f"/v1/blobs/{sha}", cap)
        if hashlib.sha256(raw).hexdigest() != sha:
            raise StoreError("hash")
        return raw

    async def async_state(self, sha: str, token: str | None = None) -> dict[str, Any]:
        """The sample values a version carries (its `state` file), hash-checked; an object or nothing."""
        try:
            state = json.loads((await self._blob(sha, MAX_STATE, token)).decode())
        except (ValueError, UnicodeDecodeError) as err:
            raise StoreError("bad_document") from err
        if not isinstance(state, dict) or ends_together(state) > MOST_ENDS:
            raise StoreError("bad_document")
        return state

    async def async_bindings(self, sha: str, token: str | None = None) -> Any:
        """A version's `bindings.json`, hash-checked, as JSON (store_ports checks its shape)."""
        try:
            return json.loads((await self._blob(sha, MAX_BINDINGS, token)).decode())
        except (ValueError, UnicodeDecodeError) as err:
            raise StoreError("bad_bindings") from err

    async def async_design(self, got: Fetched) -> bytes | None:
        """A version's `generator/design.json`, hash-checked, where it is a tile design (share_source reads it)."""
        return await self._blob(got.design_sha, MAX_DOC, got.share) if got.design_sha else None

    async def _json(self, path: str, cap: int = MAX_LIST) -> dict[str, Any]:
        _, body, _etag = await self._get(path, cap)
        return self._object(body)

    @staticmethod
    def _object(body: bytes) -> dict[str, Any]:
        try:
            answer = json.loads(body)
        except ValueError as err:
            raise StoreError("bad_answer") from err
        if not isinstance(answer, dict):
            raise StoreError("bad_answer")
        return answer

    async def async_list(self, query: dict[str, str]) -> tuple[list[dict[str, Any]], str | None]:
        """One page of R1 for a search (kept QUERY_TTL, the last QUERY_KEEP searches): rows and the next cursor."""
        key = urlencode(sorted(query.items()))
        held = self._queries.get(key)
        if held and time.monotonic() - held[0] < QUERY_TTL:
            self._queries.move_to_end(key)
            return held[1], held[2]
        path = f"/v1/items?{urlencode({'kind': 'scene', 'limit': MAX_ENTRIES, **query})}"
        answer = self._object((await self._get_list(path))[1])
        raw, nxt = answer.get("items"), answer.get("next")
        if not isinstance(raw, list):
            raise StoreError("bad_answer")
        rows = [r for x in raw if (r := row(x, self.base))][:MAX_ENTRIES]
        nxt = nxt if isinstance(nxt, str) and len(nxt) <= 200 else None
        self._queries[key] = (time.monotonic(), rows, nxt)
        while len(self._queries) > QUERY_KEEP:
            self._queries.popitem(last=False)
        return rows, nxt

    async def async_item(self, item: str) -> dict[str, Any]:
        """R2: one item with its released versions and their changelogs."""
        if not _UUID.match(item):
            raise StoreError("not_found")
        answer = await self._json(f"/v1/items/{item}")
        out = row(answer, self.base)
        if out is None:
            raise StoreError("bad_answer")
        out |= self._made(answer)
        versions = answer.get("versions")
        out["description"] = _text(answer.get("description"), 8000)
        out["works_with"] = works_with.clean(answer.get("works_with"))
        out["versions"] = [
            {
                "id": v["id"],
                "seq": v.get("seq") if type(v.get("seq")) is int else 0,
                "label": _text(v.get("label"), 24),
                "changelog": _text(v.get("changelog"), 2000),
                "created_at": _text(v.get("created_at"), 40),
                "yanked": v.get("yanked_at") is not None,
                "license": _text(v.get("license"), 64),
            }
            for v in (versions if isinstance(versions, list) else [])[:100]
            if isinstance(v, dict) and _UUID.match(str(v.get("id")))
        ]
        return out

    def _made(self, answer: dict[str, Any]) -> dict[str, Any]:
        """Where people add a photo of the design on their wall, and how many did (only on one item's own answer)."""
        return {"made_url": web_url(answer.get("made_url"), self.base), "made_count": count(answer.get("made_count"))}

    async def async_picks(self, lang: str) -> dict[str, Any]:
        """Our pick and the starters, in `lang` where the store has the words; `not_found` from a store before them."""
        answer = await self._json(f"/v1/items/picks?{urlencode({'lang': lang})}")
        starters = answer.get("starters")
        return {
            "pick": row(answer["pick"], self.base) if isinstance(answer.get("pick"), dict) else None,
            "current": answer.get("current") is True,
            "starters": [r for x in (starters if isinstance(starters, list) else [])[:12] if (r := row(x, self.base))],
        }

    async def async_ratings(self, item: str, cursor: str | None = None) -> dict[str, Any] | None:
        """R6: the summary and a page of ratings, newest first; None where the store has no ratings yet (404)."""
        if not _UUID.match(item):
            raise StoreError("not_found")
        try:
            answer = await self._json(
                f"/v1/items/{item}/ratings?{urlencode({'limit': 20, **({'cursor': cursor} if cursor else {})})}"
            )
        except StoreError as err:
            if err.code == "not_found":
                return None
            raise
        summary = answer.get("summary") if isinstance(answer.get("summary"), dict) else {}
        hist = summary.get("hist")
        rows = answer.get("ratings")
        return {
            "summary": {
                "avg": _num(summary.get("avg")),
                "count": summary.get("count") if type(summary.get("count")) is int else 0,
                "hist": [h if type(h) is int else 0 for h in hist][:5] if isinstance(hist, list) else [0] * 5,
            },
            "ratings": [
                {
                    "id": _text(r.get("id"), 40),
                    "author": _text(r.get("author"), 64) or None,
                    "stars": r["stars"],
                    "comment": _text(r.get("comment"), 1000),
                    "created_at": _text(r.get("created_at"), 40),
                    "updated_at": _text(r.get("updated_at"), 40),
                    "version_seq": r.get("version_seq") if type(r.get("version_seq")) is int else None,
                }
                for r in (rows if isinstance(rows, list) else [])[:100]
                if isinstance(r, dict) and type(r.get("stars")) is int and 1 <= r["stars"] <= 5
            ],
            "next": answer.get("next") if isinstance(answer.get("next"), str) else None,
        }

    async def async_document(self, version: str) -> dict[str, Any]:
        return (await self.async_preview(version))[0]

    async def async_preview(self, version: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """A version's document and the sample values it carries (empty where it has none, or none that can be read)."""
        if version in self._docs:
            return self._docs[version]
        got = await self.async_fetch(version)
        state: dict[str, Any] = {}
        if got.state_sha:
            with contextlib.suppress(StoreError):
                state = await self.async_state(got.state_sha, got.share)
        if len(self._docs) >= KEEP_DOCS:
            self._docs.pop(next(iter(self._docs)))
        self._docs[version] = (got.document, state)
        return got.document, state


def share_token(link: str) -> str | None:
    """The token of a share link (`https://<store>/d/k/<token>`, `/v1/s/<token>` as it was before, or the token alone);
    None for anything else."""
    link = link.strip()
    if SHARE_TOKEN.match(link):
        return link
    m = _SHARE_PATH.search(urlsplit(link).path)
    return m[1] if m else None


def _state_sha(answer: dict[str, Any], role: str = "state", path: str | None = None) -> str | None:
    """The hash of the version's file of this role (`state`, `bindings`), and at this path where one is named, if it
    lists one."""
    files = answer.get("files")
    for f in files if isinstance(files, list) else []:
        sha = f.get("sha256") if isinstance(f, dict) else None
        if not isinstance(f, dict) or (path and f.get("path") != path):
            continue
        if f.get("role") == role and isinstance(sha, str) and _SHA.match(sha):
            return sha
    return None


def _store(hass: HomeAssistant) -> Store | None:
    """The store anonymous reads go to: the typed address, else the linked account's service (which serves it)."""
    base = base_of(hass.data[SETTINGS].data.get(CONF_STORE))
    if base is None and (account := hass.data.get(ACCOUNT)) is not None and account.state != SIGNED_OUT:
        base = account.client.base
    if base is None:
        return None
    held: Store | None = hass.data.get(DOMAIN, {}).get("store")
    if held is None or held.base != base:
        held = hass.data.setdefault(DOMAIN, {})["store"] = Store(hass, base)
    return held


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/designs/store"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_store(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The store's designs for the picker, with the screen file each gave: `off`, `ok`, `offline`."""  # @req HA-30
    if (store := _store(hass)) is None:
        connection.send_result(msg["id"], {"state": "off", "items": []})
        return
    try:
        items = await store.async_items()
    except StoreError as err:
        connection.send_result(msg["id"], {"state": "offline", "reason": err.code, "items": []})
        return
    held = pinned(hass.data[FILES].screens)
    connection.send_result(msg["id"], {"state": "ok", "items": [{**e, "installed": held.get(e["id"])} for e in items]})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/designs/store_document", vol.Required("version"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_store_document(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """One store design, checked, and its sample values, for a card's preview."""  # @req HA-30
    if (store := _store(hass)) is None:
        connection.send_error(msg["id"], "no_store", "no_store")
        return
    try:
        document, state = await store.async_preview(msg["version"])
        connection.send_result(msg["id"], {"document": document, "state": state})
    except StoreError as err:
        connection.send_error(msg["id"], err.code, err.code)


@callback
def async_setup(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_store)
    websocket_api.async_register_command(hass, ws_store_document)
