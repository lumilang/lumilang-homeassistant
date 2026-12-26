"""Displays → Diagnostics: brokers, panels, and whether the broker hands HA its own dn/ back (an ACL without read)."""

from __future__ import annotations

from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import async_fire_mqtt_message

from custom_components.lumilang import checks
from custom_components.lumilang.const import DN_DOC, DOMAIN


@pytest.fixture(autouse=True)
def quick_probe(monkeypatch):
    monkeypatch.setattr(checks, "DN_PROBE", 0.2)


async def _run(hass, hass_ws_client, token=None) -> dict:
    client = await hass_ws_client(hass, token) if token else await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/diagnostics"})
    return await client.receive_json()


async def test_a_panel_with_no_screen_has_nothing_to_probe(hass, mqtt_mock, panel_entry, hass_ws_client):
    assert await async_setup_component(hass, DOMAIN, {})
    result = (await _run(hass, hass_ws_client))["result"]
    assert result["integration"]["version"]
    assert result["brokers"] == [{"kind": "ha", "state": "connected"}]
    assert [(p["panel_id"], p["screen"], p["dn"]) for p in result["panels"]] == [("disp-b2", False, None)]


async def test_dn_the_broker_does_not_hand_back_is_unreadable(hass, mqtt_mock, panel_entry, hass_ws_client):
    hass.states.async_set("light.kitchen", "on")
    await panel_entry.runtime_data.async_show_spec({"tiles": ["light.kitchen"]})
    hass.data[checks.wslink.WSLINK].link.retained.clear()  # the broker lost what it was holding for the panel
    result = (await _run(hass, hass_ws_client))["result"]
    assert result["panels"][0]["dn"] == "unreadable"


async def test_dn_handed_back_is_ok(hass, mqtt_mock, panel_entry, hass_ws_client, monkeypatch):
    monkeypatch.setattr(checks, "DN_PROBE", 10.0)  # arrives at once; a slow runner must not outrun the window
    hass.states.async_set("light.kitchen", "on")
    panel = panel_entry.runtime_data
    await panel.async_show_spec({"tiles": ["light.kitchen"]})
    doc = panel.sent[DN_DOC]
    subscribe = panel.transport.async_subscribe

    async def answered(topic, *rest, **kw):
        unsubscribe = await subscribe(topic, *rest, **kw)
        # The broker hands a retained message back on the subscribe, however late a loaded runner makes it.
        if topic == panel.topic(DN_DOC):
            hass.loop.call_soon(lambda: async_fire_mqtt_message(hass, topic, doc, retain=True))
        return unsubscribe

    monkeypatch.setattr(panel.transport, "async_subscribe", answered)
    result = (await _run(hass, hass_ws_client))["result"]
    assert result["panels"][0]["dn"] == "ok" and result["panels"][0]["screen"] is True


async def test_diagnostics_are_for_admins(hass, mqtt_mock, panel_entry, hass_ws_client, hass_read_only_access_token):
    assert (await _run(hass, hass_ws_client, hass_read_only_access_token))["error"]["code"] == "unauthorized"


async def test_the_built_in_broker_needs_no_mqtt_integration(hass, broker, hass_ws_client):
    result = (await _run(hass, hass_ws_client))["result"]
    assert result["brokers"] == [] and result["wslink"]["ws"] == "on"


async def test_a_missing_mqtt_integration_is_no_missing_broker(hass, hass_ws_client, monkeypatch):
    """@req HA-105"""
    assert await async_setup_component(hass, DOMAIN, {})
    monkeypatch.setattr(checks.wslink, "status", lambda _hass: {"ws": "off", "reason": "test"})
    result = (await _run(hass, hass_ws_client))["result"]
    assert result["brokers"] == [] and result["wslink"]["ws"] == "off"  # nothing a person has to set up
