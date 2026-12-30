"""Which integrations a shared design works with (HA-282): read from the entities it shows or its buttons use, before
their ids are replaced. What leaves this home of it is each integration's domain and name, whether it is a custom one,
and a custom one's public GitHub repository; never an entity, a version, a device's name or an address. It is
information with a quick link for whoever opens the design, and never keeps them from using it.
"""  # @req HA-282

from __future__ import annotations

import asyncio
from collections.abc import Iterable
import logging
import re
from typing import Any
from urllib.parse import urlsplit

import aiohttp
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.loader import Integration, IntegrationNotFound, async_get_integration, async_get_loaded_integration
import voluptuous as vol

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

MOST = 20
OFFERED = 500  # a home's own list to choose from
_DOMAIN = re.compile(r"^[a-z0-9_]{1,64}\Z")
_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})\Z")
_REPO = re.compile(r"^[A-Za-z0-9._-]{1,100}\Z")
# What a person builds from their own entities, or a test: whoever opens the design has nothing to add for it.
LEFT_OUT = frozenset({DOMAIN, "template", "group", "demo", "kitchen_sink", "homeassistant"})
KINDS_LEFT_OUT = frozenset({"helper", "entity", "system", "virtual"})
ASK = aiohttp.ClientTimeout(total=5)


def _repository(value: Any) -> str | None:
    """`owner/repository`, or None for anything that is none."""
    owner, _, repo = value.partition("/") if isinstance(value, str) else ("", "", "")
    return value if _OWNER.match(owner) and _REPO.match(repo) and repo not in (".", "..") else None


def repository_of(address: Any) -> str | None:
    """`owner/repository` of an address that is exactly a repository's on github.com, or a path in it."""
    if not isinstance(address, str):
        return None
    try:
        url = urlsplit(address)
    except ValueError:
        return None
    parts = url.path.split("/")
    if url.scheme != "https" or url.netloc.lower() != "github.com" or len(parts) < 3:
        return None
    return _repository(f"{parts[1]}/{parts[2].removesuffix('.git')}")


def clean(raw: Any, most: int = MOST) -> list[dict[str, Any]]:
    """The entries of a `works_with` list that hold, in their own fields only: what is sent, and what a store's answer
    may show (a link is built from the parts, never taken from an answer)."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for e in raw if isinstance(raw, list) else []:
        if len(out) >= most:
            break
        domain, name = (e.get("domain"), e.get("name")) if isinstance(e, dict) else (None, None)
        if not isinstance(domain, str) or not _DOMAIN.match(domain) or domain in seen or not isinstance(name, str):
            continue
        name = "".join(c for c in name if c.isprintable()).strip()[:80]
        entry: dict[str, Any] = {"domain": domain, "name": name or domain, "custom": e.get("custom") is True}
        if entry["custom"] and (repo := _repository(e.get("repository"))):
            entry["repository"] = repo
        seen.add(domain)
        out.append(entry)
    return out


def _counts(integration: Integration) -> bool:
    if integration.domain in LEFT_OUT or integration.integration_type in KINDS_LEFT_OUT:
        return False
    # A built-in one without a config flow has no dialog to add it with.
    return bool(integration.config_flow) or not integration.is_built_in


async def _public(hass: HomeAssistant, repo: str) -> bool:
    """Whether anyone may open the repository: asked of GitHub without credentials, naming only the repository."""
    try:
        async with async_get_clientsession(hass).get(
            f"https://github.com/{repo}", timeout=ASK, allow_redirects=False
        ) as answer:
            return answer.status == 200
    except (aiohttp.ClientError, TimeoutError):
        return False


def platforms_of(hass: HomeAssistant, entity_ids: Iterable[str]) -> set[str]:
    """The integrations these entities come from."""
    registry = er.async_get(hass)
    return {e.platform for i in entity_ids if (e := registry.async_get(i)) is not None}


async def async_works_with(hass: HomeAssistant, platforms: Iterable[str], most: int = MOST) -> list[dict[str, Any]]:
    """These integrations as a design lists them, by name; a custom one's repository only when it is public."""
    found: list[dict[str, Any]] = []
    asked: list[tuple[dict[str, Any], str]] = []
    for platform in sorted(set(platforms)):
        try:
            integration = await async_get_integration(hass, platform)
        except IntegrationNotFound:
            continue
        if not _counts(integration):
            continue
        entry: dict[str, Any] = {
            "domain": integration.domain,
            "name": integration.name,
            "custom": not integration.is_built_in,
        }
        found.append(entry)
        repo = repository_of(integration.documentation) or repository_of(integration.issue_tracker)
        if entry["custom"] and repo and most == MOST:
            asked.append((entry, repo))
    for (entry, repo), public in zip(asked, await asyncio.gather(*(_public(hass, r) for _, r in asked)), strict=True):
        if public:
            entry["repository"] = repo
    return clean(sorted(found, key=lambda e: e["name"].casefold()), most)


def shown(hass: HomeAssistant, raw: Any) -> list[dict[str, Any]]:
    """A store's list as a design's page shows it: each entry with whether this home has it already."""
    entities = {e.platform for e in er.async_get(hass).entities.values()}

    def here(domain: str) -> bool:
        if hass.config_entries.async_entries(domain) or domain in entities:
            return True
        # one the person deleted stays loaded until the next restart; one that is only ever set up in YAML has no entry
        return domain in hass.config.components and not async_get_loaded_integration(hass, domain).config_flow

    return [{**e, "here": here(e["domain"])} for e in clean(raw)]


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/store/works_with",
        vol.Exclusive("source", "what"): dict,
        vol.Exclusive("domains", "what"): vol.All([vol.Match(_DOMAIN)], vol.Length(max=MOST)),
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_works_with(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The integrations a design works with (or the ones the person adds, by `domains`), for the open Share sheet: it
    asks GitHub, so it is its own call. With neither, all of this home's a person could add, and nobody is asked."""
    from .share_source import SOURCE, async_source, used  # it imports store.py, which imports this
    from .store import StoreError

    try:
        platforms: Iterable[str] = msg.get("domains") or ()
        if "source" not in msg and "domains" not in msg:
            here = {e.platform for e in er.async_get(hass).entities.values()}
            connection.send_result(msg["id"], {"works_with": await async_works_with(hass, here, OFFERED)})
            return
        if "source" in msg:
            platforms = platforms_of(hass, used(hass, await async_source(hass, SOURCE(msg["source"]))))
        connection.send_result(msg["id"], {"works_with": await async_works_with(hass, platforms)})
    except vol.Invalid as err:
        connection.send_error(msg["id"], "invalid_format", str(err))
    except StoreError as err:
        connection.send_error(msg["id"], err.code, err.code)


def async_setup(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_works_with)
