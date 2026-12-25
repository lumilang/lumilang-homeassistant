"""Displays → Diagnostics: what the integration can check about itself, its brokers and each panel, in one answer."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components import mqtt, websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
import voluptuous as vol

from . import fingerprint, wslink
from .const import CONF_PANEL_ID, CONF_TRANSPORT, DN_DOC, DOMAIN, TRANSPORT_HA, TRANSPORT_VIRTUAL
from .frontend import ABOUT
from .websocket import _loaded, found, panels

DN_PROBE = 2.0  # s for the broker to hand back HA's own retained dn/lumilang/doc


async def probe_dn(panel: Any) -> str | None:
    """Whether the broker serves HA's own retained document back: ok, unreadable, or None when HA sent none."""
    if panel.config_entry.data.get(CONF_TRANSPORT) == TRANSPORT_VIRTUAL or not (sent := panel.sent.get(DN_DOC)):
        return None
    got = asyncio.Event()

    @callback
    def heard(_topic: str, payload: str, _retain: bool) -> None:
        if payload == sent:
            got.set()

    try:
        unsub = await panel.transport.async_subscribe(panel.topic(DN_DOC), heard)
    except HomeAssistantError:
        return "unreadable"
    try:
        async with asyncio.timeout(DN_PROBE):
            await got.wait()
    except TimeoutError:
        return "unreadable"
    finally:
        unsub()
    return "ok"


def _needs_ha_mqtt(hass: HomeAssistant) -> bool:
    """Whether a missing MQTT integration matters: a panel on it, or no built-in broker to stand in for it."""
    on_ha = any(
        CONF_PANEL_ID in e.data and e.data.get(CONF_TRANSPORT, TRANSPORT_HA) == TRANSPORT_HA
        for e in hass.config_entries.async_entries(DOMAIN)
    )
    return on_ha or wslink.status(hass)["ws"] != "on"


def _brokers(hass: HomeAssistant) -> list[dict[str, Any]]:
    out = []
    if entries := hass.config_entries.async_entries("mqtt"):
        loaded = entries[0].state is ConfigEntryState.LOADED
        out.append({"kind": "ha", "state": "connected" if loaded and mqtt.is_connected(hass) else "down"})
    elif _needs_ha_mqtt(hass):
        out.append({"kind": "ha", "state": "missing"})
    for key, transport in hass.data.get(DOMAIN, {}).get("fleet", {}).items():
        out.append(
            {"kind": "fleet", "broker": key.split("@", 1)[-1], "state": "connected" if transport.connected else "down"}
        )
    return out


async def async_run(hass: HomeAssistant) -> dict[str, Any]:
    """Every check, for the page and its download; nothing secret (no broker logins, no camera links)."""
    loaded = {p.panel_id: p for p in _loaded(hass)}
    listed = panels(hass)
    dn = await asyncio.gather(*(probe_dn(loaded[p["panel_id"]]) for p in listed))
    rows = []
    for p, readable in zip(listed, dn, strict=True):
        panel = loaded[p["panel_id"]]
        report = panel.data.report or {}
        rows.append(
            {
                **{k: p.get(k) for k in ("panel_id", "name", "status", "since", "last_seen", "board", "fw", "virtual")},
                "screen": loaded[p["panel_id"]].screen is not None,
                "render": report.get("t"),
                "refused": report.get("why") if report.get("t") == "refused" else None,
                "dn": readable,
            }
        )
    seen = found(hass)
    return {
        "integration": hass.data.get(ABOUT),
        "brokers": _brokers(hass),
        "wslink": wslink.status(hass),
        "panels": rows,
        "found": seen["found"],
        "listening_since": seen["listening_since"],
        "setup_data": hass.data[fingerprint.SETUP_DATA].status() if fingerprint.SETUP_DATA in hass.data else None,
        "issues": sorted(i for d, i in ir.async_get(hass).issues if d == DOMAIN),
        "entries_not_loaded": [
            {"title": e.title, "state": e.state.value, "reason": e.reason}
            for e in hass.config_entries.async_entries(DOMAIN)
            if e.state not in (ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED)
        ],
    }


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/diagnostics"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_diagnostics(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    connection.send_result(msg["id"], await async_run(hass))


@callback
def async_setup(hass: HomeAssistant) -> None:
    websocket_api.async_register_command(hass, ws_diagnostics)
