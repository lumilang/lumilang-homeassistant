"""HA-62: what HA last told each panel (retained dn/) survives a restart; WsTransport is HA's side of the link."""

from __future__ import annotations

from custom_components.lumilang import wslink
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.transport import WsTransport
from custom_components.lumilang.wslink import WSLINK

from .wslink_wire import PID, Panel, until

DOC = f"disp/{PID}/dn/lumilang/doc"
KEY = f"{DOMAIN}.wslink_retained"


async def restart(hass, state):
    """Stop the link and start a new one on the same storage, as a Home Assistant restart does."""
    await state.link.async_stop()
    await state.link.async_start()  # a new broker in the same Link, which the route holds
    return WsTransport(state.link)


async def test_a_retained_dn_message_is_kept_across_a_restart_and_reaches_the_panel_that_connects(
    hass, hass_storage, link
):
    await WsTransport(link.link).async_publish(DOC, '{"doc":1}', retain=True)
    transport = await restart(hass, hass.data[WSLINK])
    heard = []
    await transport.async_subscribe(f"disp/{PID}/dn/#", lambda t, p, r: heard.append((t, p, r)))
    assert heard == [(DOC, '{"doc":1}', True)]
    panel = await Panel("127.0.0.1", link.client.server.port, PID, link.secret).start(hass)
    panel.client.subscribe(f"disp/{PID}/dn/#", 1)
    await until(lambda: panel.messages)
    assert panel.messages == [(DOC, b'{"doc":1}', True)]
    await panel.stop(hass)


async def test_an_empty_retained_message_clears_it_for_good(hass, hass_storage, link):
    transport = WsTransport(link.link)
    await transport.async_publish(DOC, "x", retain=True)
    await transport.async_publish(DOC, "", retain=True)
    transport = await restart(hass, hass.data[WSLINK])
    heard = []
    await transport.async_subscribe("disp/#", lambda t, p, r: heard.append(t))
    assert heard == []


async def test_only_dn_is_written_down_and_only_what_is_retained(hass, hass_storage, link):
    transport = WsTransport(link.link)
    await transport.async_publish(DOC, "kept", retain=True)
    await transport.async_publish(f"disp/{PID}/dn/lumilang/patch", "live only")
    panel = await Panel("127.0.0.1", link.client.server.port, PID, link.secret, will=f"disp/{PID}/up/status").start(
        hass
    )
    await panel.stop(hass, clean=False)
    await until(lambda: PID not in link.link.live)
    await wslink.async_stop(hass)
    assert hass_storage[KEY]["data"] == {"dn": {DOC: "kept"}}
