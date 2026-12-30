"""The Store page's commands (HA-30, HA-76): browse and rank, one item with its ratings, rate it, a version's ports
with this home's candidates, a mapping's check, and which installed designs have a newer version.

Reads go to the store anonymously (store.py); a rating goes signed in to the account service (store_client.py).
Nothing here sends an entity, a state or an inventory: candidates and checks are worked out in Home Assistant.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
import voluptuous as vol

from . import messages, works_with
from .ai import SETTINGS
from .const import CONF_STORE, DEFAULT_CLOUD_URL, DOMAIN
from .files import FILES, pinned
from .lineage import SHARES, async_shares
from .lumilang import panel_only_keys
from .share_source import actions_of, async_opened, ports_of
from .store import _UUID, SHARE_TOKEN, Fetched, Store, StoreError, _store, base_of
from .store_client import async_call, linked
from .store_ports import (
    Places,
    PortsError,
    candidates,
    changed_ports,
    check,
    is_safety_port,
    legacy_ports,
    parse_bindings_file,
)
from .websocket import _loaded
from .write_out import async_readable

_LOGGER = logging.getLogger(__name__)

UPDATES_TTL = 600  # s between two looks for newer versions (PLAN §2d.7)
SORTS = ("rating", "installs", "new", "stars")


def _send(connection: websocket_api.ActiveConnection, msg_id: int, err: StoreError) -> None:
    detail = getattr(err, "params", None) or {}
    connection.send_error(msg_id, err.code, str(detail.get("resetsAt") or detail.get("path") or err.code))


def _need(hass: HomeAssistant) -> Store:
    if (store := _store(hass)) is None:
        raise StoreError("no_store")
    return store


async def async_ports(store: Store, got: Fetched) -> tuple[list[dict[str, Any]], str, dict[str, Any]]:
    """A version's ports (its bindings file, else the state keys it reads), where they came from, its sample values."""
    sample = await store.async_state(got.state_sha, got.share) if got.state_sha else {}
    if (design := await store.async_design(got)) is not None:  # a tile design: one entity a slot (HA-76)
        return ports_of(await async_opened(store.hass, design)), "design", sample
    if got.bindings_sha:
        try:
            ports = parse_bindings_file(await store.async_bindings(got.bindings_sha, got.share))
        except PortsError as err:
            raise StoreError(err.code) from err
        for p in ports:
            if p["key"] in sample:
                p["sample"] = sample[p["key"]]
        source, document = "bindings", got.document
    else:
        source, document = "state_keys", await async_readable(store.hass, got.document)
        ports = legacy_ports(document, sample)
    own = panel_only_keys(document)
    for p in ports:
        if p["direction"] == "in" and p["key"] in own:
            p["panel_only"] = True
    return ports, source, sample


def panel_area(hass: HomeAssistant, panel_id: str | None) -> str | None:
    panel = next((p for p in _loaded(hass) if p.panel_id == panel_id), None) if panel_id else None
    dev = dr.async_get(hass).async_get(panel.device_id) if panel is not None and panel.device_id else None
    return dev.area_id if dev else None


def mapping_of(sidecar: dict[str, Any] | None) -> dict[str, str]:
    """The person's mapping as a sidecar holds it: port key -> entity id."""
    bindings = (sidecar or {}).get("bindings") or {}
    return {
        k: b["entity_id"] for k, b in bindings.items() if isinstance(b, dict) and isinstance(b.get("entity_id"), str)
    }


def showing(hass: HomeAssistant, file: str) -> list[str]:
    """The panels showing a screen file now."""
    return [p.panel_id for p in _loaded(hass) if getattr(p, "file", None) == file]


def installed(hass: HomeAssistant, pin: dict[str, Any]) -> dict[str, Any]:
    """A store pin with what this home did with it: the mapping it installed with and the panels showing it."""
    screen = hass.data[FILES].screens.get(pin["file"])
    return {
        **public_pin(pin),
        "mapping": mapping_of(screen.sidecar if screen else None),
        "panel_ids": showing(hass, pin["file"]),
    }


def public_pin(pin: dict[str, Any]) -> dict[str, Any]:
    """A pin as the page sees it: without the ports it keeps for itself."""
    return {k: v for k, v in pin.items() if k != "ports"}


def fetch_pinned(store: Store, pin: dict[str, Any]) -> Any:
    """The pinned version, read under its share link when it was installed from one."""
    return (
        store.async_fetch_shared(pin["version"], pin["share"])
        if pin.get("share")
        else store.async_fetch(pin["version"])
    )


def _decorate(hass: HomeAssistant, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each row with what this home has: the file it installed, whether a newer version exists, and the domains its
    required ports need that no entity here has (worked out here; the store never learns them)."""
    held = pinned(hass.data[FILES].screens)
    credits = shares.credits if (shares := hass.data.get(SHARES)) else {}
    have = {s.domain for s in hass.states.async_all()}
    out = []
    for r in rows:
        missing = sorted({p["domain"] for p in r["ports"] if p["required"] and p["direction"] == "in"} - have - {"*"})
        pin = held.get(r["id"])
        newer = pin is not None and pin.get("version") != r["version"] and r["seq"] > (pin.get("seq") or 0)
        out.append(
            {
                **r,
                **({"works_with": works_with.shown(hass, r["works_with"])} if r.get("works_with") else {}),
                "installed": installed(hass, pin) if pin else None,
                # Put on a panel or copied here (a tile design leaves no file): a photo of it may be added.
                "used_here": pin is not None or r["id"] in credits,
                "bindable": not missing,
                "missing_domains": missing,
                "update": {"version": r["version"], "label": r["label"], "seq": r["seq"]} if newer else None,
            }
        )
    return out


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/store/list",
        vol.Optional("q"): vol.All(str, vol.Length(max=200)),
        vol.Optional("tag"): vol.All(str, vol.Length(max=40)),
        vol.Optional("board"): vol.All(str, vol.Length(max=40)),
        vol.Optional("sort"): vol.In(SORTS),
        vol.Optional("cursor"): vol.All(str, vol.Length(max=200)),
        vol.Optional("bindable_only", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_list(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """One page of the store for a search: `off` without a store, `offline` when it did not answer."""  # @req HA-30
    if (store := _store(hass)) is None:
        connection.send_result(msg["id"], {"state": "off", "items": [], "next": None})
        return
    query = {k: msg[k] for k in ("q", "tag", "board", "sort", "cursor") if msg.get(k)}
    try:
        rows, nxt = await store.async_list(query)
    except StoreError as err:
        connection.send_result(msg["id"], {"state": "offline", "reason": err.code, "items": [], "next": None})
        return
    items = _decorate(hass, rows)
    if msg["bindable_only"]:
        items = [i for i in items if i["bindable"]]
    connection.send_result(msg["id"], {"state": "ok", "items": items, "next": nxt})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/store/picks", vol.Optional("lang", default="en"): vol.In(("en", "de"))}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_picks(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """This week's pick and the starters. `absent`: a store from before them; a store that does not answer shows none,
    and the list below says why."""  # @req HA-286
    out: dict[str, Any] = {"pick": None, "current": False, "starters": [], "absent": False}
    if (store := _store(hass)) is not None:
        await async_shares(hass)
        try:
            got = await store.async_picks(msg["lang"])
        except StoreError as err:
            _LOGGER.debug("store picks: %s", err.code)
            out["absent"] = err.code == "not_found"
        else:
            out |= {
                "pick": _decorate(hass, [got["pick"]])[0] if got["pick"] else None,
                "current": got["current"],
                "starters": _decorate(hass, got["starters"]),
            }
    connection.send_result(msg["id"], out)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/store/item",
        vol.Required("item"): str,
        vol.Optional("share"): vol.All(str, vol.Match(SHARE_TOKEN)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_item(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """One item, its versions with their changelogs, the first page of its ratings and the person's own rating. With
    `share` (the token of a share link) an unlisted item: what the link serves, and ratings only where the store
    gives them for an unlisted item."""
    await async_shares(hass)
    try:
        store = _need(hass)
        if msg.get("share"):
            opened = await store.async_open_share(msg["share"])
            if opened["id"] != msg["item"]:
                raise StoreError("not_found")
            (item,) = _decorate(hass, [opened])
            try:
                ratings = await store.async_ratings(msg["item"])
            except StoreError as err:  # an unlisted item may have no public ratings route; the sheet still shows
                _LOGGER.debug("store shared ratings: %s", err.code)
                ratings = None
        else:
            (item,) = _decorate(hass, [await store.async_item(msg["item"])])
            ratings = await store.async_ratings(msg["item"])
    except StoreError as err:
        _send(connection, msg["id"], err)
        return
    mine = None
    if linked(hass):
        try:
            got = await async_call(hass, "GET", f"/v1/me/ratings?item_id={msg['item']}")
            rows = (got or {}).get("ratings") or []
            mine = next(
                (
                    {"stars": r["stars"], "comment": r.get("comment") or "", "updated_at": r.get("updated_at")}
                    for r in rows
                    if isinstance(r, dict) and r.get("item_id") == msg["item"] and type(r.get("stars")) is int
                ),
                None,
            )
        except StoreError as err:
            _LOGGER.debug("store my rating: %s", err.code)
    connection.send_result(msg["id"], {"item": item, "ratings": ratings, "mine": mine, "account": linked(hass)})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/store/ratings",
        vol.Required("item"): str,
        vol.Optional("cursor"): vol.All(str, vol.Length(max=200)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_ratings(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A further page of an item's ratings."""
    try:
        connection.send_result(msg["id"], await _need(hass).async_ratings(msg["item"], msg.get("cursor")))
    except StoreError as err:
        _send(connection, msg["id"], err)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/store/rate",
        vol.Required("item"): vol.All(str, vol.Match(_UUID)),
        vol.Required("stars"): vol.All(int, vol.Range(min=1, max=5)),
        vol.Optional("comment"): vol.All(str, vol.Length(max=1000)),
        vol.Optional("version"): vol.All(str, vol.Match(_UUID)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_rate(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Rate an item 1-5 with an optional comment (one per account; the store says when it may not be rated)."""
    body: dict[str, Any] = {"stars": msg["stars"]}
    if msg.get("comment", "").strip():
        body["comment"] = msg["comment"].strip()
    if msg.get("version"):
        body["version_id"] = msg["version"]
    try:
        got = await async_call(hass, "PUT", f"/v1/items/{msg['item']}/rating", body) or {}
    except StoreError as err:
        _send(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {k: got.get(k) for k in ("stars", "comment", "created_at", "updated_at")})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/store/unrate", vol.Required("item"): vol.All(str, vol.Match(_UUID))}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_unrate(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    try:
        await async_call(hass, "DELETE", f"/v1/items/{msg['item']}/rating")
    except StoreError as err:
        _send(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/store/ports", vol.Required("version"): str, vol.Optional("panel_id"): str}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_ports(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A version's ports, each with up to eight of this home's entities ranked for it and, where one stands out and
    nothing about it is a safety matter, the one picked by itself."""  # @req HA-30
    try:
        store = _need(hass)
        got = await store.async_fetch(msg["version"])
        ports, source, sample = await async_ports(store, got)
        design = await store.async_design(got)
        file = await async_opened(hass, design) if design is not None else None
    except StoreError as err:
        _send(connection, msg["id"], err)
        return
    area = panel_area(hass, msg.get("panel_id"))
    places = Places(hass)
    out = []
    for port in ports:
        found, auto = candidates(hass, port, area, places)
        out.append({**port, "safety": is_safety_port(port), "candidates": found, **({"auto": auto} if auto else {})})
    # What its buttons do beyond their own entity, read before anything is made; what was taken out of them.
    said = {"actions": actions_of(file), "left_out": file["left_out"]} if file else {}
    connection.send_result(msg["id"], {"source": source, "ports": out, "sample": sample, **said})


MAPPING = vol.Schema({vol.Match(r"^[a-z0-9_.]{1,64}$"): vol.Any(None, vol.All(str, vol.Length(max=255)))})


def clean(mapping: dict[str, str | None]) -> dict[str, str]:
    return {k: v for k, v in mapping.items() if v}


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/store/check",
        vol.Required("version"): str,
        vol.Required("mapping"): MAPPING,
        vol.Optional("panel_id"): str,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_check(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What is wrong with a mapping before it is installed; `ok` is false while an error stands."""  # @req HA-30
    try:
        store = _need(hass)
        ports, _source, _sample = await async_ports(store, await store.async_fetch(msg["version"]))
    except StoreError as err:
        _send(connection, msg["id"], err)
        return
    found = check(hass, ports, clean(msg["mapping"]))
    connection.send_result(msg["id"], {"ok": not any(f["level"] == "error" for f in found), "findings": found})


def forget_updates(hass: HomeAssistant) -> None:
    """An install, re-map or removal changed what is pinned: the next look for updates asks again."""
    hass.data.get(DOMAIN, {}).pop("store_updates", None)


async def _latest(store: Store, pin: dict[str, Any]) -> dict[str, Any]:
    """The item's newest released version as `{version, seq, label, title, changelog}`: R2, or R5 for a share-link
    install."""
    if pin.get("share"):
        item = await store.async_open_share(pin["share"])
    else:
        item = await store.async_item(pin["item"])
    latest = next((v for v in item.get("versions", []) if v["id"] == item["version"]), None) or item
    return {
        "version": item["version"],
        "seq": item["seq"],
        "label": item["label"],
        "title": item["title"],
        "changelog": latest.get("changelog", ""),
    }


async def async_updates(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Each installed store design with a newer released version: never applied by itself (HA-30). Each says the
    mapping it was installed with, where it shows, and which ports of the newer version are new or changed (only
    those are asked again)."""
    store = _need(hass)
    data = hass.data.setdefault(DOMAIN, {})
    held = data.get("store_updates")
    if held and held[0] == store.base and time.monotonic() - held[1] < UPDATES_TTL:
        return held[2]
    out = []
    for pin in pinned(hass.data[FILES].screens).values():
        try:
            latest = await _latest(store, pin)
            if latest["seq"] <= (pin.get("seq") or 0) or latest["version"] == pin["version"]:
                continue
            new_ports, _s, _sample = await async_ports(store, await store.async_fetch(latest["version"]))
            old_ports = pin.get("ports")
            if old_ports is None:  # a pin from before ports were kept: the version is read again
                try:
                    old_ports, _s, _sample = await async_ports(store, await fetch_pinned(store, pin))
                except StoreError:
                    old_ports = []  # the pinned version is gone and nothing says what it had: every port is asked
        except StoreError as err:
            _LOGGER.warning("store update %s: not checked: %s", pin["file"], err.code)
            continue
        info = installed(hass, pin)
        asked = set(changed_ports(old_ports, new_ports))  # no old ports (it is gone): every port is asked
        out.append(
            {
                "file": pin["file"],
                "panel_ids": info["panel_ids"],
                "pin": public_pin(pin),
                "title": latest["title"],
                "mapping": info["mapping"],
                "latest": {
                    "id": latest["version"],
                    "seq": latest["seq"],
                    "label": latest["label"],
                    "changelog": latest["changelog"],
                },
                "new_ports": [p["key"] for p in new_ports if p["direction"] == "in" and p["key"] in asked],
            }
        )
    data["store_updates"] = (store.base, time.monotonic(), out)
    return out


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/store/updates"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_updates(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Installed store designs with a newer version, asked at most every ten minutes."""  # @req HA-30
    if _store(hass) is None:
        connection.send_result(msg["id"], {"updates": []})
        return
    try:
        connection.send_result(msg["id"], {"updates": await async_updates(hass)})
    except StoreError as err:
        _send(connection, msg["id"], err)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/store/installed"})
@websocket_api.require_admin
@callback
def ws_installed(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Every store design installed here, listed or not (one from a share link has no Store card): its pin, the
    mapping it has and the panels showing it, so it can be re-mapped or removed. Local only; nothing is asked."""
    pins = sorted(pinned(hass.data[FILES].screens).values(), key=lambda p: p["file"])
    connection.send_result(msg["id"], {"installed": [installed(hass, p) for p in pins]})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/store/use",
        vol.Optional("url", default=DEFAULT_CLOUD_URL): vol.All(str, vol.Length(max=300)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_use(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The store page's own button: read this store (LumiLang's unless another address is given), as the options'
    store address does; nothing is asked of the store until the page lists it."""  # @req HA-30
    if base_of(msg["url"]) is None:
        messages.send_error(connection, msg["id"], "store_address_invalid", "store_address_invalid")
        return
    await hass.data[SETTINGS].async_set(**{CONF_STORE: msg["url"].strip()})
    connection.send_result(msg["id"])


def async_setup(hass: HomeAssistant) -> None:
    commands = (
        ws_list,
        ws_picks,
        ws_item,
        ws_ratings,
        ws_rate,
        ws_unrate,
        ws_ports,
        ws_check,
        ws_updates,
        ws_installed,
        ws_use,
    )
    for command in commands:
        websocket_api.async_register_command(hass, command)
