"""The broker inside Home Assistant (HA-62, HA-63, HA-109): a panel on the home network signs in over the WebSocket
with its account and secret, names its topics by its own id, and stays inside them; every bound holds and no packet
takes Home Assistant down."""

from __future__ import annotations

import asyncio
import base64
import json
import random
import time
from unittest.mock import patch

from aiohttp import TCPConnector
from homeassistant.helpers import issue_registry as ir

from custom_components.lumilang import wslink, wslink_broker
from custom_components.lumilang.const import DOMAIN, TRANSPORT_WS
from custom_components.lumilang.install import INSTALLS, Installs, Reservation, claim_hash
from custom_components.lumilang.wslink import PATH

from .conftest import ANNOUNCE
from .local_broker_fixtures import ACCOUNT
from .wslink_wire import (
    CONNACK_OK,
    CONNACK_REFUSED,
    Panel,
    WireStream,
    connect,
    dial,
    once,
    publish,
    subscribe,
    until,
)

IDENT = "0123456789abcdef0123456789abcdef"  # a panel's own id: what its key's hash names it


def stock_client(
    broker, account: str = ACCOUNT, secret: str | None = None, client_id: str = IDENT, topics: str = ""
) -> Panel:
    """A stock paho client dialling the endpoint, as the firmware's esp-mqtt does."""
    return Panel(
        "127.0.0.1",
        broker.port,
        client_id,
        broker.secret if secret is None else secret,
        account=account,
        topics=topics or client_id,
    )


async def test_a_panel_signs_in_with_its_account_and_lives_under_its_own_id(hass, broker):
    await broker.link.async_publish(f"disp/{IDENT}/dn/lumilang/doc", b'{"doc":1}', True, 1)
    broker.heard.clear()
    panel = await stock_client(broker).start(hass)
    assert panel.refused is None and list(broker.link.live) == [IDENT]
    panel.client.subscribe(f"disp/{IDENT}/dn/#", 1)
    panel.client.publish(f"disp/{IDENT}/up/status", b"online", qos=1, retain=True)
    await until(lambda: panel.messages and broker.heard)
    assert panel.messages == [(f"disp/{IDENT}/dn/lumilang/doc", b'{"doc":1}', True)]
    assert broker.heard == [(f"disp/{IDENT}/up/status", b"online", True)]
    assert broker.secrets.bound(ACCOUNT) == IDENT
    await panel.stop(hass)


async def test_the_account_keeps_the_first_id_it_signed_in_with(hass, broker):
    await (await stock_client(broker).start(hass)).stop(hass)
    other = await stock_client(broker, client_id="ffffffffffffffffffffffffffffffff").start(hass)
    assert other.refused is not None  # the login alone does not open another panel's topics
    await hass.async_add_executor_job(other.client.loop_stop)


async def test_a_wrong_secret_or_an_unknown_account_is_refused(hass, broker):
    for account, secret in ((ACCOUNT, "nope"), ("dfp_ffffffffffffffff", broker.secret), (ACCOUNT, None)):
        assert await once(broker, connect(IDENT, account, secret)) == CONNACK_REFUSED
    assert broker.link.live == {} and broker.secrets.bound(ACCOUNT) is None


async def test_a_panel_that_writes_outside_its_up_is_disconnected(hass, broker):
    hello = connect(IDENT, ACCOUNT, broker.secret)
    out = await once(broker, hello + publish(f"disp/{IDENT}/dn/lumilang/doc", b"x") + publish("disp/x/up/a", b"x"))
    assert out == CONNACK_OK and broker.heard == []
    out = await once(broker, hello + subscribe("disp/#"))
    assert out.startswith(CONNACK_OK) and not out.endswith(b"<open>")


async def test_a_packet_over_the_limit_ends_the_connection(hass, broker):
    stream = await dial(broker)
    stream.write(connect(IDENT, ACCOUNT, broker.secret))
    assert await stream.readexactly(4) == CONNACK_OK
    stream.write(publish(f"disp/{IDENT}/up/health", b"x" * (wslink_broker.MAX_PACKET + 1)))
    async with asyncio.timeout(3):
        assert await stream.read() == b""  # closed, unanswered
    await stream.close()
    await until(lambda: not broker.link.live)
    assert broker.heard == []


async def test_a_panel_beyond_the_limit_of_connections_is_turned_away(hass, broker):
    with patch.object(wslink_broker, "MAX_LIVE", 0):
        assert await once(broker, connect(IDENT, ACCOUNT, broker.secret)) == b"\x20\x02\x00\x03"


async def test_a_panel_holds_a_bounded_number_of_retained_topics(hass, broker):
    panel = await stock_client(broker).start(hass)
    for n in range(wslink_broker.MAX_RETAINED + 5):
        panel.client.publish(f"disp/{IDENT}/up/t{n}", b"x", qos=1, retain=True)
    await until(lambda: len(broker.heard) == wslink_broker.MAX_RETAINED + 5)
    held = [t for t in broker.link.retained if t.startswith(f"disp/{IDENT}/up/")]
    assert len(held) == wslink_broker.MAX_RETAINED
    await panel.stop(hass)


async def test_home_assistants_retained_messages_leave_the_panel_its_own(hass, broker):
    for n in range(wslink_broker.MAX_RETAINED):
        await broker.link.async_publish(f"disp/{IDENT}/dn/d{n}", b"x", True, 1)
    panel = await stock_client(broker).start(hass)
    panel.client.publish(f"disp/{IDENT}/up/status", b"online", qos=1, retain=True)
    try:
        await until(lambda: f"disp/{IDENT}/up/status" in broker.link.retained)
    finally:
        await panel.stop(hass)


async def test_a_login_cannot_take_another_panels_id(hass, broker):
    await (await stock_client(broker).start(hass)).stop(hass)
    thief = "dfp_ffffffffffffffff"
    secret = await broker.secrets.async_mint(thief)
    taken = await stock_client(broker, thief, secret).start(hass)  # an unused install link's login, the same IDENT
    assert taken.refused is not None and broker.secrets.bound(thief) is None
    await hass.async_add_executor_job(taken.client.loop_stop)


async def test_the_phone_app_signs_in_with_a_suffixed_client_id_under_its_own_topics(hass, broker):
    await broker.link.async_publish(f"disp/{IDENT}/dn/lumilang/doc", b'{"doc":1}', True, 1)
    phone = await stock_client(broker, client_id=f"{IDENT}-android", topics=IDENT).start(hass)
    assert phone.refused is None and list(broker.link.live) == [IDENT]
    assert broker.secrets.bound(ACCOUNT) == IDENT
    phone.client.subscribe(f"disp/{IDENT}/dn/#", 1)
    await until(lambda: phone.messages)
    assert phone.messages == [(f"disp/{IDENT}/dn/lumilang/doc", b'{"doc":1}', True)]
    await phone.stop(hass)


async def test_a_suffixed_client_id_cannot_take_another_panels_id(hass, broker):
    await (await stock_client(broker).start(hass)).stop(hass)
    thief = "dfp_ffffffffffffffff"
    secret = await broker.secrets.async_mint(thief)
    taken = await stock_client(broker, thief, secret, client_id=f"{IDENT}-android", topics=IDENT).start(hass)
    assert taken.refused is not None and broker.secrets.bound(thief) is None
    await hass.async_add_executor_job(taken.client.loop_stop)


async def test_a_last_will_reaches_home_assistant(hass, broker):
    panel = await stock_client(broker).start(hass)
    await panel.stop(hass, clean=False)  # no DISCONNECT: the connection just goes
    await until(lambda: (f"disp/{IDENT}/up/status", b"offline", True) in broker.heard)


async def test_random_bytes_never_take_the_broker_down(hass, broker):
    """A fuzz of the parser: garbage, cut packets and mutated CONNECTs, then a real panel still signs in."""
    chance = random.Random(1883)
    hello = connect(IDENT, ACCOUNT, broker.secret)
    with patch.object(broker.link, "_strike", lambda _address: None):  # the fuzz must not shut its own address
        for _ in range(300):
            kind = chance.randrange(3)
            if kind == 0:
                data = chance.randbytes(chance.randrange(1, 64))
            elif kind == 1:
                data = hello[: chance.randrange(1, len(hello))]
            else:
                mutated = bytearray(hello + publish(f"disp/{IDENT}/up/x", b"y", qos=1))
                for _ in range(chance.randrange(1, 4)):
                    mutated[chance.randrange(len(mutated))] = chance.randrange(256)
                data = bytes(mutated)
            await once(broker, data, within=0.05)
    await until(lambda: not broker.link.live)
    panel = await stock_client(broker).start(hass)
    assert panel.refused is None
    await panel.stop(hass)


async def test_the_broker_listens_on_the_home_network_only(hass, socket_enabled):
    adapters = [
        {"enabled": True, "ipv4": [{"address": "192.168.1.20"}, {"address": "127.0.0.1"}]},
        {"enabled": True, "ipv4": [{"address": "5.6.7.8"}, {"address": "169.254.3.4"}, {"address": "100.101.1.2"}]},
        {"enabled": True, "ipv4": [{"address": "172.17.0.1"}]},
        {"enabled": False, "ipv4": [{"address": "10.0.0.4"}]},
    ]
    network = "homeassistant.components.network"
    with (
        patch(f"{network}.async_get_adapters", return_value=adapters),
        patch(f"{network}.async_get_source_ip", return_value="192.168.1.20"),
    ):
        assert await wslink.async_lan_addresses(hass) == ["192.168.1.20", "172.17.0.1"]  # the routed one first


async def test_an_install_link_names_the_local_broker_and_its_panel_adopts_itself(hass, hass_ws_client, broker):
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/install/link", "name": "Hall panel"})
    made = (await client.receive_json())["result"]
    assert made["broker"] == "builtin"
    raw_token = made["url"].split("#t=", 1)[1]
    token = json.loads(base64.urlsafe_b64decode(raw_token + "=" * (-len(raw_token) % 4)))
    account, secret = token["mqtt"]["id"], token["mqtt"]["pass"]
    endpoint = f"ws://127.0.0.1:{hass.config.api.port}{PATH}"
    assert token["mqtt"]["uri"] == endpoint and account == made["panel_id"]
    await hass.data[INSTALLS]._async_listen()
    panel = await stock_client(broker, account, secret).start(hass)
    assert panel.refused is None
    panel.client.subscribe(f"disp/{IDENT}/dn/#", 1)
    hello = {**ANNOUNCE, "id": IDENT, "ident": IDENT, "account": account, "remote": True}
    panel.client.publish(f"disp/{IDENT}/up/announce", json.dumps(hello), qos=1, retain=True)
    panel.client.publish(f"disp/{IDENT}/up/announce", json.dumps({**hello, "claim": token["claim"]}), qos=1)
    await until(lambda: hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, IDENT) is not None)
    await hass.async_block_till_done()
    entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, IDENT)
    assert (entry.title, entry.data["transport"], entry.data["broker_login"]) == ("Hall panel", TRANSPORT_WS, account)
    await until(lambda: any(t == f"disp/{IDENT}/dn/claim" for t, _p, _r in panel.messages))
    await client.send_json_auto_id({"type": f"{DOMAIN}/panels/list"})
    listed = (await client.receive_json())["result"]["panels"]
    assert listed[0]["broker_restart_on_delete"] is False  # the built-in broker restarts nothing
    await panel.stop(hass)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    again = await stock_client(broker, account, secret).start(hass)
    assert again.refused is not None  # a removed panel's login is gone
    await hass.async_add_executor_job(again.client.loop_stop)
    assert account not in hass.data[INSTALLS].data.adopted  # nor is its claim answered any more


async def test_a_link_pending_over_a_restart_is_still_heard(hass, serving):
    claim = "a-claim"
    link = Reservation(ACCOUNT, "Hall panel", None, None, None, time.time(), claim_hash(claim), builtin=True)
    before = Installs(hass)
    before.reserved[ACCOUNT] = link
    await before._async_save()
    broker = await serving()  # Home Assistant starts again, with no MQTT integration
    panel = await stock_client(broker).start(hass)
    try:
        hello = {**ANNOUNCE, "id": IDENT, "account": ACCOUNT, "remote": True, "claim": claim}
        panel.client.publish(f"disp/{IDENT}/up/announce", json.dumps(hello), qos=1)
        await until(lambda: hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, IDENT) is not None)
        await hass.async_block_till_done()
    finally:
        await panel.stop(hass)


async def _silent(broker, source: str) -> WireStream:
    """A connection from its own address that signs in with nothing."""
    return await dial(broker, connector=TCPConnector(local_addr=(source, 0)))


async def test_idle_sockets_from_many_addresses_cannot_keep_a_panel_out(hass, broker):
    idle = [await _silent(broker, f"127.0.0.{n}") for n in range(2, 2 + 3 * wslink_broker.MAX_WAITING)]
    await until(lambda: len(broker.link.waiting) == wslink_broker.MAX_WAITING)  # each newcomer pushed out the oldest
    panel = await stock_client(broker).start(hass)
    assert panel.refused is None and panel.connected.is_set()
    await panel.stop(hass)
    for stream in idle:
        await stream.close()


async def test_a_socket_that_stays_silent_counts_as_a_failed_login(hass, broker):
    with patch.object(wslink_broker, "CONNECT_WITHIN", 0.05):
        for _ in range(wslink_broker.BAD_LOGINS):
            stream = await _silent(broker, "127.0.0.9")
            await until(lambda: not broker.link.waiting)
            await stream.close()
    assert "127.0.0.9" in broker.link.shut


async def _link(client, name: str = "Hall panel") -> tuple[str, str, str]:
    """A new install link's login and claim."""
    await client.send_json_auto_id({"type": f"{DOMAIN}/install/link", "name": name})
    token = (await client.receive_json())["result"]["url"].split("#t=", 1)[1]
    link = json.loads(base64.urlsafe_b64decode(token + "=" * (-len(token) % 4)))
    return link["mqtt"]["id"], link["mqtt"]["pass"], link["claim"]


async def _signs_in(hass, broker, account: str, secret: str):
    """The board with this login: the panel, stopped again."""
    panel = await stock_client(broker, account, secret).start(hass)
    await (panel.stop(hass) if panel.refused is None else hass.async_add_executor_job(panel.client.loop_stop))
    return panel


async def test_a_second_link_takes_the_board_whose_first_install_failed(hass, hass_ws_client, broker):  # @req HA-161
    client = await hass_ws_client(hass)
    first, first_secret, _claim = await _link(client)
    assert (await _signs_in(hass, broker, first, first_secret)).refused is None  # and never claims
    second, secret, claim = await _link(client)
    await hass.data[INSTALLS]._async_listen()
    panel = await stock_client(broker, second, secret).start(hass)
    assert panel.refused is None
    hello = {**ANNOUNCE, "id": IDENT, "ident": IDENT, "account": second, "remote": True, "claim": claim}
    panel.client.publish(f"disp/{IDENT}/up/announce", json.dumps(hello), qos=1)
    await until(lambda: hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, IDENT) is not None)
    await hass.async_block_till_done()
    assert first not in hass.data[INSTALLS].reserved  # the failed link is over
    assert (await _signs_in(hass, broker, first, first_secret)).refused is not None
    await panel.stop(hass)


async def test_an_older_link_cannot_take_the_board_from_a_newer_one(hass, hass_ws_client, broker):  # @req HA-161
    client = await hass_ws_client(hass)
    older, older_secret, _claim = await _link(client)
    newer, newer_secret, _claim = await _link(client)
    assert (await _signs_in(hass, broker, newer, newer_secret)).refused is None
    assert (await _signs_in(hass, broker, older, older_secret)).refused is not None
    assert broker.secrets.bound(newer) == IDENT and newer in hass.data[INSTALLS].reserved


async def test_a_login_refused_for_its_id_is_a_repair(hass, broker):  # @req HA-161
    await _signs_in(hass, broker, ACCOUNT, broker.secret)
    thief = "dfp_ffffffffffffffff"
    secret = await broker.secrets.async_mint(thief)  # no install link's: nothing lets it take the id
    assert (await _signs_in(hass, broker, thief, secret)).refused is not None
    await hass.async_block_till_done()
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"login_refused_{IDENT}")
    assert issue is not None and issue.translation_placeholders == {"panel": IDENT}
    await _signs_in(hass, broker, ACCOUNT, broker.secret)  # its own login gets in: the repair goes
    await hass.async_block_till_done()
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"login_refused_{IDENT}") is None
