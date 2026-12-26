"""PROV-2: what Home Assistant announces for panels to dial, and what it says when it can announce nothing. Over HTTPS:
tests/test_https.py."""

from __future__ import annotations

import base64
import json
from unittest.mock import patch

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.lumilang import discovery_lan, wslink
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.install import INSTALLS

from .wslink_wire import until


def announced(records: list) -> dict[str, str]:
    """The TXT keys of the newest announcement, as text."""
    return {key.decode(): value.decode() for key, value in records[-1][1].properties.items()}


def dialled(made: dict) -> str:
    """The address an install link hands the device that opens it."""
    token = json.loads(base64.urlsafe_b64decode(made["url"].split("#t=", 1)[1] + "=="))
    return token["mqtt"]["uri"]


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
    assert not raised(hass, discovery_lan.NO_ADDRESS)
    assert await wslink.async_ws_uri(hass) == f"ws://127.0.0.1:{hass.config.api.port}{wslink.PATH}"


async def test_a_proxy_that_does_not_answer_leaves_the_plain_address(hass, join, zeroconf_records):
    await hass.config.async_update(internal_url="https://127.0.0.1:1")
    await join.async_announce()
    assert zeroconf_records[-1][1].parsed_addresses() == ["127.0.0.1"]
    assert zeroconf_records[-1][1].port == hass.config.api.port and "tls" not in announced(zeroconf_records)
    assert not raised(hass, discovery_lan.NO_ADDRESS)


async def test_without_a_home_network_address_the_person_is_told(hass, join, zeroconf_records, monkeypatch):
    async def none(_hass) -> list[str]:
        return []

    monkeypatch.setattr(wslink, "async_lan_addresses", none)
    await join.async_announce()
    assert raised(hass, discovery_lan.NO_ADDRESS)
    assert zeroconf_records[-1][0] == "unregister"


async def test_a_device_that_speaks_no_websocket_is_told_so_and_gets_no_link(hass, link):
    """Its link would have to name another server, whose login reaches everything there."""
    installs = hass.data[INSTALLS]
    with patch.object(wslink, "async_lan_addresses", return_value=["192.168.1.10"]):
        with pytest.raises(HomeAssistantError) as refused:
            await installs.async_link(name="Phone", speaks=["mqtt"])
        assert refused.value.translation_key == "install_needs_websocket" and not installs.reserved
        assert dialled(await installs.async_link(name="Hall", speaks=["ws", "mqtt"])).startswith("ws://")
