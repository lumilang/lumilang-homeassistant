"""HA-105, PROV-2: what Home Assistant announces for panels to dial, and what it says when it can announce nothing.

A panel speaks a plain WebSocket and holds no certificate store, so a TLS endpoint is useless to it and none is
offered: where Home Assistant itself answers only over HTTPS, the person is told instead of a panel searching for
ever. Behind a reverse proxy Home Assistant still answers over HTTP inside the home network, which is what a panel
dials, so that installation announces as before.
"""

from __future__ import annotations

from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.lumilang import discovery_lan, wslink
from custom_components.lumilang.const import DOMAIN

from .wslink_wire import until


def announced(records: list) -> dict[str, str]:
    """The TXT keys of the newest announcement, as text."""
    return {key.decode(): value.decode() for key, value in records[-1][1].properties.items()}


def raised(hass, key: str) -> bool:
    return ir.async_get(hass).async_get_issue(DOMAIN, key) is not None


@pytest.fixture
async def join(hass, broker, zeroconf_records):
    await until(lambda: zeroconf_records)
    return hass.data[discovery_lan.LAN]


async def test_over_plain_http_a_panel_is_told_the_address_and_nothing_is_wrong(hass, join, zeroconf_records):
    assert announced(zeroconf_records)["tr"] == "ws"
    assert announced(zeroconf_records)["path"] == wslink.PATH
    assert zeroconf_records[-1][1].port == hass.config.api.port
    assert not raised(hass, discovery_lan.HTTPS_ONLY) and not raised(hass, discovery_lan.NO_ADDRESS)
    assert await wslink.async_ws_uri(hass) == f"ws://127.0.0.1:{hass.config.api.port}{wslink.PATH}"


async def test_home_assistant_serving_https_itself_announces_nothing_and_says_so(hass, join, zeroconf_records):
    hass.config.api.use_ssl = True
    await join.async_announce()
    assert zeroconf_records[-1][0] == "unregister" and join._info is None
    assert raised(hass, discovery_lan.HTTPS_ONLY) and not raised(hass, discovery_lan.NO_ADDRESS)
    assert await wslink.async_ws_uri(hass) is None  # no install link hands out an address a panel cannot use

    hass.config.api.use_ssl = False  # the certificate moves to a proxy
    await join.async_announce()
    assert zeroconf_records[-1][0] == "register" and not raised(hass, discovery_lan.HTTPS_ONLY)


async def test_behind_a_reverse_proxy_the_record_names_the_address_a_panel_dials(hass, join, zeroconf_records):
    """Home Assistant answers over HTTP inside the network; the proxy holds the certificate for everyone else."""
    await hass.config.async_update(external_url="https://home.example.org", internal_url="https://ha.example.org")
    await join.async_announce()
    assert zeroconf_records[-1][1].parsed_addresses() == ["127.0.0.1"]
    assert zeroconf_records[-1][1].port == hass.config.api.port
    assert not raised(hass, discovery_lan.HTTPS_ONLY) and not raised(hass, discovery_lan.NO_ADDRESS)


async def test_without_a_home_network_address_the_person_is_told(hass, join, zeroconf_records, monkeypatch):
    async def none(_hass) -> list[str]:
        return []

    monkeypatch.setattr(wslink, "async_lan_addresses", none)
    await join.async_announce()
    assert raised(hass, discovery_lan.NO_ADDRESS) and not raised(hass, discovery_lan.HTTPS_ONLY)
    assert zeroconf_records[-1][0] == "unregister"
