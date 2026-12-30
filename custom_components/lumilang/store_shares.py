"""What this account shared (HA-30, CLD-66): My shares with each item's visibility, its share link and a pending
approval; make one private again (unlist); and open someone's share link to adopt it.

My shares and unlist go signed in to the account service (store_client.py). A share link is read anonymously, and
only from the store this Home Assistant reads: a link to another host is refused, not fetched.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
import voluptuous as vol

from .const import DOMAIN
from .store import _UUID, StoreError, _text, based_on, count, share_token, web_url
from .store_browse import _decorate, _need, _send
from .store_client import async_call

MAX_SHARES = 100


def _share(raw: Any) -> dict[str, Any] | None:
    """One of my items as My shares shows it; None where the answer is not the contract's shape (W11)."""
    if not isinstance(raw, dict) or not _UUID.match(str(raw.get("id"))):
        return None
    sub = raw.get("pending_submission")
    url = raw.get("share_url")
    return {
        "id": raw["id"],
        "title": _text(raw.get("title"), 80),
        "visibility": raw.get("visibility")
        if raw.get("visibility") in ("private", "unlisted", "public")
        else "private",
        "versions": raw.get("versions") if type(raw.get("versions")) is int else 0,
        "updated_at": _text(raw.get("updated_at"), 40) or None,
        "share_url": url
        if isinstance(url, str) and url.startswith(("https://", "http://")) and len(url) <= 300
        else None,
        "on_panels": count(raw.get("on_panels")),
        "made_count": count(raw.get("made_count")),
        "made_url": web_url(raw.get("made_url")),
        "based_on": based_on(raw.get("based_on")),
        "submission": (
            {
                "id": _text(sub.get("id"), 40),
                "target": sub.get("target") if sub.get("target") in ("unlisted", "public") else "unlisted",
                "approve_url": _text(sub.get("approve_url"), 300),
                "expires_at": _text(sub.get("expires_at"), 40) or None,
            }
            if isinstance(sub, dict)
            else None
        ),
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/store/shares"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_shares(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The linked account's own store items, newest first: visibility, share link, pending approval."""
    try:
        answer = await async_call(hass, "GET", f"/v1/me/items?limit={MAX_SHARES}") or {}
    except StoreError as err:
        _send(connection, msg["id"], err)
        return
    raw = answer.get("items")
    items = [s for x in (raw if isinstance(raw, list) else [])[:MAX_SHARES] if (s := _share(x))]
    # The store answers a page; more than one page is said, not dropped silently.
    connection.send_result(msg["id"], {"items": items, "more": isinstance(answer.get("next"), str)})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/store/unlist", vol.Required("item_id"): vol.All(str, vol.Match(_UUID))}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_unlist(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Make one of my items private again: its share link stops opening it, a listing ends (W7)."""
    try:
        await async_call(hass, "PATCH", f"/v1/items/{msg['item_id']}", {"visibility": "private"})
    except StoreError as err:
        _send(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {"visibility": "private"})


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/store/open_share", vol.Required("url"): vol.All(str, vol.Length(max=400))}
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_open_share(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A share link (or its token) as a Store page item, ready for the adopt sheet; `other_store` for a link to a
    store this Home Assistant does not read, `bad_link` for anything that is no share link."""
    link = msg["url"].strip()
    try:
        store = _need(hass)
        if (token := share_token(link)) is None:
            raise StoreError("bad_link")
        host = urlsplit(link).netloc
        if host and host.lower() != urlsplit(store.base).netloc.lower():
            raise StoreError("other_store")
        item = await store.async_open_share(token)
    except StoreError as err:
        _send(connection, msg["id"], err)
        return
    connection.send_result(msg["id"], {"item": _decorate(hass, [item])[0]})


def async_setup(hass: HomeAssistant) -> None:
    for command in (ws_shares, ws_unlist, ws_open_share):
        websocket_api.async_register_command(hass, command)
