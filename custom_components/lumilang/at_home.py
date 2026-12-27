"""Whether an address, or everything a name leads to, is in the home.  @req HA-103

Asked before a tap may answer what opens the home: an answer that reached Home Assistant from outside answers nothing.
What cannot be told (a name nobody resolves, a tailnet, Home Assistant Cloud) counts as outside."""

from __future__ import annotations

import asyncio
import ipaddress
import socket

from homeassistant.components.http import current_request
from homeassistant.core import HomeAssistant
from homeassistant.helpers.network import is_cloud_connection

from .relay import TAILNET_NETS

WITHIN = 3.0  # s a name server may take


def address_in_home(address: str | None) -> bool:
    """This machine, its own link or a private network of the home's; never a tailnet, which reaches anywhere."""
    try:
        ip = ipaddress.ip_address((address or "").partition("%")[0])
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    if any(ip in net for net in TAILNET_NETS if net.version == ip.version):
        return False
    return ip.is_loopback or ip.is_private or ip.is_link_local


async def _addresses(hass: HomeAssistant, host: str) -> list[str]:
    found = await hass.loop.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return [str(entry[4][0]) for entry in found]


async def async_host_in_home(hass: HomeAssistant, host: str | None) -> bool:
    """Whether every address behind `host` (a broker's) is in the home."""
    if not host:
        return False
    try:
        async with asyncio.timeout(WITHIN):
            found = await _addresses(hass, host)
    except (OSError, TimeoutError, UnicodeError):
        return False
    return bool(found) and all(map(address_in_home, found))


def request_in_home(hass: HomeAssistant) -> bool:
    """Whether the request being answered now came from the home, and not through Home Assistant Cloud."""
    request = current_request.get()
    return request is not None and address_in_home(request.remote) and not is_cloud_connection(hass)
