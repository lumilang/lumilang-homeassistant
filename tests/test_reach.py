"""What Displays says when no panel shows up: the address to type there, and why none finds it.  @req HA-291"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from custom_components.lumilang import discovery_lan, endpoints, wslink
from custom_components.lumilang.const import DOMAIN

from .test_lan_join import guest  # noqa: F401  (the fixture brings the broker and the LAN join up)
from .wslink_wire import until

HOME = "192.168.1.20"


@pytest.fixture
async def join(hass, broker, zeroconf_records):
    join = hass.data[discovery_lan.LAN]
    await until(lambda: join.announced)
    join.own = endpoints.Endpoint(HOME, 8123)
    with (
        patch.object(discovery_lan.LanJoin, "async_others", AsyncMock(return_value=[])),
        patch.object(wslink, "async_lan_addresses", AsyncMock(return_value=[HOME])),
    ):
        yield join


async def _asked(hass, opened: str, headers: dict | None = None, ssl: bool = False) -> dict:
    hass.config.api = SimpleNamespace(port=8123, use_ssl=ssl)
    token = discovery_lan.current_request.set(SimpleNamespace(headers=headers or {}))
    try:
        return await discovery_lan.async_reach(hass, opened)
    finally:
        discovery_lan.current_request.reset(token)


@pytest.mark.parametrize(
    ("own", "typed"),
    [
        (endpoints.Endpoint(HOME, 8123), HOME),
        (endpoints.Endpoint(HOME, 80), f"{HOME}:80"),
        (endpoints.Endpoint(HOME, 8123, "pin:00"), f"https://{HOME}:8123"),
        (endpoints.Endpoint(HOME, 443, "name:home.example"), f"https://{HOME}"),
    ],
)
async def test_the_address_is_the_one_home_assistant_answers_panels_at(hass, join, own, typed):
    join.own = own
    assert await _asked(hass, f"http://{HOME}:8123") == {"address": typed, "problem": None, "others": []}


async def test_an_address_home_assistant_does_not_have_leads_through_a_forwarded_port(hass, join):
    join.own = endpoints.Endpoint("172.17.0.2", 8123)
    wslink.async_lan_addresses.return_value = ["172.17.0.2"]
    said = await _asked(hass, f"http://{HOME}:8124")
    assert said == {"address": f"{HOME}:8124", "problem": "forwarded", "others": []}


@pytest.mark.parametrize(
    ("opened", "headers"),
    [
        ("http://homeassistant.local:8123", {}),  # a name: whose it is cannot be told
        ("https://192.168.1.9", {}),  # HTTPS this server does not speak: a proxy's
        ("http://192.168.1.9", {"X-Forwarded-For": "192.168.1.50"}),
        ("http://8.8.8.8:8123", {}),
        ("http://127.0.0.1:8123", {}),
        ("http://[fd00::1]:8123", {}),
        ("http://192.168.1.9:99999", {}),
        ("", {}),
    ],
)
async def test_nothing_is_claimed_that_cannot_be_told(hass, join, opened, headers):
    assert await _asked(hass, opened, headers) == {"address": HOME, "problem": None, "others": []}


async def test_no_address_no_announcement_and_no_broker_are_said(hass, join):
    await join.async_withdraw()
    assert await _asked(hass, "") == {"address": HOME, "problem": "silent", "others": []}
    join.own = None
    assert await _asked(hass, "") == {"address": None, "problem": "no_address", "others": []}
    del hass.data[discovery_lan.LAN]
    assert await _asked(hass, "") == {"address": None, "problem": "off", "others": []}


async def test_the_page_asks_over_the_websocket(hass, join, hass_ws_client):
    join.async_others.return_value = ["Holiday home"]
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/reach", "opened": "http://homeassistant.local:8123"})
    said = (await client.receive_json())["result"]
    assert said == {"address": HOME, "problem": None, "others": ["Holiday home"]}


async def test_the_others_are_the_ones_announced_here_but_not_this_one(hass, broker, zeroconf_records, monkeypatch):
    join = hass.data[discovery_lan.LAN]
    await until(lambda: join.announced)
    known = {"a": {"id": join.server_id, "name": "Home"}, "b": {"id": "other", "name": "Holiday home"}, "c": None}
    known |= {f"x{n}": {"id": f"x{n}", "name": "x" * 60} for n in range(9)}

    class Browser:
        def __init__(self, _zc, _service, handlers) -> None:
            for name in known:
                handlers[0](zeroconf=None, service_type="", name=name, state_change=None)

        async def async_cancel(self) -> None: ...

    class Info:
        def __init__(self, _service, name) -> None:
            self.decoded_properties = known[name]

        async def async_request(self, _zc, _timeout) -> bool:
            return self.decoded_properties is not None

    monkeypatch.setattr(discovery_lan, "OTHERS_WITHIN", 0)
    monkeypatch.setattr("zeroconf.asyncio.AsyncServiceBrowser", Browser)
    monkeypatch.setattr("zeroconf.asyncio.AsyncServiceInfo", Info)
    monkeypatch.setattr(
        "homeassistant.components.zeroconf.async_get_async_instance",
        AsyncMock(return_value=SimpleNamespace(zeroconf=0)),
    )
    assert await join.async_others() == ["Holiday home", "x" * 40]
