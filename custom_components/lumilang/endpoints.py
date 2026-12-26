"""Where a panel dials this Home Assistant, and how it checks the certificate there (SEC-37).

Home Assistant answers plain HTTP or HTTPS on its own port; a proxy in the home may answer HTTPS beside a plain port.
A certificate a public authority vouches for is checked by its name, so its renewal changes nothing; any other is
pinned by its SHA-256. The panel hears which through its pairing, never from the network alone.
"""  # @req SEC-37 @req PROV-2

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass
import hashlib
import ipaddress
import logging
import re
import socket
import ssl
from urllib.parse import urlsplit

import aiohttp
import certifi
from homeassistant.core import HomeAssistant
from homeassistant.util.hass_dict import HassKey
from homeassistant.util.ssl import get_default_no_verify_context

from . import relay, wslink

_LOGGER = logging.getLogger(__name__)
WITHIN = 5.0  # s for the look at one HTTPS address
HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,61}[A-Za-z0-9])?")  # a name or an IPv4 address the panel can hold
PORT_HTTPS = 443
AUTHORITIES: HassKey[ssl.SSLContext] = HassKey("lumilang_public_authorities")


@dataclass(frozen=True)
class Endpoint:
    """One address of this server's route. `tls` is empty for plain HTTP, else how the certificate there is checked:
    `name:<host name>` against the public authorities, or `pin:<SHA-256 of the certificate>`."""

    host: str
    port: int
    tls: str = ""

    @property
    def address(self) -> str:
        return f"{self.host}:{self.port}"

    @property
    def uri(self) -> str:
        return f"{'wss' if self.tls else 'ws'}://{self.address}{wslink.PATH}"


def split_address(text: str) -> tuple[str, int] | None:
    """`host[:port]` as a Host header carries it, or None when it is no address a panel could have dialed."""
    host, _, port = text.partition(":")
    if HOST.fullmatch(host) is None or (port and not (port.isdecimal() and 0 < int(port) < 65536)):
        return None
    return host.lower(), int(port or PORT_HTTPS)


async def _at_home(hass: HomeAssistant, host: str, port: int) -> bool:
    """Whether every address behind the name is one of the home network: no panel is sent out of it by itself."""
    try:
        found = await hass.loop.getaddrinfo(host, port, type=socket.SOCK_STREAM, family=socket.AF_INET)
    except OSError:
        return False
    return bool(found) and all(_home_address(entry[4][0]) for entry in found)


def _home_address(address: str | int) -> bool:
    ip = ipaddress.ip_address(address)
    return ip.is_private and not ip.is_link_local and not any(ip in net for net in relay.TAILNET_NETS)


async def _certificate(host: str, port: int, name: str, context: ssl.SSLContext) -> bytes | None:
    """The certificate served there under `context`; None when it does not pass it or nothing answers."""
    writer = None
    try:
        async with asyncio.timeout(WITHIN):
            _reader, writer = await asyncio.open_connection(
                host, port, ssl=context, server_hostname=name, family=socket.AF_INET
            )
            tls = writer.get_extra_info("ssl_object")
            return tls.getpeercert(binary_form=True) if tls is not None else None
    except (OSError, TimeoutError, ValueError, ssl.CertificateError):
        return None
    finally:
        if writer is not None:
            writer.close()
            with contextlib.suppress(OSError, ssl.SSLError, TimeoutError):
                async with asyncio.timeout(1):
                    await writer.wait_closed()


async def _authorities(hass: HomeAssistant) -> ssl.SSLContext:
    """The public authorities alone: one a person added to this machine is unknown to a panel."""
    if (context := hass.data.get(AUTHORITIES)) is None:
        context = await hass.async_add_executor_job(lambda: ssl.create_default_context(cafile=certifi.where()))
        hass.data[AUTHORITIES] = context
    return context


async def async_tls(hass: HomeAssistant, host: str, port: int, names: list[str]) -> str:
    """How a panel checks the certificate at this address: the first of `names` it is publicly valid for, else its pin;
    empty when no TLS answers there."""
    for name in names:
        if await _certificate(host, port, name, await _authorities(hass)) is not None:
            return f"name:{name}"
    served = await _certificate(host, port, names[0] if names else host, get_default_no_verify_context())
    return f"pin:{hashlib.sha256(served).hexdigest()}" if served else ""


async def _answers_here(host: str, port: int, server_id: str) -> bool:
    """Whether the panels' route at this address is this server's own, WebSocket upgrade included."""
    timeout = aiohttp.ClientTimeout(total=WITHIN)
    try:
        async with (
            aiohttp.ClientSession(timeout=timeout, connector=aiohttp.TCPConnector(family=socket.AF_INET)) as session,
            session.ws_connect(
                f"wss://{host}:{port}{wslink.PATH}",
                protocols=(wslink.SUBPROTOCOL,),
                ssl=get_default_no_verify_context(),
            ) as ws,
        ):
            return ws._response.headers.get(wslink.SERVER_HEADER) == server_id
    except (aiohttp.ClientError, TimeoutError, OSError, ValueError):
        return False


def _configured(hass: HomeAssistant) -> list[tuple[str, int]]:
    """The HTTPS addresses of Home Assistant's own network settings, the home one first."""
    out = []
    for url in (hass.config.internal_url, hass.config.external_url):
        parts = urlsplit(url or "")
        with contextlib.suppress(ValueError):
            if parts.scheme == "https" and parts.hostname:
                out.append((parts.hostname, parts.port or PORT_HTTPS))
    return out


async def async_own(hass: HomeAssistant) -> Endpoint | None:
    """Home Assistant's own port at the address it routes by; None when nothing on the home network could dial it."""
    api = hass.config.api
    addresses = [] if api is None else await wslink.async_lan_addresses(hass)
    if api is None or not addresses:
        return None
    if not api.use_ssl:
        return Endpoint(addresses[0], api.port)
    tls = await async_tls(hass, addresses[0], api.port, list(dict.fromkeys(host for host, _port in _configured(hass))))
    return Endpoint(addresses[0], api.port, tls) if tls else None


async def async_beside(hass: HomeAssistant, server_id: str) -> Endpoint | None:
    """The HTTPS address in the home that leads to this plain Home Assistant, a proxy's; None when there is none."""
    for host, port in _configured(hass):
        if await _at_home(hass, host, port) and (found := await async_reached(hass, server_id, host, port)) is not None:
            return found
    return None


async def async_reached(hass: HomeAssistant, server_id: str, host: str, port: int) -> Endpoint | None:
    """This address as an endpoint once it is shown to lead to this server over TLS."""
    if HOST.fullmatch(host) is None or not await _answers_here(host, port, server_id):
        return None
    tls = await async_tls(hass, host, port, [] if _is_address(host) else [host])
    return Endpoint(host, port, tls) if tls else None


def _is_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
    except ValueError:
        return False
    return True
