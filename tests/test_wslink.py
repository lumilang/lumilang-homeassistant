"""The WebSocket link (HA-62): a panel's MQTT over a WebSocket on HA's port; login, topic space, one socket per id."""

from __future__ import annotations

import json
import logging

from homeassistant.helpers import issue_registry as ir
import pytest

from custom_components.lumilang import checks, wslink, wslink_broker
from custom_components.lumilang.const import DOMAIN
from custom_components.lumilang.wslink import PATH

from .wslink_wire import (
    CONNACK_OK,
    CONNACK_REFUSED,
    DISCONNECT,
    PID,
    Panel,
    closed,
    connect,
    login,
    publish,
    subscribe,
    until,
    ws,
)


async def test_a_paho_panel_signs_in_reads_its_retained_dn_and_publishes_up(hass, link):
    await link.link.async_publish(f"disp/{PID}/dn/lumilang/doc", b'{"doc":1}', True, 1)
    link.heard.clear()
    port = link.client.server.port
    panel = await Panel("127.0.0.1", port, PID, link.secret).start(hass)
    assert panel.refused is None
    panel.client.subscribe(f"disp/{PID}/dn/#", 1)
    panel.client.publish(f"disp/{PID}/up/status", b"online", qos=1)
    await until(lambda: panel.messages and link.heard)
    assert panel.messages == [(f"disp/{PID}/dn/lumilang/doc", b'{"doc":1}', True)]
    assert link.heard == [(f"disp/{PID}/up/status", b"online", False)]
    await panel.stop(hass)


async def test_the_subprotocol_is_mqtt(hass, link):
    sock, ack = await login(link)
    assert sock.protocol == "mqtt" and ack == CONNACK_OK
    await sock.close()


async def test_a_wrong_secret_an_unknown_id_and_a_foreign_username_are_refused_alike(hass, link):
    for pid, user, secret in (
        (PID, PID, "nope"),
        ("dfp_ffffffffffffffff", "dfp_ffffffffffffffff", link.secret),
        (PID, "someone", link.secret),
    ):
        sock = await ws(link)
        await sock.send_bytes(connect(pid, user, secret))
        assert (await sock.receive()).data == CONNACK_REFUSED
        assert (await sock.receive()).type.name in ("CLOSE", "CLOSED")
    assert link.link.live == {}


async def test_no_subprotocol_is_closed_unanswered(hass, link):
    sock = await link.client.ws_connect(PATH)
    await sock.send_bytes(connect(PID, PID, link.secret))
    assert (await sock.receive()).type.name in ("CLOSE", "CLOSED")


@pytest.mark.parametrize("clean", [True, False], ids=["clean session", "kept session"])
async def test_a_second_login_with_a_live_id_replaces_the_first(hass, link, clean):
    first, ack = await login(link, clean=clean)
    assert ack[3] == 0  # accepted (byte 2 is session-present)
    second, ack = await login(link, clean=clean)
    assert ack[3] == 0
    await closed(first)
    await second.send_bytes(publish(f"disp/{PID}/up/status", b"two"))
    await until(lambda: link.heard)
    assert list(link.link.live) == [PID] and not second.closed


async def test_a_wrong_secret_with_a_live_id_leaves_the_live_panel_alone(hass, link):
    live, _ = await login(link)
    _, ack = await login(link, secret="nope")
    assert ack == CONNACK_REFUSED
    await live.send_bytes(publish(f"disp/{PID}/up/status", b"still here"))
    await until(lambda: link.heard)
    assert not live.closed


@pytest.mark.parametrize("clean", [True, False], ids=["disconnect", "abrupt close"])
async def test_the_will_is_published_only_when_the_socket_goes_without_a_disconnect(hass, link, clean):
    panel = Panel("127.0.0.1", link.client.server.port, PID, link.secret, will=f"disp/{PID}/up/status")
    await panel.start(hass)
    await panel.stop(hass, clean=clean)
    await until(lambda: PID not in link.link.live)
    assert link.heard == ([] if clean else [(f"disp/{PID}/up/status", b"offline", True)])


async def test_a_will_outside_the_panels_up_is_refused_and_the_log_says_why(hass, link, caplog):
    caplog.set_level(logging.WARNING)
    panel = Panel("127.0.0.1", link.client.server.port, PID, link.secret, will="disp/other/up/status")
    await panel.start(hass)
    assert panel.refused is not None and PID not in link.link.live
    await panel.stop(hass)
    (record,) = [r for r in caplog.records if "refused" in r.getMessage()]
    assert record.levelno == logging.WARNING and "its will is not under disp/<client id>/up/" in record.getMessage()


async def test_a_wrong_secret_leaves_no_warning(hass, link, caplog):
    caplog.set_level(logging.WARNING)
    sock = await ws(link)
    await sock.send_bytes(connect(PID, PID, "nope"))
    assert (await sock.receive()).data == CONNACK_REFUSED
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.parametrize(
    "packet",
    [
        publish("disp/other/up/status", b"x"),
        publish(f"disp/{PID}/dn/lumilang/doc", b"x"),
        subscribe("disp/other/dn/#"),
        subscribe(f"disp/{PID}/up/#"),
        subscribe("#"),
    ],
    ids=["publish foreign up", "publish own dn", "subscribe foreign dn", "subscribe own up", "subscribe all"],
)
async def test_a_topic_outside_the_panels_space_is_refused_and_the_connection_closed(hass, link, packet):
    sock, _ = await login(link)
    await sock.send_bytes(packet)
    await closed(sock)
    assert link.heard == []


async def test_a_secret_is_stored_salted_hashed_and_never_logged(hass, hass_storage, link, caplog):
    caplog.set_level(logging.DEBUG)
    sock, _ = await login(link)
    await sock.send_bytes(DISCONNECT)
    stored = json.dumps(hass_storage[f"{DOMAIN}.wslink"])
    assert link.secret not in stored and PID in stored
    assert link.secret not in caplog.text
    assert link.secret not in json.dumps(checks.wslink.status(hass))
    await link.secrets.async_mint("dfp_aaaaaaaaaaaaaaaa")  # a second panel: its own salt
    salts = {row[0] for row in hass_storage[f"{DOMAIN}.wslink"]["data"].values()}
    assert len(salts) == 2


async def test_a_revoked_panel_loses_its_connection_at_once_and_is_refused_next(hass, link):
    sock, _ = await login(link)
    await wslink.async_revoke(hass, PID)
    await closed(sock)
    assert (await login(link))[1] == CONNACK_REFUSED


async def test_a_removed_panel_still_switched_on_never_shuts_out_its_neighbours(hass, hass_storage, link, caplog):
    """A removed panel keeps retrying its revoked login; behind one address (a NAT, a published port) it must not shut
    the address and lock out every other panel there for ten minutes at a time."""
    other = "dfp_bbbbbbbbbbbbbbbb"
    other_secret = await link.secrets.async_mint(other)
    await wslink.async_revoke(hass, PID)
    for _ in range(wslink_broker.BAD_LOGINS * 2):
        assert (await login(link))[1] == CONNACK_REFUSED
    assert link.link.shut == {}
    assert (await login(link, panel_id=other, secret=other_secret))[1][3] == 0
    assert caplog.text.count("its panel was removed") == 1
    assert hass_storage[f"{DOMAIN}.wslink_removed"]["data"] == [PID]


async def test_a_removed_login_is_remembered_across_a_restart_and_freed_by_a_new_install(hass, hass_storage, link):
    await wslink.async_revoke(hass, PID)
    restarted = wslink.Secrets(hass)
    await restarted.async_load()
    assert restarted.removed(PID)
    await restarted.async_mint(PID)
    assert not restarted.removed(PID) and hass_storage[f"{DOMAIN}.wslink_removed"]["data"] == []


async def test_removed_logins_are_bounded_and_the_oldest_strike_again(hass, link):
    for index in range(wslink.REMOVED_MAX + 1):
        account = f"dfp_{index:016x}"
        await link.secrets.async_mint(account)
        await wslink.async_revoke(hass, account)
    assert not link.secrets.removed(f"dfp_{0:016x}") and link.secrets.removed(f"dfp_{wslink.REMOVED_MAX:016x}")


async def test_the_state_is_on_in_the_health_line(hass, link):
    assert wslink.status(hass) == {"ws": "on", "reason": "", "live": [], "tcp": "off", "tcp_reason": ""}
    assert checks._brokers(hass) is not None
    assert (await checks.async_run(hass))["wslink"]["ws"] == "on"
    assert ir.async_get(hass).async_get_issue(DOMAIN, wslink.WS_UNAVAILABLE) is None
